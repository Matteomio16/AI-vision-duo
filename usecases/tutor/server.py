import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles

from pipecat.transports.smallwebrtc.request_handler import (
    IceCandidate,
    SmallWebRTCPatchRequest,
    SmallWebRTCRequest,
    SmallWebRTCRequestHandler,
)

from app import memory
from app.bot import run_bot
from usecases.tutor.prompt import tutor_greeting, tutor_instruction

CLIENT_DIR = Path(__file__).parent / "client"
PORT = 8091

request_handler = SmallWebRTCRequestHandler()
state = {"level": "A2"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    memory.init_db()
    yield
    await request_handler.close()


app = FastAPI(lifespan=lifespan)


@app.post("/api/level")
async def set_level(request: Request):
    body = await request.json()
    level = body.get("level", "A2")
    if level in ("A1", "A2", "B1"):
        state["level"] = level
    return {"level": state["level"]}


@app.post("/api/offer")
async def offer(request: Request):
    body = await request.json()
    webrtc_request = SmallWebRTCRequest(
        sdp=body["sdp"],
        type=body["type"],
        pc_id=body.get("pc_id"),
        restart_pc=body.get("restart_pc", False),
    )
    level = state["level"]

    async def on_connection(connection):
        asyncio.create_task(
            run_bot(
                connection,
                system_instruction=tutor_instruction(level),
                greeting=tutor_greeting(level),
                memory_scope="tutor-de",
            )
        )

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


app.mount("/", StaticFiles(directory=CLIENT_DIR, html=True), name="client")


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=PORT)
