# Spike 3 — Pipecat seam test (Gemini Live plugin + custom processor)

Proves the two things the MVP build depends on:
1. Pipecat's pipeline runs **Gemini Live** (the ratified Checkpoint A core) end-to-end over its zero-infra WebRTC transport with browser camera + mic.
2. **Our own processor slots into the frame path**: `VideoGateProcessor` sees every camera frame and throttles to 0.5 FPS. This exact slot hosts motion-burst, camera-state injection, and caption memory in the MVP.

## Run

```powershell
cd "spikes\spike3-pipecat"
pip install -r requirements.txt
Set-Content .env "GEMINI_API_KEY=YOUR_KEY" -Encoding ascii   # same key as spike 1, full line with prefix
$env:PYTHONUTF8 = "1"    # required: Pipecat prints emoji the default Windows console can't encode
python bot.py
```

Open http://localhost:7860/client, allow camera + mic, talk. (Startup takes ~15s.)

## Success criteria

- Conversation works (hear it, interrupt it) with the camera on.
- Console shows `[gate] frames seen=… passed=…` lines — proof our processor is in the loop and dropping frames to 0.5 FPS.
- Ask "what am I looking at?" — grounded answer confirms gated frames still reach Gemini.
- On disconnect, console prints final gate stats.

## Known drift risks (spike ethos: run, read the error, iterate)

- Pipecat class/param names move between versions (`video_in_enabled`, `InputImageRawFrame`, `Settings` fields, aggregator module paths). bot.py already hedges the image-frame import; if `python bot.py` fails on an import or TypeError, paste the error — each is a one-line fix.
- Gemini model default is Pipecat's pinned native-audio preview; fine for the seam test even if it differs from spike 1's model.
