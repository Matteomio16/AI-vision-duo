import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from loguru import logger

from pipecat.transports.smallwebrtc.request_handler import (
    IceCandidate,
    SmallWebRTCPatchRequest,
    SmallWebRTCRequest,
    SmallWebRTCRequestHandler,
)

from app import config
from app.bot import run_bot, store

CLIENT_DIR = Path(__file__).parent.parent / "client"

request_handler = SmallWebRTCRequestHandler()


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not config.GEMINI_API_KEY:
        logger.error("GEMINI_API_KEY not set — put it in .env at the project root")
    yield
    await request_handler.close()


app = FastAPI(lifespan=lifespan)


@app.post("/api/offer")
async def offer(request: Request):
    body = await request.json()
    webrtc_request = SmallWebRTCRequest(
        sdp=body["sdp"],
        type=body["type"],
        pc_id=body.get("pc_id"),
        restart_pc=body.get("restart_pc", False),
    )

    async def on_connection(connection):
        asyncio.create_task(run_bot(connection, language="en"))

    return await request_handler.handle_web_request(webrtc_request, on_connection)


@app.patch("/api/offer")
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
    await request_handler.handle_patch_request(patch)
    return {"ok": True}


@app.get("/api/sessions")
def list_sessions():
    return store.list_sessions()


@app.get("/api/sessions/{session_id}")
def session_detail(session_id: int):
    return {
        "events": store.get_events(session_id),
        "stats": store.get_session_stats(session_id),
    }


app.mount("/", StaticFiles(directory=CLIENT_DIR, html=True), name="client")


if __name__ == "__main__":
    uvicorn.run(app, host=config.HOST, port=config.PORT)
