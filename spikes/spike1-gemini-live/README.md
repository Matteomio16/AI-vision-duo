# Spike 1 — Gemini Live probe

Answers (from [research/OPEN-QUESTIONS.md](../../research/OPEN-QUESTIONS.md)): Q1 (continuous feel), Q2 (real cost), Q3 (latency), Q17 (compression lossiness), partially Q10/Q19 (phone browser).

## Run

```powershell
cd "spikes\spike1-gemini-live"
pip install -r requirements.txt
Set-Content .env "GEMINI_API_KEY=YOUR_KEY_HERE"   # key from aistudio.google.com
python -m uvicorn server:app --port 8000
```

Open http://localhost:8000 in Chrome (laptop first). Click Connect, allow camera + mic.

Phone testing needs HTTPS for getUserMedia — easiest: `python -m uvicorn server:app --host 0.0.0.0 --port 8000` plus a tunnel (`npx ngrok http 8000` or Cloudflare `cloudflared tunnel --url http://localhost:8000`), open the https URL on the phone.

## Protocol

Run the on-page test script (8 questions) once per config:
1. audio-only, 2. video at 0.5 FPS, 3. video at 1 FPS — each session ~8–10 minutes.

After each session: Download metrics JSON into `results/`, and note subjectively:
- Did it feel like FaceTime or like sending photos?
- Did it ever need re-showing something it had seen? (compression lossiness — Q17)
- Question 5 ("what changed?") and 6 (negative test) correctness.

## What the page measures

- Turn latency (local VAD speech-end → first audio back), per turn + median
- Cumulative billed tokens (usageMetadata) + estimated cost (constants editable in index.html — verify against current pricing)
- Frames sent, GoAway warnings, session resumption handle capture
- Full transcript + event log

## Known limitations (fine for a spike)

- Model name pinned to `gemini-3.1-flash-live-preview`; if connect fails with a model error, check current name in the Live API docs.
- Cost constants are placeholders; correct them from the pricing page before trusting the $ figure.
- Local VAD threshold (0.02 RMS) may need tuning in noisy rooms; latency numbers depend on it.
- Reconnect-with-resumption-handle is captured but not auto-wired; manual reconnect starts a fresh session.
