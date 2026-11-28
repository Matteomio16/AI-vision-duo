"""Stage-2 Gemini Structured Synthesis (Multi-Model Gemini Architecture).

Stage 1 (Real-Time): `gemini-3.1-flash-live-preview` streams live camera + voice,
coaches shot quality, calls live tools to save crisp JPEGs, and flags hazards.

Stage 2 (Post-Visit Handoff): `gemini-2.5-flash` with `google-genai` Structured
Outputs (`response_schema`) synthesizes the full transcript, captured photos,
live observations, and flags against any Reonic `schema.json` into a clean,
evidence-grounded checklist JSON ready for the Reonic Planner UI.
"""

import json
from typing import Any

from loguru import logger
from pydantic import BaseModel, Field

from reonic_copilot.schema_prompt import ParsedChecklist
from reonic_copilot.tools import compute_missing_items

DEFAULT_SYNTHESIS_MODEL = "gemini-2.5-flash"


class GroundedField(BaseModel):
    item_id: str
    value: str
    confidence: str = Field(description="high, medium, or low")
    transcript_quote: str = Field(default="", description="Exact supporting quote if spoken")
    photo_ids: list[str] = Field(default_factory=list, description="Supporting captured photo IDs")
    reasoning: str = ""


class RoutedPhoto(BaseModel):
    photo_id: str
    slot_id: str
    filename: str
    is_blurry: bool = False
    caption: str = ""


class SynthesizedFlag(BaseModel):
    kind: str
    severity: str
    title: str
    details: str
    photo_ids: list[str] = Field(default_factory=list)


class SynthesizedVisit(BaseModel):
    checklist_title: str
    summary: str
    filled_fields: list[GroundedField] = Field(default_factory=list)
    routed_photos: list[RoutedPhoto] = Field(default_factory=list)
    flags: list[SynthesizedFlag] = Field(default_factory=list)
    missing_required_items: list[str] = Field(default_factory=list)
    recommended_followup_message: str = Field(
        default="",
        description="Concise SMS/call prompt for the homeowner if required items are still missing.",
    )


def build_offline_synthesis(bundle: dict, checklist: ParsedChecklist) -> dict[str, Any]:
    """Deterministic fallback synthesis built directly from live Gemini tool outputs."""
    missing = compute_missing_items(
        checklist,
        artifacts=bundle.get("photos", []),
        observations=bundle.get("observations", []),
    )
    missing_req = [
        m["label"] for m in missing["missing_photos"] if m["required"]
    ] + [m["label"] for m in missing["missing_fields"] if m["required"]]

    # Latest observation wins per item_id.
    latest_obs: dict[str, dict] = {}
    for obs in bundle.get("observations", []):
        latest_obs[obs["item_id"]] = obs

    filled_fields = [
        GroundedField(
            item_id=item_id,
            value=obs["value"],
            confidence=obs.get("confidence", "medium"),
            transcript_quote=obs.get("evidence", ""),
            reasoning=obs.get("evidence", ""),
        )
        for item_id, obs in latest_obs.items()
    ]
    routed_photos = [
        RoutedPhoto(
            photo_id=p["photo_id"],
            slot_id=p["slot_id"],
            filename=p["filename"],
            is_blurry=bool(p.get("is_blurry", False)),
            caption=p.get("label", ""),
        )
        for p in bundle.get("photos", [])
    ]
    flags = [
        SynthesizedFlag(
            kind=f["kind"],
            severity=f["severity"],
            title=f["title"],
            details=f["details"],
            photo_ids=[f["photo_id"]] if f.get("photo_id") else [],
        )
        for f in bundle.get("flags", [])
    ]

    followup = ""
    if missing_req:
        followup = (
            "Hi! To finalize your solar/heat-pump quote, could you please share: "
            + ", ".join(missing_req[:3])
            + "?"
        )

    visit = SynthesizedVisit(
        checklist_title=checklist.title,
        summary=bundle.get("session", {}).get("summary")
        or f"Captured {len(routed_photos)} photos, {len(filled_fields)} observations, {len(flags)} flags.",
        filled_fields=filled_fields,
        routed_photos=routed_photos,
        flags=flags,
        missing_required_items=missing_req,
        recommended_followup_message=followup,
    )
    return {"mode": "live_tools_deterministic", "visit": visit.model_dump()}


def synthesize_visit_with_gemini(
    bundle: dict,
    checklist: ParsedChecklist,
    *,
    api_key: str | None = None,
    model: str = DEFAULT_SYNTHESIS_MODEL,
) -> dict[str, Any]:
    """Run Stage-2 Gemini structured extraction over the live walkthrough bundle."""
    if not api_key:
        return build_offline_synthesis(bundle, checklist)

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        prompt = (
            "You are Reonic's post-visit structured synthesis engine.\n"
            "Given the active checklist schema, live walkthrough transcript, captured photos, "
            "live Gemini observations, and live hazard flags, produce a strictly grounded JSON output.\n"
            "RULES:\n"
            "- ONLY fill fields supported by the transcript, live observations, or captured photo metadata.\n"
            "- NEVER invent values for missing items; list them in `missing_required_items`.\n"
            "- Preserve all hazards/contradictions (outdated meter cabinet, possible asbestos roof, contradictions).\n"
            "- If any required items are missing, write a polite 1-sentence homeowner SMS/call follow-up.\n\n"
            f"CHECKLIST SCHEMA:\n{json.dumps(checklist.summary_dict(), indent=2)}\n\n"
            f"LIVE WALKTHROUGH BUNDLE:\n{json.dumps(bundle, indent=2)}"
        )

        resp = client.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=SynthesizedVisit,
                temperature=0.1,
            ),
        )
        parsed = SynthesizedVisit.model_validate_json(resp.text)
        return {"mode": f"gemini_structured:{model}", "visit": parsed.model_dump()}
    except Exception as e:
        logger.warning(f"Gemini structured synthesis failed ({e}); using deterministic live bundle")
        return build_offline_synthesis(bundle, checklist)
