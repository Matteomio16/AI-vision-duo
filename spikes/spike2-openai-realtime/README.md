# Spike 2 — OpenAI gpt-realtime probe (the event-driven arm)

Twin of spike 1, same test script, against OpenAI's WebRTC realtime API. Key architectural difference being measured: OpenAI does **snapshot-on-demand** — the camera video track streams over WebRTC, but the model grabs a still frame only when a question concerns the scene. This is the "event-driven" architecture from the research; spike 1's continuous mode is what it must match on feel.

## Run

```powershell
cd "spikes\spike2-openai-realtime"
pip install -r requirements.txt
Set-Content .env "OPENAI_API_KEY=sk-..." -Encoding ascii   # note: full line incl. OPENAI_API_KEY=
python -m uvicorn server:app --port 8020
```

Open http://localhost:8020 in Chrome. Connect, allow camera + mic.

## Protocol

Two runs, same 8-question script as spike 1:
1. Camera **on** (~8–10 min) — the main event-driven test
2. Camera **off** (~5 min) — control; also re-tests the blind-hallucination behavior (this page *tells* the model the camera is off, unlike spike 1)

Note per visual question: how long between asking and the grounded answer, and does it feel like the AI "was already watching" or like it "went to check"?

## What the page measures

- Turn latency (speech_stopped → output audio started), per turn + median
- Cumulative usage from response.done, split into cached / audio / image / text input tokens — **image tokens ≈ what the snapshots cost**, the number that validates per-look pricing
- Estimated cost (constants editable at top of index.html; image-token pricing is undocumented, so treat $ as approximate and compare against the billing dashboard after)
- Full transcript (Whisper input transcription + assistant deltas), interruptions, event log

## Known limitations

- Model pinned to `gpt-realtime`; if the SDP exchange 400s, check current model name.
- Cost split heuristic (audio-rate for image tokens) is a guess pending documented image pricing.
- Session hard cap is 60 min (not relevant at spike length).
