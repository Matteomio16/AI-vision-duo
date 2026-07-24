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

from pipecat.transcriptions.language import Language

from app import config, memory
from app.bot import run_bot

CLIENT_DIR = Path(__file__).parent.parent / "client"

request_handler = SmallWebRTCRequestHandler()


@asynccontextmanager
async def lifespan(app: FastAPI):
    memory.init_db()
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
        asyncio.create_task(run_bot(connection, language=Language.EN))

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
    import sqlite3

    with sqlite3.connect(config.DB_PATH) as c:
        rows = c.execute(
            "SELECT id, started_at, ended_at, summary FROM sessions ORDER BY id DESC LIMIT 50"
        ).fetchall()
    return [
        {"id": r[0], "started_at": r[1], "ended_at": r[2], "summary": r[3]} for r in rows
    ]


@app.get("/api/sessions/{session_id}")
def session_detail(session_id: int):
    import sqlite3

    with sqlite3.connect(config.DB_PATH) as c:
        events = c.execute(
            "SELECT ts, kind, role, text FROM events WHERE session_id = ? ORDER BY ts",
            (session_id,),
        ).fetchall()
    return {
        "events": [{"ts": e[0], "kind": e[1], "role": e[2], "text": e[3]} for e in events],
        "stats": memory.get_session_stats(session_id),
    }


app.mount("/", StaticFiles(directory=CLIENT_DIR, html=True), name="client")


if __name__ == "__main__":
    uvicorn.run(app, host=config.HOST, port=config.PORT)
