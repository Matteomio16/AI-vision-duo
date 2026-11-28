# Vision Duo — Live Site Video Copilot (Vision Layer Option)

## 1. What is Vision Duo & its role in our app?

**Vision Duo** is the **"Open → Camera & Mic" Live Walkthrough layer** for our Reonic Site Visit Copilot ("FaceTime with an AI"). Instead of naively streaming 30 fps video, its model-agnostic `core/` layer solves the real-world failure modes of live site inspections:

- **Adaptive `VideoGate`**: throttles to `0.75 fps` baseline and bursts to `1.5 fps` on **motion** or **speech start**, so the model sees fresh frames without wasting compute/tokens.
- **Camera-state honesty**: detects dropped video tracks and tells the model it's blind so it never hallucinates about stale frames in a basement.
- **Blur scoring & sharp-frame capture**: scores frames via Laplacian variance, keeps the crispest frame in a 3 s rolling window, saves evidence JPEGs into checklist slots, and immediately coaches a retake if a shot is blurry.
- **Reonic Site Visit pack (`reonic_copilot/`)**: parses any `schema.json`, coaches the consultant live from roof → meter cabinet → heating room, flags hazards (**old screw fuses, possible asbestos roof, speech-vs-camera contradictions**), and on **End Visit** outputs a **Visit Bundle** (`photos + transcript + live flags`) that plugs straight into our Reonic Checklist Pipeline & Vonage/Gradium follow-ups.

---

## 2. How to run it on iPhone TODAY in our MVP/Demo with a Small / Local VLM (No Cloud Model Required)

Because Vision Duo's `VideoGate`, blur check, camera honesty, and evidence capture are **model-agnostic**, you can swap out the cloud model for a small Google/local VLM right away in two ways:

### Fastest MVP / Demo Today (Zero Native Build — Local VLM on Laptop + iPhone PWA/WebView)
- Open Vision Duo's mobile client (`reonic_copilot/client/`) on iPhone as a **PWA** ("Add to Home Screen") or inside an in-app **WebView** (rear camera, `playsinline`, notch safe areas, `wakeLock`, and **UP** static photo fallback are already built in).
- Run a small local VLM on your laptop/local server — e.g., **Google Gemma 3n** or **Gemma 3 (4B)** (or **Qwen2.5-VL / SmolVLM2**) via **Ollama / llama.cpp / vLLM** — and plug it into Vision Duo's custom `backend=` callable in `core/session.py` instead of cloud Gemini Live.
- **Result:** 100% local vision inference on iPhone today, zero cloud video streaming cost, and works even over a local hotspot.

### Native On-Device iPhone (100% Offline in Zero-Signal Basements)
- Port Vision Duo's lightweight `VideoGate` + Laplacian blur check + sharp-frame buffer (~100 lines of Swift over `AVCaptureSession` rear camera + `AVAudioEngine`) directly into our iOS app.
- Feed those gated frames straight into **Google Gemma 3n** (native vision + audio + text via **Google AI Edge / MediaPipe iOS**) or **FastVLM / Qwen2.5-VL-3B** (via **MLX Swift**) running on the iPhone's GPU/Neural Engine.
- The on-device VLM handles offline live coaching, blur retakes, and hazard alerts underground, saves crisp JPEGs + notes locally, and syncs the exact same **Visit Bundle** to our backend's checklist pipeline (`reonic_copilot/handoff.py`) once back online.

---

## 3. Where to find it

- **Public GitHub Repo:** https://github.com/Matteomio16/AI-vision-duo
  - `core/` — reusable live-vision layer (`processors.py`, `gemini_backend.py`, `session.py`, `memory.py`)
  - `reonic_copilot/` — Reonic Site Visit Copilot (`server.py`, `tools.py`, `schema_prompt.py`, `handoff.py`, `client/`)
  - `docs/architecture.md` & `docs/gotchas.md` — design decisions & real-world pitfalls
