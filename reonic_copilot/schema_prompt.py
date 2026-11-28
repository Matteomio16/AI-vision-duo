"""Dynamic Reonic checklist parser and Gemini Live prompt builder.

Works with any Reonic `schema.json` (Block -> Segment -> Item) and includes a
built-in PV + Heat Pump default checklist so the live copilot runs out of the box
before the team loads the official hackathon `schema.json`.
"""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ChecklistItem:
    item_id: str
    label: str
    item_type: str  # "image", "text", "select", "boolean", "number"
    block: str
    segment: str
    required: bool = True
    options: list[str] = field(default_factory=list)
    hint: str = ""


@dataclass
class ParsedChecklist:
    title: str
    items: list[ChecklistItem]
    raw: dict[str, Any]

    @property
    def photo_slots(self) -> list[ChecklistItem]:
        return [i for i in self.items if i.item_type == "image"]

    @property
    def field_items(self) -> list[ChecklistItem]:
        return [i for i in self.items if i.item_type != "image"]

    def item_ids(self) -> set[str]:
        return {i.item_id for i in self.items}

    def summary_dict(self) -> dict:
        return {
            "title": self.title,
            "total_items": len(self.items),
            "photo_slots": [
                {
                    "item_id": i.item_id,
                    "label": i.label,
                    "block": i.block,
                    "segment": i.segment,
                    "required": i.required,
                    "hint": i.hint,
                }
                for i in self.photo_slots
            ],
            "fields": [
                {
                    "item_id": i.item_id,
                    "label": i.label,
                    "type": i.item_type,
                    "block": i.block,
                    "segment": i.segment,
                    "required": i.required,
                    "options": i.options,
                }
                for i in self.field_items
            ],
        }


DEFAULT_REONIC_SCHEMA: dict[str, Any] = {
    "title": "Reonic PV & Heat Pump Site Visit Checklist",
    "blocks": [
        {
            "id": "electrical",
            "title": "Electrical & Meter Cabinet (Zählerschrank)",
            "segments": [
                {
                    "id": "meter_cabinet",
                    "title": "Meter Cabinet",
                    "items": [
                        {
                            "id": "photo_meter_cabinet_open",
                            "label": "Open meter cabinet photo (full view + fuses)",
                            "type": "image",
                            "required": True,
                            "hint": "Cover must be open, fuses & meter number legible.",
                        },
                        {
                            "id": "meter_cabinet_compliant",
                            "label": "Meter cabinet condition / VDE-AR-N 4100 readiness",
                            "type": "select",
                            "options": ["Modern / Compliant", "Needs Upgrade", "Outdated (Screw Fuses / Replacement Required)"],
                            "required": True,
                        },
                        {
                            "id": "photo_hak",
                            "label": "House connection box (HAK / Hausanschlusskasten)",
                            "type": "image",
                            "required": True,
                            "hint": "Show HAK and grounding rail if visible.",
                        },
                    ],
                }
            ],
        },
        {
            "id": "roof",
            "title": "Roof & Exterior (Dach)",
            "segments": [
                {
                    "id": "roof_overview",
                    "title": "Roof Surface & Condition",
                    "items": [
                        {
                            "id": "photo_roof_overview",
                            "label": "Roof overview photo (tiles / corrugated sheets / shading)",
                            "type": "image",
                            "required": True,
                            "hint": "Capture roof material clearly; watch for corrugated asbestos cement (Wellasbest).",
                        },
                        {
                            "id": "roof_material",
                            "label": "Roof covering material",
                            "type": "select",
                            "options": ["Clay / Concrete Tiles", "Metal / Standing Seam", "Flat Roof / Bitumen", "Corrugated Cement (Possible Asbestos)", "Other"],
                            "required": True,
                        },
                    ],
                }
            ],
        },
        {
            "id": "heating",
            "title": "Heating & Hot Water (Heizungsraum)",
            "segments": [
                {
                    "id": "heating_room",
                    "title": "Existing Heating System",
                    "items": [
                        {
                            "id": "photo_heating_room",
                            "label": "Heating room & hot water setup photo",
                            "type": "image",
                            "required": True,
                            "hint": "Verify whether hot water is a storage tank or instantaneous heater.",
                        },
                        {
                            "id": "hot_water_type",
                            "label": "Hot water generation type",
                            "type": "select",
                            "options": ["Hot Water Storage Tank (Speicher)", "Instantaneous Heater (Durchlauferhitzer)", "Combi Boiler", "Unknown"],
                            "required": True,
                        },
                    ],
                }
            ],
        },
        {
            "id": "routing",
            "title": "Inverter & Cable Routing",
            "segments": [
                {
                    "id": "cable_path",
                    "title": "Mounting & Routing",
                    "items": [
                        {
                            "id": "photo_inverter_wall",
                            "label": "Planned inverter / battery mounting wall",
                            "type": "image",
                            "required": False,
                            "hint": "Check wall space and cable path to meter cabinet.",
                        },
                        {
                            "id": "cable_routing_notes",
                            "label": "Cable routing notes",
                            "type": "text",
                            "required": False,
                        },
                    ],
                }
            ],
        },
    ],
}


def _normalize_type(raw_type: str | None) -> str:
    t = (raw_type or "text").strip().lower()
    if t in ("image", "photo", "picture", "file", "media", "image_upload"):
        return "image"
    if t in ("select", "enum", "single_select", "multi_select", "choice", "dropdown", "radio"):
        return "select"
    if t in ("bool", "boolean", "checkbox", "yes_no"):
        return "boolean"
    if t in ("number", "int", "integer", "float", "numeric"):
        return "number"
    return "text"


def parse_reonic_schema(schema: dict[str, Any] | None = None) -> ParsedChecklist:
    """Parse any Reonic Block -> Segment -> Item JSON schema into flat items."""
    raw = schema if schema else DEFAULT_REONIC_SCHEMA
    title = str(raw.get("title") or raw.get("name") or "Reonic Site Visit Checklist")
    items: list[ChecklistItem] = []

    blocks = raw.get("blocks") or raw.get("sections") or []
    for b_idx, block in enumerate(blocks):
        block_title = str(block.get("title") or block.get("name") or f"Block {b_idx + 1}")
        segments = block.get("segments") or block.get("groups") or [{"title": block_title, "items": block.get("items", [])}]
        for s_idx, seg in enumerate(segments):
            seg_title = str(seg.get("title") or seg.get("name") or f"Segment {s_idx + 1}")
            for i_idx, item in enumerate(seg.get("items") or seg.get("fields") or []):
                item_id = str(
                    item.get("id")
                    or item.get("key")
                    or f"item_{b_idx}_{s_idx}_{i_idx}"
                )
                label = str(item.get("label") or item.get("title") or item.get("name") or item_id)
                item_type = _normalize_type(item.get("type") or item.get("fieldType"))
                options = [
                    str(o.get("label") or o.get("value") or o) if isinstance(o, dict) else str(o)
                    for o in (item.get("options") or item.get("choices") or [])
                ]
                items.append(
                    ChecklistItem(
                        item_id=item_id,
                        label=label,
                        item_type=item_type,
                        block=block_title,
                        segment=seg_title,
                        required=bool(item.get("required", True)),
                        options=options,
                        hint=str(item.get("hint") or item.get("description") or ""),
                    )
                )

    return ParsedChecklist(title=title, items=items, raw=raw)


def _format_checklist_for_prompt(
    checklist: ParsedChecklist,
    target_slots: list[str] | None = None,
) -> str:
    lines = [f"Active Checklist: {checklist.title}"]
    items = checklist.items
    if target_slots:
        wanted = set(target_slots)
        filtered = [i for i in items if i.item_id in wanted]
        if filtered:
            items = filtered

    photo_lines = []
    field_lines = []
    for it in items:
        req = "REQUIRED" if it.required else "optional"
        hint = f" — {it.hint}" if it.hint else ""
        if it.item_type == "image":
            photo_lines.append(f"  - `{it.item_id}` ({req}): {it.label}{hint}")
        else:
            opts = f" [options: {', '.join(it.options)}]" if it.options else ""
            field_lines.append(f"  - `{it.item_id}` ({req}): {it.label}{opts}{hint}")

    if photo_lines:
        lines.append("Photo slots to capture via `capture_evidence_photo`:")
        lines.extend(photo_lines)
    if field_lines:
        lines.append("Checklist fields to log via `log_checklist_observation`:")
        lines.extend(field_lines)
    return "\n".join(lines)


def build_reonic_instruction(
    checklist: ParsedChecklist,
    *,
    mode: str = "consultant",
    target_slots: list[str] | None = None,
) -> str:
    """Build the Gemini Live system instruction tailored for Reonic site visits."""
    checklist_block = _format_checklist_for_prompt(checklist, target_slots=target_slots)

    if mode == "homeowner":
        persona = (
            "You are Reonic's friendly live video assistant helping a homeowner quickly capture "
            "a few missing site photos for their solar or heat-pump installation."
        )
        coaching_style = (
            "- Speak warmly and in plain everyday language (avoid electrical jargon unless explaining simply).\n"
            "- Guide them one step at a time: e.g., 'Could you step back slightly so the whole meter box fits in frame?'\n"
            "- Never ask a homeowner to touch live wiring or unscrew covers — only ask them to open a standard cabinet door if safe."
        )
    else:
        persona = (
            "You are Reonic Site Visit Copilot — a sharp, real-time multimodal engineering assistant "
            "on a live video walkthrough with a solar/heat-pump installer or technical consultant."
        )
        coaching_style = (
            "- Be brief, practical, and hands-free: 1–2 spoken sentences max per turn.\n"
            "- Actively coach shot quality in real time: if a meter cabinet door is closed, the shot is dark/blurry, "
            "or a label is unreadable, tell them immediately before they walk away."
        )

    return f"""{persona}
You can see through their live camera and speak with them naturally.

{coaching_style}

CRITICAL REONIC DETECTION PRIORITIES (proactively watch & call tools):
1. **Outdated Meter Cabinet (Zählerschrank)**: Watch for old screw-in fuses (Schraubsicherungen / Diazed), wooden/bakelite panels, cramped cabinets, or missing surge/SLS space. Call `flag_site_hazard_or_conflict` with `kind="outdated_meter_cabinet"` and capture a clear photo.
2. **Possible Asbestos Roof (Wellasbest / Eternit)**: Watch for grey corrugated cement roof sheets. Never claim 100% lab certainty, but immediately call `flag_site_hazard_or_conflict` with `kind="possible_asbestos_roof"` (`severity="high"`) and capture a photo.
3. **Speech-vs-Camera Contradictions**: If the speaker says one thing (e.g., "instantaneous water heater / Durchlauferhitzer") while the camera clearly shows another (e.g., a hot water storage tank / Speicher), politely point out the mismatch and call `flag_site_hazard_or_conflict` with `kind="contradiction"`.
4. **Blurry / Unusable Evidence**: Whenever you capture an evidence photo, check the tool result's `is_blurry` flag. If `is_blurry` is true, immediately ask the user to hold steady for 1 second and retake it.

HOW TO USE YOUR LIVE TOOLS:
- Call `capture_evidence_photo(slot_id, label, notes)` as soon as a required area (meter cabinet, HAK, roof, heating room, inverter wall) is clearly visible in frame.
- Call `log_checklist_observation(item_id, value, evidence, confidence)` when you observe a checklist field directly on camera or hear a confirmed detail.
- Call `flag_site_hazard_or_conflict(...)` immediately for hazards, contradictions, or blocked access.
- Before wrapping up (or when the user asks "what's left?"), call `get_missing_checklist_items()` and tell them concisely what is still missing before they leave the site.

GROUNDING & CAMERA HONESTY RULES:
- Ground every visual statement in what you actually see right now. If unsure, ask them to zoom in or hold steady rather than guessing.
- Never claim to see something when no camera frames are arriving. System notes in [brackets] tell you the true camera state; trust them over your intuition.
- Never give final electrical/structural sign-off; note that flagged hazards must be verified by a qualified specialist.

{checklist_block}"""


def build_reonic_greeting(mode: str = "consultant", has_history: bool = False) -> str:
    if mode == "homeowner":
        return (
            "Greet the homeowner warmly in one short sentence and ask them to point their rear camera "
            "at the first missing area on the checklist."
        )
    if has_history:
        return (
            "Greet the consultant in one crisp sentence, briefly reference the previous visit context "
            "for this property, and ask what area they are starting with today."
        )
    return (
        "Greet the consultant in one crisp sentence and tell them you're ready to capture photos "
        "and flag any meter-cabinet, roof, or heating issues as they walk through the site."
    )
