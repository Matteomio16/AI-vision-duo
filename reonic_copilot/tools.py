"""Native Gemini Live tool definitions & handlers for Reonic Site Visit Copilot.

Registers 4 real-time tools on GeminiLiveLLMService:
1. `capture_evidence_photo` — grabs sharpest recent frame from VideoGate + blur check
2. `log_checklist_observation` — records grounded checklist field observations live
3. `flag_site_hazard_or_conflict` — flags outdated meter cabinets, asbestos roofs, contradictions
4. `get_missing_checklist_items` — reports remaining required items/photos before leaving site
"""

from typing import Any, Callable

from pipecat.adapters.schemas.function_schema import FunctionSchema
from pipecat.adapters.schemas.tools_schema import ToolsSchema

from core.session import LiveSessionHandle
from reonic_copilot.schema_prompt import ParsedChecklist


def compute_missing_items(
    checklist: ParsedChecklist,
    *,
    artifacts: list[dict],
    observations: list[dict],
) -> dict:
    """Compute which checklist items & photo slots are still missing."""
    captured_slots = {
        a["slot_id"] for a in artifacts if not a.get("is_blurry", False)
    }
    blurry_only_slots = {
        a["slot_id"] for a in artifacts if a.get("is_blurry", False)
    } - captured_slots
    filled_fields = {o["item_id"] for o in observations}

    missing_photos = []
    missing_fields = []
    for item in checklist.items:
        if item.item_type == "image":
            if item.item_id not in captured_slots:
                missing_photos.append(
                    {
                        "item_id": item.item_id,
                        "label": item.label,
                        "required": item.required,
                        "needs_retake_blurry": item.item_id in blurry_only_slots,
                    }
                )
        else:
            if item.item_id not in filled_fields:
                missing_fields.append(
                    {
                        "item_id": item.item_id,
                        "label": item.label,
                        "required": item.required,
                    }
                )

    total_required = sum(1 for i in checklist.items if i.required)
    missing_required = sum(1 for m in missing_photos if m["required"]) + sum(
        1 for m in missing_fields if m["required"]
    )
    filled_required = max(0, total_required - missing_required)

    return {
        "total_items": len(checklist.items),
        "total_required": total_required,
        "filled_required": filled_required,
        "missing_photos": missing_photos,
        "missing_fields": missing_fields,
        "complete": missing_required == 0,
    }


def build_reonic_tools(
    handle: LiveSessionHandle,
    checklist: ParsedChecklist,
) -> tuple[ToolsSchema, dict[str, Callable]]:
    """Create the Pipecat ToolsSchema and async handlers bound to a live session."""
    photo_slot_ids = [i.item_id for i in checklist.photo_slots]
    field_item_ids = [i.item_id for i in checklist.field_items]

    capture_schema = FunctionSchema(
        name="capture_evidence_photo",
        description=(
            "Capture and save a sharp JPEG evidence photo from the live camera feed for a "
            "Reonic checklist photo slot. Returns a blur check (`is_blurry`) so you can "
            "immediately ask for a steadier retake if needed."
        ),
        properties={
            "slot_id": {
                "type": "string",
                "description": (
                    "Checklist photo slot ID (e.g. "
                    + (", ".join(photo_slot_ids[:6]) if photo_slot_ids else "photo_meter_cabinet_open")
                    + ") or 'unassigned' for general evidence."
                ),
            },
            "label": {
                "type": "string",
                "description": "Short human-readable description of what is shown in the photo.",
            },
            "notes": {
                "type": "string",
                "description": "Optional technical notes observed in the frame.",
            },
        },
        required=["slot_id", "label"],
    )

    observation_schema = FunctionSchema(
        name="log_checklist_observation",
        description=(
            "Log a grounded checklist field value observed visually on camera or confirmed verbally "
            "during the site walkthrough."
        ),
        properties={
            "item_id": {
                "type": "string",
                "description": (
                    "Checklist field ID (e.g. "
                    + (", ".join(field_item_ids[:6]) if field_item_ids else "meter_cabinet_compliant")
                    + ")."
                ),
            },
            "value": {
                "type": "string",
                "description": "Extracted field value matching checklist options where applicable.",
            },
            "evidence": {
                "type": "string",
                "description": "Brief visual or spoken justification (what you saw or heard).",
            },
            "confidence": {
                "type": "string",
                "enum": ["high", "medium", "low"],
                "description": "Confidence level of the observation.",
            },
        },
        required=["item_id", "value", "evidence"],
    )

    flag_schema = FunctionSchema(
        name="flag_site_hazard_or_conflict",
        description=(
            "Flag a site hazard, photo-vs-speech contradiction, blurry shot, or access blocker "
            "in real time, optionally capturing a supporting evidence photo."
        ),
        properties={
            "kind": {
                "type": "string",
                "enum": [
                    "outdated_meter_cabinet",
                    "possible_asbestos_roof",
                    "contradiction",
                    "blurry_photo",
                    "missing_access",
                    "other",
                ],
                "description": "Category of the hazard or conflict.",
            },
            "severity": {
                "type": "string",
                "enum": ["high", "medium", "low"],
                "description": "Severity level.",
            },
            "title": {
                "type": "string",
                "description": "Short title for the planner's flag drawer.",
            },
            "details": {
                "type": "string",
                "description": "Concrete visual/spoken evidence explaining why this was flagged.",
            },
            "capture_photo": {
                "type": "boolean",
                "description": "If true, also save the sharpest recent camera frame as evidence for this flag.",
            },
        },
        required=["kind", "severity", "title", "details"],
    )

    missing_schema = FunctionSchema(
        name="get_missing_checklist_items",
        description=(
            "Check which required Reonic checklist photos and fields are still missing or blurry "
            "so you can prompt the user before they leave the site."
        ),
        properties={},
        required=[],
    )

    tools = ToolsSchema(
        standard_tools=[capture_schema, observation_schema, flag_schema, missing_schema]
    )

    async def handle_capture(params: Any):
        args = getattr(params, "arguments", None) or {}
        slot_id = str(args.get("slot_id") or "unassigned")
        label = str(args.get("label") or "Site evidence photo")
        notes = str(args.get("notes") or "")

        photo = handle.gate.capture_evidence_photo(
            slot_id=slot_id,
            label=label,
            notes=notes,
            trigger="gemini_live_tool",
        )
        if photo is None:
            result = {
                "captured": False,
                "reason": "No camera frame available yet. Ask the user to point the camera and wait a moment.",
            }
        else:
            result = {
                "captured": True,
                "photo_id": photo.photo_id,
                "slot_id": photo.slot_id,
                "sharpness": round(photo.sharpness, 2),
                "is_blurry": photo.is_blurry,
                "coaching_hint": (
                    "Image appears blurry — briefly ask the user to hold steady and retake."
                    if photo.is_blurry
                    else "Crisp evidence photo saved."
                ),
            }
        await params.result_callback(result)

    async def handle_observation(params: Any):
        args = getattr(params, "arguments", None) or {}
        item_id = str(args.get("item_id") or "unknown")
        value = str(args.get("value") or "")
        evidence = str(args.get("evidence") or "")
        confidence = str(args.get("confidence") or "medium")

        if handle.store and handle.session_id is not None:
            handle.store.log_observation(
                handle.session_id,
                item_id=item_id,
                value=value,
                evidence=evidence,
                confidence=confidence,
            )
        await params.result_callback(
            {
                "logged": True,
                "item_id": item_id,
                "value": value,
                "confidence": confidence,
            }
        )

    async def handle_flag(params: Any):
        args = getattr(params, "arguments", None) or {}
        kind = str(args.get("kind") or "other")
        severity = str(args.get("severity") or "medium")
        title = str(args.get("title") or kind)
        details = str(args.get("details") or "")
        should_capture = bool(args.get("capture_photo", True))

        photo_id = ""
        if should_capture:
            photo = handle.gate.capture_evidence_photo(
                slot_id=f"flag_{kind}",
                label=title,
                notes=details,
                trigger="gemini_hazard_flag",
            )
            if photo is not None:
                photo_id = photo.photo_id

        if handle.store and handle.session_id is not None:
            handle.store.log_flag(
                handle.session_id,
                kind=kind,
                severity=severity,
                title=title,
                details=details,
                photo_id=photo_id,
            )
        await params.result_callback(
            {
                "flagged": True,
                "kind": kind,
                "severity": severity,
                "photo_id": photo_id or None,
            }
        )

    async def handle_missing(params: Any):
        artifacts = (
            handle.store.get_artifacts(handle.session_id)
            if (handle.store and handle.session_id is not None)
            else []
        )
        observations = (
            handle.store.get_observations(handle.session_id)
            if (handle.store and handle.session_id is not None)
            else []
        )
        status = compute_missing_items(
            checklist,
            artifacts=artifacts,
            observations=observations,
        )
        await params.result_callback(status)

    handlers = {
        "capture_evidence_photo": handle_capture,
        "log_checklist_observation": handle_observation,
        "flag_site_hazard_or_conflict": handle_flag,
        "get_missing_checklist_items": handle_missing,
    }
    return tools, handlers
