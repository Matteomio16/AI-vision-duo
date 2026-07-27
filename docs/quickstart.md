# Quickstart

A live vision assistant — the user's camera and microphone streaming continuously to a model that can see and talk back — in about forty lines.

## Install

```bash
pip install -r requirements.txt
```

Put your key in `.env` at the project root:

```
GEMINI_API_KEY=...
```

Then run the example app and open http://localhost:8080 in Chrome:

```bash
python -m app.server
```

## The smallest thing that works

`core/` is plain Python. There is no framework to adopt and nothing to subclass — you hand it a WebRTC connection and a config, and it runs a session.

```python
import asyncio, os
from fastapi import FastAPI, Request
from pipecat.transports.smallwebrtc.request_handler import (
    SmallWebRTCRequest,
    SmallWebRTCRequestHandler,
)

from core import VisionConfig, run_vision_session

app = FastAPI()
handler = SmallWebRTCRequestHandler()

config = VisionConfig(
    api_key=os.environ["GEMINI_API_KEY"],
    system_instruction="You are a live visual assistant. Be brief and conversational.",
)


@app.post("/api/offer")
async def offer(request: Request):
    body = await request.json()
    req = SmallWebRTCRequest(sdp=body["sdp"], type=body["type"], pc_id=body.get("pc_id"))

    async def on_connection(connection):
        asyncio.create_task(run_vision_session(connection, config))

    return await handler.handle_web_request(req, on_connection)
```

You also need the `PATCH /api/offer` route for trickle ICE — copy it verbatim from [`app/server.py`](../app/server.py), it never varies.

For the browser side, copy [`client/`](../client). It is one HTML file and one JS file, no build step. The only thing that matters is that it calls `connect({connection_url: "/api/offer"})` and requests both camera and mic.

## Remembering previous sessions

Pass a `SessionStore` and the assistant picks up where it left off:

```python
from core import SessionStore

store = SessionStore("data/sessions.db", summary_api_key=os.environ["GEMINI_API_KEY"])

await run_vision_session(connection, config, store=store, memory_scope="default")
```

On disconnect the session is summarized; on the next connect that summary is loaded as opening context and the greeting changes to acknowledge it.

`memory_scope` partitions the database. **Two assistants sharing one database must use different scopes**, or each will boot up believing it remembers the other one's conversation. Omit the store entirely for a stateless assistant.

Leave `summary_api_key` unset and summaries fall back to storing the raw transcript tail — no LLM call, no key needed.

## Switching backends

```python
await run_vision_session(connection, config, backend="openai")
```

Same config object, same pipeline, same gating and memory. Only `create_llm` differs. Set `api_key` to your OpenAI key and lower `target_fps` — OpenAI bills every forwarded frame as an image input and has no low-resolution mode.

You can also pass your own callable, `(VisionConfig) -> LLMService`, if you want a backend that isn't in the box.

## Tuning

Everything lives on `VisionConfig`. The defaults are what survived real use, not library defaults — [gotchas.md](gotchas.md) explains why each is what it is.

| Field | Default | What it does |
| --- | --- | --- |
| `target_fps` | `0.75` | Baseline frames per second sent to the model. The main cost dial. |
| `burst_fps` | `1.5` | Rate while something is happening. |
| `burst_duration_s` | `8.0` | How long a burst lasts. |
| `motion_threshold` | `16.0` | Mean pixel delta that counts as "the scene changed". Camera-dependent. |
| `camera_off_after_s` | `4.0` | Silence before the model is told it has gone blind. |
| `patient_turn_detection` | `True` | Makes the model slower to decide you have stopped talking. |
| `end_of_turn_silence_ms` | `800` | How much silence ends a turn. |
| `language` | `None` | Pin it (`"en"`) for monolingual sessions. Leave unset for bilingual ones. |

## Testing

```bash
python -m pytest tests/ -q
```

No API key or network needed — the tests use a fake clock and synthetic frames.
