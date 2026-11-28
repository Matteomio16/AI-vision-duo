"""FastAPI server & mountable router for the Reonic Live Site Visit Copilot.

Run standalone:
    python -m reonic_copilot.server

Or mount directly into your team's existing FastAPI backend:
    from reonic_copilot.server import create_reonic_copilot_router
    app.include_router(create_reonic_copilot_router(data_dir="data", api_key=GEMINI_API_KEY))
"""

import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

import asyncio
from contextlib import asynccontextmanager
import os
from pathlib import Path
import time
import uuid

from fastapi import APIRouter, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.staticfiles import StaticFiles
from loguru import logger
import uvicorn

from pipecat.transports.smallwebrtc.request_handler import (
    IceCandidate,
    SmallWebRTCPatchRequest,
    SmallWebRTCRequest,
    SmallWebRTCRequestHandler,
)

from core import LiveSessionHandle, SessionStore, VisionConfig, run_vision_session
from reonic_copilot.handoff import synthesize_visit_with_gemini
from reonic_copilot.schema_prompt import (
    ParsedChecklist,
    build_reonic_greeting,
    build_reonic_instruction,
    parse_reonic_schema,
)
from reonic_copilot.tools import build_reonic_tools, compute_missing_items

ROOT = Path(__file__).parent.parent
CLIENT_DIR = Path(__file__).parent / "client"


def _load_env_file():
    for candidate in (ROOT / ".env", ROOT.parent / ".env"):
        if candidate.exists():
            for line in candidate.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, _, v = line.partition("=")
                    os.environ.setdefault(k.strip(), v.strip())


_load_env_file()


class CopilotRuntime:
    """Holds live session handles, active Reonic schema, and SQLite store."""

    def __init__(
        self,
        *,
        data_dir: str | Path,
        api_key: str | None = None,
        schema: dict | None = None,
    ):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.captures_dir = self.data_dir / "captures"
        self.captures_dir.mkdir(parents=True, exist_ok=True)
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""
        self.store = SessionStore(
            self.data_dir / "reonic_copilot.db",
            summary_api_key=self.api_key or None,
        )
        self.checklist: ParsedChecklist = parse_reonic_schema(schema)
        self.active_handles: dict[int, LiveSessionHandle] = {}
        self.request_handler = SmallWebRTCRequestHandler()

    def set_schema(self, schema: dict) -> ParsedChecklist:
        self.checklist = parse_reonic_schema(schema)
        return self.checklist

    def session_state(self, session_id: int) -> dict:
        artifacts = self.store.get_artifacts(session_id)
        observations = self.store.get_observations(session_id)
        flags = self.store.get_flags(session_id)
        missing = compute_missing_items(
            self.checklist,
            artifacts=artifacts,
            observations=observations,
        )
        handle = self.active_handles.get(session_id)
        for a in artifacts:
            a["url"] = f"/captures/session_{session_id}/{a['filename']}"
        return {
            "session_id": session_id,
            "active": handle is not None,
            "camera_on": handle.gate.camera_on if handle else False,
            "latest_sharpness": round(handle.gate.latest_sharpness, 2) if handle else 0.0,
            "photos": artifacts,
            "observations": observations,
            "flags": flags,
            "coverage": missing,
            "stats": self.store.get_session_stats(session_id),
        }


def create_reonic_copilot_router(runtime: CopilotRuntime) -> APIRouter:
    router = APIRouter()

    @router.get("/api/health")
    def health():
        return {
            "ok": True,
            "gemini_configured": bool(runtime.api_key),
            "checklist_title": runtime.checklist.title,
            "active_sessions": len(runtime.active_handles),
        }

    @router.get("/api/schema")
    def get_schema():
        return runtime.checklist.summary_dict()

    @router.post("/api/schema")
    async def upload_schema(request: Request):
        body = await request.json()
        parsed = runtime.set_schema(body)
        return parsed.summary_dict()

    @router.post("/api/offer")
    async def offer(request: Request):
        if not runtime.api_key:
            raise HTTPException(
                status_code=500,
                detail="GEMINI_API_KEY not set — add it to .env before starting a live session.",
            )
        body = await request.json()
        webrtc_request = SmallWebRTCRequest(
            sdp=body["sdp"],
            type=body["type"],
            pc_id=body.get("pc_id"),
            restart_pc=body.get("restart_pc", False),
        )
        property_id = str(body.get("property_id") or "default-property").strip()
        mode = str(body.get("mode") or "consultant").strip().lower()
        language = body.get("language") or None
        target_slots = body.get("target_slots") or None

        memory_scope = f"reonic:{property_id}"
        session_id = runtime.store.start_session(memory_scope)
        has_history = bool(runtime.store.get_last_summary(memory_scope))
        checklist = runtime.checklist

        vision_config = VisionConfig(
            api_key=runtime.api_key,
            system_instruction=build_reonic_instruction(
                checklist,
                mode=mode,
                target_slots=target_slots,
            ),
            language=language,
            media_resolution="HIGH",
        )
        greeting = build_reonic_greeting(mode=mode, has_history=has_history)

        def on_ready(handle: LiveSessionHandle):
            if handle.session_id is not None:
                runtime.active_handles[handle.session_id] = handle

        def on_end(sid: int | None, _store):
            if sid is not None:
                runtime.active_handles.pop(sid, None)

        async def on_connection(connection):
            asyncio.create_task(
                run_vision_session(
                    connection,
                    vision_config,
                    backend="gemini",
                    store=runtime.store,
                    memory_scope=memory_scope,
                    greeting=greeting,
                    capture_dir=runtime.captures_dir,
                    session_id=session_id,
                    bind_tools=lambda h: build_reonic_tools(h, checklist),
                    on_session_ready=on_ready,
                    on_session_end=on_end,
                )
            )

        answer = await runtime.request_handler.handle_web_request(webrtc_request, on_connection)
        if isinstance(answer, dict):
            answer["session_id"] = session_id
        return answer

    @router.patch("/api/offer")
    async def offer_patch(request: Request):
        body = await request.json()
        patch = SmallWebRTCPatchRequest(
            pc_id=body["pc_id"],
            candidates=[
                IceCandidate(
                    candidate=c["candidate"],
                    sdp_mid=c.get("sdp_mid") or c.get("sdpMid"),
                    sdp_mline_index=c.get("sdp_mline_index", c.get("sdpMLineIndex")),
                )
                for c in body.get("candidates", [])
            ],
        )
        await runtime.request_handler.handle_patch_request(patch)
        return {"ok": True}

    @router.post("/api/sessions")
    async def create_offline_session(request: Request):
        """Create a session without WebRTC (for Wi-Fi fallback photo uploads)."""
        body = await request.json() if request.headers.get("content-length") not in (None, "0") else {}
        property_id = str(body.get("property_id") or "default-property").strip()
        session_id = runtime.store.start_session(f"reonic:{property_id}")
        return {"session_id": session_id, "scope": f"reonic:{property_id}"}

    @router.post("/api/sessions/{session_id}/snap")
    async def snap_photo(session_id: int, request: Request):
        handle = runtime.active_handles.get(session_id)
        if handle is None:
            raise HTTPException(status_code=404, detail="Live session not active")
        body = await request.json() if request.headers.get("content-length") not in (None, "0") else {}
        photo = handle.gate.capture_evidence_photo(
            slot_id=str(body.get("slot_id") or "unassigned"),
            label=str(body.get("label") or "Manual site snap"),
            notes=str(body.get("notes") or ""),
            trigger="manual_snap",
        )
        if photo is None:
            raise HTTPException(status_code=409, detail="No camera frame received yet")
        data = photo.to_dict()
        data["url"] = f"/captures/session_{session_id}/{photo.filename}"
        return data

    @router.post("/api/sessions/{session_id}/upload-photo")
    async def upload_fallback_photo(
        session_id: int,
        file: UploadFile = File(...),
        slot_id: str = Form("unassigned"),
        label: str = Form("Uploaded site photo"),
        notes: str = Form(""),
    ):
        """Wi-Fi / WebRTC fallback: upload a static JPEG/PNG directly into the visit."""
        raw = await file.read()
        if not raw:
            raise HTTPException(status_code=400, detail="Empty photo upload")

        session_dir = runtime.captures_dir / f"session_{session_id}"
        session_dir.mkdir(parents=True, exist_ok=True)
        photo_id = uuid.uuid4().hex[:10]
        ext = Path(file.filename or "photo.jpg").suffix.lower() or ".jpg"
        safe_slot = "".join(c if c.isalnum() or c in "-_" else "_" for c in slot_id)[:40] or "photo"
        filename = f"{safe_slot}_{photo_id}{ext}"
        dest = session_dir / filename
        dest.write_bytes(raw)

        runtime.store.log_artifact(
            session_id,
            photo_id=photo_id,
            slot_id=slot_id,
            label=label,
            filename=filename,
            path=str(dest),
            sharpness=100.0,
            is_blurry=False,
            trigger="fallback_upload",
            notes=notes,
        )
        return {
            "photo_id": photo_id,
            "slot_id": slot_id,
            "label": label,
            "filename": filename,
            "url": f"/captures/session_{session_id}/{filename}",
            "captured_at": time.time(),
        }

    @router.get("/api/sessions")
    def list_sessions():
        return runtime.store.list_sessions()

    @router.get("/api/sessions/{session_id}/state")
    def session_state(session_id: int):
        return runtime.session_state(session_id)

    @router.get("/api/sessions/{session_id}/bundle")
    def session_bundle(session_id: int, synthesize: bool = False):
        bundle = runtime.store.get_visit_bundle(session_id)
        for p in bundle.get("photos", []):
            p["url"] = f"/captures/session_{session_id}/{p['filename']}"
        bundle["coverage"] = compute_missing_items(
            runtime.checklist,
            artifacts=bundle.get("photos", []),
            observations=bundle.get("observations", []),
        )
        if synthesize:
            bundle["synthesis"] = synthesize_visit_with_gemini(
                bundle,
                runtime.checklist,
                api_key=runtime.api_key or None,
            )
        return bundle

    return router


def create_app(data_dir: str | Path | None = None, api_key: str | None = None) -> FastAPI:
    runtime = CopilotRuntime(data_dir=data_dir or (ROOT / "data"), api_key=api_key)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if not runtime.api_key:
            logger.warning("GEMINI_API_KEY not set — live WebRTC sessions will require it in .env")
        yield
        await runtime.request_handler.close()

    app = FastAPI(title="Reonic Live Site Visit Copilot", lifespan=lifespan)
    app.state.runtime = runtime
    app.include_router(create_reonic_copilot_router(runtime))
    app.mount("/captures", StaticFiles(directory=runtime.captures_dir), name="captures")
    if CLIENT_DIR.exists():
        app.mount("/", StaticFiles(directory=CLIENT_DIR, html=True), name="client")
    return app


if __name__ == "__main__":
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8092"))
    uvicorn.run(create_app(), host=host, port=port)
