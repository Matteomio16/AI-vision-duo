# VisionDuo — Tools Landscape (mid-2026 world overview)

Date: 2026-07-17. Catalog of tools per layer, with emphasis on niche/alternative options that cut cost or add capability. ★ = especially interesting find for VisionDuo. Nothing here is a commitment; the MVP uses a thin slice (marked "MVP").

## 1. Realtime voice+vision loops (the commodity core)

| Tool | What | Why interesting |
|---|---|---|
| OpenAI gpt-realtime (MVP candidate) | s2s + image input over WebRTC | Simplest browser story; known bugs (loops, language ID) |
| Gemini Live API (MVP candidate) | s2s + native 1FPS video over WS | Only API that *watches continuously*; compression config mandatory |
| ★ **Qwen3-Omni** (Apache-2.0) | Open end-to-end omni: text/audio/image/video in, realtime speech out; vLLM serving, Docker provided | A *self-hostable gpt-realtime*. Long-term cost/privacy escape hatch from both vendors; also the only credible path to an EU-data-resident or fully-private deployment |
| MiniCPM-o 4.5 | Open omni (SigLip2 + Whisper + CosyVoice + Qwen3-8B), phone-capable | On-device omni direction; watch for mobile packaging |
| Moshi (Kyutai) | First open s2s foundation model | Research-grade; low conversation quality vs commercial |
| Ultravox, VITA-1.5, Freeze-Omni | Open speech-native LLMs | Ecosystem depth; none MVP-relevant yet |

## 2. Cascade voice components (the controllable alternative)

**STT:** Deepgram Nova-3 (~150ms streaming, MVP candidate) · ★ **Moonshine** (245M params, ~6× smaller than Whisper-large yet matches it on English; built for streaming; also ships intent + TTS glue — a full local voice-interface toolkit) · NVIDIA Parakeet TDT (RTFx >2000, absurdly fast batch/stream) · faster-whisper / whisper.cpp (self-host standbys) · Qwen3-ASR (0.6B/1.7B, 52 languages).
**TTS:** Cartesia Sonic (40–60ms first-audio, fastest commercial, MVP candidate) · ElevenLabs Flash · ★ **Kokoro-82M** (open, ~50 voices, faster-than-realtime *on CPU* — free TTS tier for cost-sensitive deployments, pairs with Moonshine for a $0 local voice loop) · Piper (embedded-grade) · Qwen3-TTS (open, streaming, voice cloning).
**VAD / turn-taking:** Silero VAD (default) · ricky0123/vad-web (browser-side VAD, cuts silent-audio upload) · Pipecat Smart Turn / LiveKit EOU / Deepgram Flux (semantic end-of-turn ~300ms, MVP via orchestrator).

## 3. Per-look VLMs (the `look()` tool's brain)

**Frontier (quality ceiling, MVP default):** GPT-5.x / Gemini 2.5/3 / Claude vision via **OpenRouter** — per-call model choice, one API.
**★ Moondream 3** (9B MoE, 2B active): native **pointing, counting, object detection, structured output** as first-class skills, 32k context, open weights, hosted API. *The single most VisionDuo-shaped small model:* pointing enables coordinate-grounded answers → future AR-style overlays ("[points] *that* screw"), and counting/negatives are exactly where frontier VLMs are weakest. Benchmark it against frontier in the eval set.
**Molmo (Ai2):** original open pointing/counting VLM (PixMo data); Moondream 3 largely supersedes for our use.
**Qwen3-VL / MiniCPM-V / InternVL:** strong open VLM families, all on OpenRouter/DeepInfra — cost-tier alternatives per look.
**Fast/cheap inference hosts for open VLMs:** Groq (TTFT 0.6–0.9s — key latency lever for the look path) · Cerebras (~3000 tok/s) · ★ **DeepInfra** ($0.06–0.15/M input — looks for ~1/50th frontier price) · Fireworks, Together, SiliconFlow.

## 4. Classic CV (complements, gates, and cheapens the VLM)

- ★ **YOLO26** (Ultralytics, Jan 2026): end-to-end **NMS-free**, DFL removed → trivially exportable (ONNX/TensorRT/CoreML), up to **43% faster CPU inference** than YOLO11; det/seg/pose/OBB heads; 1.7–11.8ms on T4. *Role for us:* browser (onnxruntime-web) or server sidecar as the **attention gate** — "objects appeared/moved" triggers, presence pre-checks before paying for a VLM look, at ~zero marginal cost. AGPL/commercial license — check terms before shipping.
- ★ **SAM 3** (Meta): open-vocabulary segmentation via **text prompts** — 270k concepts, every instance in one pass. Overkill for MVP; powerful for future region-grounded looks ("segment the cable, ask VLM only about that region" = fewer tokens, better grounding).
- **Grounding DINO 1.5** (Pro/Edge): text-prompted open-set detection; Edge variant for constrained devices. **Grounded-SAM 2**: detect → segment → *track across video* pipeline — the reference recipe for persistent object identity (future world-state layer).
- **RT-DETR / RF-DETR:** transformer detectors, YOLO alternatives (Apache licensed).
- **Trackers:** ByteTrack, Norfair — cheap persistent IDs between looks.
- **PySceneDetect + OpenCV:** scene-change primitives (pixel/histogram diff) for the ring-buffer novelty cue.

## 5. OCR (when VLM reading isn't enough)

VLM-per-look handles most label reading (frontier VLMs are strongest at OCR). Specialists if eval shows gaps: **PaddleOCR 3.x** (best open accuracy incl. tiny/rotated text), **docTR**, **RapidOCR** (ONNX, lightweight), Tesseract (legacy fallback), Apple Vision framework (if ever native iOS).

## 6. Browser / on-device inference

**transformers.js + onnxruntime-web (WebGPU)** — SmolVLM-256M, CLIP/SigLIP embeddings, YOLO-class detectors in-tab · **WebLLM/MLC** — LLMs in-browser · **MediaPipe Tasks** — hands/objects/faces, battle-tested mobile-web · **FastVLM (Apple)** — 0.5B VLM on iPhone GPU, the native-app on-device option · ricky0123/vad-web (browser VAD).
Pattern these enable: the **free perception tier** — novelty scoring, presence checks, embedding similarity for frame selection — all client-side, zero API cost, zero frames uploaded.

## 7. Orchestration & transport

**Pipecat** (MVP: SmallWebRTCTransport = zero infra; 60+ services; Whisker/Tail debugging) · **LiveKit Agents** (scale path: rooms, video-first, free tier → $0.01/agent-min, Apache self-host) · TEN, Vocode (alternatives, less momentum) · Daily (managed WebRTC, Pipecat's commercial parent) · aiortc (raw Python WebRTC, what SmallWebRTC builds on).

## 8. Routing, gateway, cost control

★ **OpenRouter** (Matteo has it): one key for frontier + open VLMs/LLMs **plus (since May 2026) `/audio/speech` and `/audio/transcriptions`** — a cascade voice loop + per-look VLM + reasoning can all route through it, with per-call model arbitrage (frontier look for hard questions, Qwen3-VL/Moondream-class for cheap ones). · LiteLLM (self-hosted equivalent if we outgrow it) · Prompt caching disciplines (system prompt stability) — the single biggest realtime-audio cost lever per vendor data.

## 9. Memory & embeddings

★ **sqlite-vec** — vector search inside SQLite: frame-embedding retrieval with zero new infrastructure, perfectly matched to the existing stack · SigLIP 2 / CLIP embeddings (frame similarity, query-aware selection, "find when I last saw X") · mem0 / Letta (agent-memory frameworks — watch, don't adopt; our caption-log schema is simpler and ours).

## 10. Eval & observability

Coval / Hamming (voice-agent eval SaaS — simulate conversations, measure latency/quality) · promptfoo (open-source eval runner — right size for our 20-item photo set) · Pipecat Whisker (pipeline debugger) + OpenTelemetry traces · own per-stage latency meters (Phase 0 harness) — build this ourselves, it's 100 lines and the numbers drive every decision.

## Cost-reduction playbook (combinations that matter)

1. **Free perception tier in the browser** (VAD + YOLO26/embedding novelty gating) → only meaningful moments reach paid APIs.
2. **Model arbitrage per look** via OpenRouter: Moondream 3 / Qwen3-VL at DeepInfra-class prices for routine looks (~50× cheaper), frontier only on low-confidence or high-stakes.
3. **Kokoro TTS + Moonshine STT** as the $0 voice tier (self-host or even client-side) if commercial TTS/STT becomes the dominant line item.
4. **Prompt caching discipline** on the realtime session (biggest audio cost lever per vendor data: $0.18–0.46/min → $0.05–0.10/min).
5. **Qwen3-Omni self-host** as the endgame escape hatch: one GPU box replaces both vendor realtime APIs if unit economics or privacy demand it.

## Top-5 niche finds (ranked by expected impact for VisionDuo)

1. **Moondream 3** — native pointing/counting/detection; cheap grounded looks + the path to visual overlays.
2. **YOLO26** — the free, CPU-viable attention gate; NMS-free export to browser/edge.
3. **OpenRouter audio endpoints** — collapses the cascade's vendor sprawl into the one account Matteo already has.
4. **Qwen3-Omni** — self-hostable realtime omni loop; strategic independence from OpenAI/Google.
5. **sqlite-vec** — visual memory retrieval with zero new infrastructure.
