# Vision Duo

**Real-time camera + voice AI copilot layer built on Gemini Live (`gemini-3.1-flash-live-preview`) + Gemini Structured Outputs (`gemini-2.5-flash`).**

Streaming a camera feed to a live multimodal model is easy. Making it *actually usable in the field* is not: a raw stream hallucinates when video drops in a basement, cuts the speaker off mid-sentence, answers about a stale frame, burns tokens at 30 fps, and saves no evidence photos.

**Vision Duo** is the engineering layer that solves those problems — plus a ready-to-mount **Reonic Site Visit Copilot (`reonic_copilot/`)** pack for live solar & heat-pump site inspections.

---

## Why Vision Duo (and "Best Use of Gemini")

1. **Two-Stage Multi-Model Gemini Architecture**
   - **Stage 1 — Real-Time Eyes & Voice (`gemini-3.1-flash-live-preview`):** Streams live WebRTC video + audio with `GeminiMediaResolution.HIGH`, `ContextWindowCompression`, patient dual-VAD (`END_SENSITIVITY_LOW`, 800 ms), and **4 live Gemini function-calling tools**.
   - **Stage 2 — Post-Visit Structured Handoff (`gemini-2.5-flash` + `response_schema`):** Synthesizes the walkthrough transcript, captured evidence JPEGs, live observations, and hazard flags against any checklist `schema.json` into a grounded JSON bundle.
2. **Custom Production Layer on Top of Gemini Live (`core/`)**
   - **Adaptive `VideoGate`:** Throttles 30 fps camera feeds to `0.75 fps` baseline and bursts to `1.5 fps` on **motion** (pixel diff vs. last frame Gemini actually saw) and **speech start** (`UserStartedSpeakingFrame`).
   - **Camera-State Honesty:** Uses the audio clock to detect stopped video tracks and injects `[system note: camera feed stopped]` + `LLMRunFrame` so Gemini never hallucinates about stale frames.
   - **Pure-NumPy Blur Scoring & Sharp-Frame Buffer:** Scores every passed frame via 2D Laplacian variance and keeps the crispest frame in a 3 s rolling window. When Gemini calls `capture_evidence_photo(...)` or the user taps **SNAP**, it saves a crisp JPEG — or flags `is_blurry: true` so Gemini immediately coaches a retake.
   - **Scoped Cross-Visit Memory:** SQLite `SessionStore` scoped per `property_id`, refusing to summarize greeting-only sessions so memories never hallucinate or compound.
3. **Mobile-First Field PWA (`reonic_copilot/client/`)**
   - Fullscreen camera-first UI with **rear camera default + FLIP**, **SNAP** button (with instant Sharp/Blurry toast), **UP** static photo upload fallback (safe if venue Wi-Fi blocks WebRTC), **Consultant vs. Homeowner** mode toggle, and a live **Evidence & Flags Drawer**.

---

## 3-Minute Quickstart (Reonic Site Visit Copilot)

```powershell
# 1. Clone & install dependencies
git clone https://github.com/Matteomio16/AI-vision-duo.git
cd AI-vision-duo
pip install -r requirements.txt

# 2. Add your Gemini API key to .env at the repo root
#    GEMINI_API_KEY=your_key_here

# 3. Run the Vision Duo Reonic Site Visit Copilot server (port 8092)
python -m reonic_copilot.server
```

- **Desktop:** open `http://localhost:8092` → click **Start** → allow camera + mic.
- **Phone (HTTPS required for camera access):**
  ```powershell
  cloudflared tunnel --url http://localhost:8092
  # or: npx ngrok http 8092
  ```
  Open the `https://...` URL on your phone (rear camera is selected automatically).

---

## Mounting into an Existing FastAPI Backend

```python
import os
from fastapi import FastAPI
from reonic_copilot.server import CopilotRuntime, create_reonic_copilot_router

app = FastAPI()
runtime = CopilotRuntime(data_dir="data", api_key=os.environ["GEMINI_API_KEY"])
app.include_router(create_reonic_copilot_router(runtime))
```

### Key API Endpoints

| Method & Path | Purpose |
|---|---|
| `GET /api/health` | Health check, Gemini key status, active checklist & session count |
| `GET /api/schema` / `POST /api/schema` | Inspect or upload **any** Reonic `schema.json` at runtime |
| `POST /api/offer` & `PATCH /api/offer` | WebRTC SDP signaling + ICE candidates (accepts `property_id`, `mode`, `language`, `target_slots`) |
| `POST /api/sessions/{id}/snap` | Save sharpest recent camera frame as JPEG + blur score |
| `POST /api/sessions/{id}/upload-photo` | Wi-Fi/WebRTC fallback: upload static photo directly into the visit |
| `GET /api/sessions/{id}/state` | Live HUD state: photos, observations, hazard flags, missing required items |
| `GET /api/sessions/{id}/bundle?synthesize=true` | Full Reonic handoff JSON (transcript + photos + flags + Stage-2 Gemini structured synthesis) |

---

## Live Gemini Tools Registered During a Walkthrough

1. `capture_evidence_photo(slot_id, label, notes)` — grabs sharpest recent frame, checks blur score, saves JPEG.
2. `log_checklist_observation(item_id, value, evidence, confidence)` — records grounded checklist field values live.
3. `flag_site_hazard_or_conflict(kind, severity, title, details, capture_photo)` — flags `outdated_meter_cabinet`, `possible_asbestos_roof`, `contradiction`, `blurry_photo`, or `missing_access` with attached photo evidence.
4. `get_missing_checklist_items()` — checks what required items/photos are still missing before leaving the site.

---

## Repository Layout

- `core/` — reusable live-vision layer: `VideoGate`, blur scoring, sharp-frame JPEG capture, camera-state injection, dual-VAD tuning, scoped SQLite memory, Gemini Live & OpenAI Realtime backends.
- `reonic_copilot/` — Reonic Site Visit Copilot pack: dynamic `schema.json` prompt builder, 4 Gemini Live tools, Stage-2 structured synthesis, FastAPI server/router, and mobile PWA client.
- `app/` & `client/` — minimal generic Vision Duo demo (`python -m app.server`, port `8080`).
- `usecases/tutor/` — German live vision tutor demo (`python -m usecases.tutor.server`, port `8091`).
- `docs/` — [architecture.md](docs/architecture.md), [gotchas.md](docs/gotchas.md), [quickstart.md](docs/quickstart.md).
- `tests/` — offline automated tests (fake clock, synthetic sharp/blurry frames, no API key needed).

## Run Tests

```powershell
python -m pytest tests/ -v
```

MIT licensed.
