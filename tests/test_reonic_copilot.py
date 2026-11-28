import asyncio
from dataclasses import dataclass

from fastapi.testclient import TestClient
import numpy as np
from pipecat.frames.frames import InputImageRawFrame
from pipecat.processors.frame_processor import FrameDirection

from core import LiveSessionHandle, SessionStore, VideoGate, VisionConfig
from reonic_copilot.handoff import build_offline_synthesis
from reonic_copilot.schema_prompt import (
    build_reonic_instruction,
    parse_reonic_schema,
)
from reonic_copilot.server import CopilotRuntime, create_app
from reonic_copilot.tools import build_reonic_tools, compute_missing_items


@dataclass
class FakeToolParams:
    arguments: dict
    result: dict | None = None

    async def result_callback(self, payload):
        self.result = payload


class FakeContext:
    def __init__(self):
        self.messages = []

    def add_message(self, m):
        self.messages.append(m)


def _sharp_frame() -> InputImageRawFrame:
    grid = np.zeros((64, 64, 3), dtype=np.uint8)
    for y in range(64):
        for x in range(64):
            grid[y, x] = 245 if (x // 4 + y // 4) % 2 == 0 else 10
    return InputImageRawFrame(image=grid.tobytes(), size=(64, 64), format="RGB")


def test_arbitrary_reonic_schema_parses_and_builds_prompt():
    custom_schema = {
        "title": "Wallbox Installation Check",
        "blocks": [
            {
                "title": "Garage",
                "segments": [
                    {
                        "title": "Mounting",
                        "items": [
                            {"id": "photo_garage_wall", "label": "Garage mounting wall", "type": "image", "required": True},
                            {"id": "three_phase_available", "label": "3-phase 400V present?", "type": "boolean", "required": True},
                        ],
                    }
                ],
            }
        ],
    }
    parsed = parse_reonic_schema(custom_schema)
    assert parsed.title == "Wallbox Installation Check"
    assert len(parsed.photo_slots) == 1
    assert len(parsed.field_items) == 1

    prompt = build_reonic_instruction(parsed, mode="consultant")
    assert "photo_garage_wall" in prompt
    assert "three_phase_available" in prompt
    assert "possible_asbestos_roof" in prompt
    assert "outdated_meter_cabinet" in prompt


def test_live_gemini_tools_capture_log_flag_and_track_missing(tmp_path):
    store = SessionStore(tmp_path / "tools.db")
    sid = store.start_session("reonic:demo-house")
    ctx = FakeContext()
    gate = VideoGate(
        ctx,
        VisionConfig(api_key="test"),
        store=store,
        session_id=sid,
        capture_dir=tmp_path / "captures",
    )

    async def noop_push(_frame, _dir=FrameDirection.DOWNSTREAM):
        return None

    gate.push_frame = noop_push
    asyncio.run(gate.process_frame(_sharp_frame(), FrameDirection.DOWNSTREAM))

    checklist = parse_reonic_schema()
    handle = LiveSessionHandle(session_id=sid, gate=gate, context=ctx, task=None, store=store)
    tools_schema, handlers = build_reonic_tools(handle, checklist)
    assert len(tools_schema.standard_tools) == 4

    # 1. Capture sharp meter cabinet photo
    p_cap = FakeToolParams(
        arguments={"slot_id": "photo_meter_cabinet_open", "label": "Open cabinet", "notes": "Old screw fuses"}
    )
    asyncio.run(handlers["capture_evidence_photo"](p_cap))
    assert p_cap.result["captured"] is True
    assert p_cap.result["is_blurry"] is False

    # 2. Log observation
    p_obs = FakeToolParams(
        arguments={
            "item_id": "meter_cabinet_compliant",
            "value": "Outdated (Screw Fuses / Replacement Required)",
            "evidence": "Diazed screw fuses visible on camera",
            "confidence": "high",
        }
    )
    asyncio.run(handlers["log_checklist_observation"](p_obs))
    assert p_obs.result["logged"] is True

    # 3. Flag hazard (auto-captures supporting photo too!)
    p_flag = FakeToolParams(
        arguments={
            "kind": "outdated_meter_cabinet",
            "severity": "high",
            "title": "Outdated screw-fuse panel",
            "details": "Needs upgrade before PV connection",
            "capture_photo": True,
        }
    )
    asyncio.run(handlers["flag_site_hazard_or_conflict"](p_flag))
    assert p_flag.result["flagged"] is True
    assert p_flag.result["photo_id"] is not None

    # 4. Check missing items decreased by 2 (1 photo + 1 field)
    p_miss = FakeToolParams(arguments={})
    asyncio.run(handlers["get_missing_checklist_items"](p_miss))
    assert p_miss.result["filled_required"] == 2
    assert p_miss.result["complete"] is False

    # 5. Deterministic handoff synthesis produces valid Reonic bundle + follow-up SMS
    bundle = store.get_visit_bundle(sid)
    synth = build_offline_synthesis(bundle, checklist)
    visit = synth["visit"]
    assert len(visit["filled_fields"]) == 1
    assert len(visit["routed_photos"]) == 2
    assert len(visit["flags"]) == 1
    assert len(visit["missing_required_items"]) > 0
    assert "quote" in visit["recommended_followup_message"].lower()


def test_copilot_runtime_state_and_schema_swapping(tmp_path):
    runtime = CopilotRuntime(data_dir=tmp_path / "data", api_key="")
    sid = runtime.store.start_session("reonic:house-99")
    runtime.store.log_artifact(
        sid,
        photo_id="p99",
        slot_id="photo_roof_overview",
        label="South roof",
        filename="photo_roof_overview_p99.jpg",
        path=str(tmp_path / "photo_roof_overview_p99.jpg"),
        sharpness=180.0,
        is_blurry=False,
        trigger="fallback_upload",
    )
    state = runtime.session_state(sid)
    assert len(state["photos"]) == 1
    assert state["photos"][0]["url"] == f"/captures/session_{sid}/photo_roof_overview_p99.jpg"
    assert state["coverage"]["filled_required"] == 1

    # Swap schema at runtime to an arbitrary checklist
    runtime.set_schema(
        {
            "title": "Heat Pump Only",
            "blocks": [
                {
                    "title": "Outdoor",
                    "segments": [
                        {
                            "title": "Unit",
                            "items": [
                                {"id": "photo_outdoor_pad", "label": "Outdoor unit pad", "type": "image", "required": True}
                            ],
                        }
                    ],
                }
            ],
        }
    )
    assert runtime.checklist.title == "Heat Pump Only"
    assert runtime.session_state(sid)["coverage"]["total_required"] == 1


def test_fastapi_endpoints_schema_upload_and_bundle(tmp_path):
    import pytest

    try:
        app = create_app(data_dir=tmp_path / "data", api_key="")
    except TypeError as exc:
        if "on_startup" in str(exc):
            pytest.skip("Host has incompatible fastapi<0.135 + starlette>=1.0; upgrade fastapi to run server")
        raise

    client = TestClient(app)

    assert client.get("/api/health").json()["ok"] is True

    # Create offline session & upload fallback photo
    sid = client.post("/api/sessions", json={"property_id": "house-99"}).json()["session_id"]
    up = client.post(
        f"/api/sessions/{sid}/upload-photo",
        files={"file": ("roof.jpg", b"\xff\xd8\xff\xe0testjpeg", "image/jpeg")},
        data={"slot_id": "photo_roof_overview", "label": "South roof"},
    )
    assert up.status_code == 200
    assert up.json()["slot_id"] == "photo_roof_overview"

    state = client.get(f"/api/sessions/{sid}/state").json()
    assert len(state["photos"]) == 1
    assert state["coverage"]["filled_required"] == 1

    bundle = client.get(f"/api/sessions/{sid}/bundle?synthesize=true").json()
    assert "synthesis" in bundle
    assert len(bundle["synthesis"]["visit"]["routed_photos"]) == 1
