# VisionDuo — Implementation Research (research only, nothing built)

Date: 2026-07-17. Output of doubt-rounds 2–4. Feeds Phase 0/1 once architecture decisions from [01-architecture-exploration.md](01-architecture-exploration.md) are confirmed. Everything here is a *proposal grounded in verified capability*, not a commitment.

## 1. Proposed MVP stack (v1 proposal)

```
Browser client (JS, Safari-tab friendly)
  getUserMedia (single acquisition) → <video>
  Ring buffer: requestVideoFrameCallback @1–3 Hz → OffscreenCanvas → JPEG blobs (local only)
  Frame capture: ImageCapture.grabFrame() [Chromium] / canvas.drawImage+toBlob [Safari/Firefox]
  Pipecat client-js + SmallWebRTCTransport (P2P, zero infra)
        │ audio (+ selected frames on demand)
        ▼
Pipecat agent process (Python)  ← our differentiating code lives here as frame processors:
  - Voice loop: either OpenAI Realtime / Gemini Live plugin (s2s) or STT+LLM+TTS cascade + Smart Turn
  - LookTool processor: receives look() calls → requests frame(s) from client → VLM call (OpenRouter) → returns result into conversation
  - CaptionMemory processor: (thumbnail, ts, caption) log; re-injects compact captions into context
  - Attention policy processor (post-MVP: scene-change triggers)
        │
        ▼
FastAPI app backend (Matteo's home turf)
  - ephemeral token vending (OpenAI REST / Gemini token endpoint)
  - session persistence, caption-log store (SQLite), frame archive (opt-in)
  - metrics: per-stage latency, per-session token/cost meters
```

Why Pipecat over LiveKit Agents for MVP (Q20 recommendation): SmallWebRTCTransport = zero infrastructure for a single-user demo; processor-pipeline model is exactly the right shape for our custom look/memory/attention processors; Whisker/Tail debugging; both frameworks plugin the same providers, so the choice is reversible. LiveKit is the scale/multi-device path (free tier: 1,000 agent min/mo, then $0.01/min; self-host Apache 2.0) — migration = transport/runtime swap, our processors carry over conceptually.

Known SmallWebRTC limits (acceptable for MVP): one client per bot process, STUN/TURN needed across NATs, no session observability — production transport swap planned.

## 2. Verified integration mechanics

- **OpenAI Realtime (WebRTC):** backend mints ephemeral token via REST; browser POSTs SDP with token; `oai-events` data channel carries JSON events. Tool flow: model emits function call → client/agent executes → `conversation.item.create` with `function_call_output` (+ `input_image` items — images as tool outputs are now supported) → request response. Needs a 1-day spike to confirm image-as-tool-output inside *realtime* sessions specifically (community reports flag handling quirks). Known model bugs: response loops, language misidentification.
- **Gemini Live (WebSocket):** backend mints ephemeral token (official examples repo has the exact pattern); `contextWindowCompression` mandatory for >2-min video sessions; handle `GoAway` + resumption handles (2h validity) for the ~10-min connection lifetime. Tool use supported; responses handled manually in client code; sync + async tools.
- **Cascade components (if cascade wins):** Deepgram Nova-3 (~150ms streaming STT) or OpenRouter `/audio/transcriptions`; any OpenRouter LLM; Cartesia Sonic (40–60ms TTFA) or OpenRouter `/audio/speech`; Pipecat Smart Turn for semantic end-of-turn. Reference cost ~$0.03/min.

## 3. Frame ring buffer — design notes

- Sampling: `requestVideoFrameCallback` (falls back to rVFC-less interval timer), decimated to 1–3 Hz; JPEG ~0.7 quality at 1024–1536px long edge (VLM sweet spot; 1080p per OpenAI guidance when detail matters).
- Buffer: last 60–120s in memory (≈ 60–360 frames as blobs, tens of MB — verify on iPhone Safari memory limits, logged as Q22).
- Selection at look() time: newest frame by default; query-aware selection over the buffer using cheap cues first (pixel-diff novelty, sharpness), CLIP-embedding similarity later if needed. Multi-frame looks (2–4 frames) for "what changed?" — cost is linear per frame, still cents.
- Privacy default: buffer never leaves device except selected frames; archive opt-in.

## 4. Latency budget (hypothesis to validate; reported production loops run 2.0–4.5s)

| Stage | Target | Lever |
|---|---|---|
| End-of-turn detection | ≤300ms | semantic turn model |
| Voice ack ("let me look") | ≤700ms total | s2s or Cartesia-class TTS; speak *before* the look completes |
| Frame select + upload | ≤300ms | pre-encoded JPEG in buffer, no re-encode |
| VLM TTFT | 600–1500ms | model choice per look (OpenRouter); stream tokens |
| Grounded answer starts | ≤2.5s | stream VLM output through TTS as it arrives |

The "speak-then-look" pattern (immediate verbal ack, streamed grounded answer) is the main perceived-latency weapon and needs explicit design in the dialogue prompts.

## 5. Repo structure (proposal)

```
visionduo/
  client/            # vanilla JS or minimal Vite app; ring buffer, capture, Pipecat client
  agent/             # Pipecat pipeline + custom processors (look, memory, attention)
  backend/           # FastAPI: tokens, sessions, caption store (SQLite), metrics
  evals/             # photo eval set + runner; latency/cost harness
  research/          # these docs
```

## 6. Eval & measurement harness (Phase 0 deliverable)

- ~20-item physical-world photo set: label reading, part ID, assembly-state judgment, comparison, safety questions, and NOPE/THRONE-style negatives ("is there a washer here?" when absent) — the literature says negatives are where VLMs sycophantically fail (frontier hallucination 4.6–6.1%, up to ~24% on hard perception; counting/geometry weakest).
- Per-stage timestamps emitted as structured logs from client + agent; per-session token/cost meters (validates the $-model: continuous ~$1–5/10min vs event-driven ~$0.50–1.20/10min).
- Keep the set forever as the regression suite; add real failure cases as they occur.

## 7. Roadmap (agreed 2026-07-18)

**Stage A — Spikes** (each: ≤1–2 days, throwaway code, keeps only the answer; docs updated after each):
1. **Gemini Live probe page** (free tier; compression on, resumption handled) — the direct test of the "FaceTime with an AI" standard; cost/latency/UX meters.
2. **OpenAI Realtime probe page** (`video: true`) + image-as-tool-output check — same meters, same test script, so results compare 1:1.
3. **Pipecat hello-world** (SmallWebRTC + one custom processor) — proves the seam our product code plugs into.
4. **Ring-buffer prototype on iPhone Safari** — memory/thermal check (Q22) + camera-papercut reality check (Q19).
5. **Quick VLM comparison** (lightened, since formal eval set is deferred): ~10 improvised photos through frontier + Moondream 3 + one cheap open VLM via OpenRouter → provisional per-look model pick (Q11).

**Checkpoint A** (after spikes 1–2, refined by 3–5): decide continuous vs event-driven default (Q1), provider for the voice loop, and confirm/adjust the latency budget and cost model with real numbers. If event-driven feels "photo-ish" against the FaceTime standard, bias to Gemini Live continuous mode and optimize cost second.

**Stage B — MVP build (~2 weeks):** assemble Phase 1 as specced in §1 (client + Pipecat agent + FastAPI backend + caption memory), English-only, research-product disclaimer.

**Stage C — Test loop:** Matteo uses it in real environments → real failures become the eval set (with-context vs cold-scene comparison) → iterate on attention policy, memory quality, latency. Tier-3 wedge question revisited with usage data.
