# VisionDuo

Live camera AI assistants — "FaceTime with an AI" — and the implementation layer that makes them work.

Streaming a camera to a live model is easy. Making it *usable* is not: it hallucinates about a feed that stopped, it interrupts you, it answers about a stale frame, it costs a fortune at 30fps, and it invents memories of sessions that never happened. `core/` is the layer that fixes those, extracted so you can drop it into your own project.

## Run the example

```powershell
pip install -r requirements.txt
# .env at project root: GEMINI_API_KEY=...
python -m app.server
```

Open http://localhost:8080 in Chrome → Start → allow camera + mic.

Phone: needs HTTPS — `npx ngrok http 8080` (or cloudflared), open the https URL.

## Use it in your own project

```python
from core import VisionConfig, run_vision_session

config = VisionConfig(api_key=os.environ["GEMINI_API_KEY"])
await run_vision_session(webrtc_connection, config)
```

- **[docs/quickstart.md](docs/quickstart.md)** — a working server in ~40 lines, memory, backend switching, every tuning knob
- **[docs/gotchas.md](docs/gotchas.md)** — the failures behind each default, symptom-first. Read this one.
- **[docs/architecture.md](docs/architecture.md)** — why continuous video instead of a `look_at_camera()` tool, and where the intelligence lives

Claude Code users: the [`vision-assistant` skill](.claude/skills/vision-assistant/SKILL.md) scaffolds this automatically. Everyone else: `core/` is plain Python with no framework to adopt.

## Layout

- `core/` — the reusable layer: frame gating, camera-state injection, VAD tuning, scoped memory, backends
- `app/` — example app built on `core/` (FastAPI server, prompt, config)
- `client/` — camera-first web client, no build step, CDN modules
- `usecases/` — domain packs on the same core. First: [VisionTutor — Deutsch](usecases/tutor/README.md) (`python -m usecases.tutor.server`, port 8091)
- `tests/` — fake clock, synthetic frames, no network or API key needed
- `research/`, `spikes/` — the trail that produced the design decisions

```bash
python -m pytest tests/ -q
```

## Backends

`backend="gemini"` (default) or `backend="openai"`, same config and pipeline. Or pass your own `(VisionConfig) -> LLMService` callable.

## Session data

- `GET /api/sessions` — list with summaries (cross-session memory source)
- `GET /api/sessions/{id}` — transcript events + token usage

## Status

Research prototype. The gating, memory and camera-state behaviour are validated by real use; the VAD tuning is a well-supported hypothesis rather than a controlled result — see [gotchas](docs/gotchas.md#it-keeps-cutting-me-off-mid-sentence).

MIT licensed.
