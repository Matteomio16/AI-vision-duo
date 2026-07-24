# VisionDuo

Live camera AI assistant — "FaceTime with an AI". Research prototype (MVP v0.1).

Architecture (see `research/` for the full trail): browser client → Pipecat SmallWebRTC (P2P) → Gemini Live (continuous video @0.5 FPS, ratified at Checkpoint A) with a custom processor layer: FPS gate, camera-state injection, session logging, cross-session memory (SQLite).

## Run

```powershell
pip install -r requirements.txt
# .env at project root: GEMINI_API_KEY=...
python -m app.server
```

Open http://localhost:8080 in Chrome → Start → allow camera + mic.

Phone: needs HTTPS — `npx ngrok http 8080` (or cloudflared), open the https URL.

## Layout

- `app/` — FastAPI server (`server.py`), per-session Pipecat pipeline (`bot.py`), custom processors (`processors.py`), SQLite memory (`memory.py`), config (`config.py`)
- `client/` — camera-first web client (no build step, CDN modules)
- `data/visionduo.db` — sessions, transcripts, usage (auto-created)
- `research/` — architecture research, decisions, spike results
- `spikes/` — throwaway probes that validated the design

## Use-case packs

`usecases/` holds domain packs built on the core (own prompt + server + UI, additive-only core changes, scoped memory). First pack: [VisionTutor — Deutsch](usecases/tutor/README.md) (`python -m usecases.tutor.server`, port 8091).

## Session data

- `GET /api/sessions` — list with summaries (cross-session memory source)
- `GET /api/sessions/{id}` — transcript events + token usage
