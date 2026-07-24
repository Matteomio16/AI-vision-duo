# VisionDuo — Architecture Exploration v5

Date: 2026-07-17 (v5). Status: research phase, nothing decided. Companions: [OPEN-QUESTIONS.md](OPEN-QUESTIONS.md), [02-implementation-research.md](02-implementation-research.md), [03-feasibility-assessment.md](03-feasibility-assessment.md), [04-tools-landscape.md](04-tools-landscape.md).

**Changelog v4 → v5** (doubt round 3: attacked the orchestrator recommendation, resolved infra + client-capture specifics; confidence high enough to produce the implementation-research doc):
- **Orchestrator doubt resolved:** Pipecat's SmallWebRTCTransport is genuinely zero-infra (serverless P2P, no keys) — ideal for MVP; limits (one client/bot process, TURN for cross-NAT, demo-grade) are acceptable and the transport is swappable. LiveKit remains the scale path (free tier 1,000 agent min/mo → $0.01/min; self-host Apache 2.0). **Q20 recommendation: Pipecat for MVP.**
- **Client capture specifics settled:** `ImageCapture.grabFrame()` (Chromium) with canvas `drawImage`+`toBlob(jpeg)` fallback (Safari/Firefox); ring buffer driven by `requestVideoFrameCallback` at 1–3 Hz.
- **New doc:** [02-implementation-research.md](02-implementation-research.md) — proposed stack, verified integration mechanics, latency budget with the "speak-then-look" pattern, repo structure, eval harness, ordered pre-build spikes.

**Changelog v3 → v4** (doubt round 2: attacked v3's cascade enthusiasm, look-tool feasibility claim, and hand-rolled pipeline plan):
- **Cascade weakness mitigated:** the classic cascade failure mode (turn-taking/barge-in) is solved by commodity semantic turn-detection models in 2026 (Deepgram Flux, LiveKit End-of-Utterance, Pipecat Smart Turn; ~300ms end-of-turn, transcript-anchored). Cascade remains a first-class voice-loop option.
- **look() return path verified:** OpenAI supports images as function-call outputs; Realtime flow = `conversation.item.create` with `function_call_output` + `input_image` items, then request response. Gemini Live = manual tool-response handling. Feasible on both; needs a 1-day integration spike, no blocker.
- **MVP build plan corrected (biggest v4 change):** v3's "thin FastAPI backend + hand-rolled voice/vision plumbing" reinvents what orchestrators ship: LiveKit Agents treats video as a first-class stream (1–4 fps frame sampling into VLMs, vision quickstart exists); Pipecat passes typed image frames through pipelines and has plugins for OpenAI Realtime, Gemini Live, and Smart Turn — both Python. **New plan: Phase 1 builds on an orchestrator (Pipecat or LiveKit Agents); our code is only the differentiating layer** (look tool, ring buffer + frame selection, caption memory, attention policy, safety/verification prompts). FastAPI remains for the app backend (sessions, memory persistence, frame archive).
- **Latency reality check:** production full vision loops on these stacks are reported at 2.0–4.5s end-to-end — worse than our <2.5s hypothesis. Measure in Phase 0; may push more aggressive streaming/pre-fetching in the look path.

**Changelog v2 → v3** (doubt round 1: attacked v2's voice-stack, vision-quality, and browser-first assumptions):
- **Retracted:** "native speech-to-speech beats assembled pipelines on conversational feel" as a decision-driver. 2026 production reality: streaming cascades (Deepgram Nova-3 ~150ms STT + fast LLM + Cartesia Sonic 40–60ms TTS) reach sub-1s end-to-end at ~$0.03/min — cheaper than gpt-realtime — and cascades give transcripts + loop control, which our look-tool orchestration and memory layer need anyway. Most production voice agents in 2026 are cascaded. The voice loop is now framed as a **swappable module with two credible implementations**, decided after Phase 0.
- **Added:** OpenRouter shipped dedicated STT/TTS endpoints (May 2026) — a cascade could route STT, LLM, VLM, and TTS all through OpenRouter, which Matteo already has. Vendor-independence story materially better than v2 assumed.
- **Added:** VLM hallucination floor is now quantified: frontier models 4.6–6.1% on comprehensive corpora, up to ~24% on hard perception benchmarks (PRE-HAL); systematically weak at counting, geometric reasoning, and negative-presence questions ("is there an X?" when absent). Safety/verification design is mandatory; eval set should include NOPE/THRONE-style negatives.
- **Added:** attention policy has a concrete design now — client-side **frame ring buffer** (1–3 Hz, local-only) + query-aware frame selection at question time; research shows adaptive selection beats uniform sampling by ~8–10pp. `look()` can pull the current frame *or* relevant recent frames — partially covering "what changed?" and "the thing I just showed you" for free, privacy-friendly (buffer never leaves device unless selected).
- **Confirmed:** both providers support the browser flow we need — backend-minted **ephemeral tokens** (OpenAI: REST → SDP POST over WebRTC with `oai-events` data channel; Gemini: token endpoint → WebSocket) and **function calling** in-session (Gemini Live: manual tool-response handling; OpenAI realtime: function calls + `conversation.item.create` with image content). The `look()` seam is implementable on both.
- **Downgraded:** browser-first on iOS has real papercuts — intermittent camera permission re-prompts, deviceIds randomized per page load, tracks muted by concurrent getUserMedia, no background execution, historic getUserMedia bugs in home-screen PWA mode. MVP runs as a **Safari tab, foreground-only, not a PWA**; known gpt-realtime bugs (response loops, language ID) also noted.

**Changelog v1 → v2** (from re-verification pass):
- **Corrected:** Gemini Live video tokenization is **258 tokens/sec of video** (= 258 tokens/frame at 1 FPS) and 25 tokens/sec audio, per official docs. v1's "2040 tokens/image / 5792 tokens/video-sec" came from a third-party page and appears to be wrong or for a different model — discarded.
- **Added (v1 blind spot):** hard **session/context limits** on both providers. These materially change the architecture ranking — see new section "Hard constraints".
- **Added:** an explicit back-of-envelope **cost model** replacing v1's vague "Worst/Good" labels.
- **Upgraded conclusion:** owned frame memory moves from "MVP nicety" to **architecturally forced** (see Hard constraints).

---

## A. Product reframing

What we are building, in technical terms:

> A **stateful, real-time multimodal agent loop**: a bidirectional audio (+text) conversation channel, a camera frame source, a perception function that turns frames into usable observations, a memory that accumulates visual + conversational context, and a dialogue policy that decides *when to look, what to look at, and what to say*.

The critical reframing: **the product is not "a model that sees." It is the control loop around seeing.** As of mid-2026, "model that sees and talks in realtime" is a commodity:

- **Gemini Live API** is GA (Vertex AI, since I/O 2026): streams camera frames (JPEG, ≤1 FPS) natively *alongside* 16kHz PCM audio over a stateful WebSocket; the model sees, hears, and speaks with in-session memory.
- **OpenAI gpt-realtime** supports image input and live video over WebRTC: add `video: true` to getUserMedia; internally a snapshot gateway grabs a frame when the model is asked to look (1080p @ 1 FPS recommended; observed ~$0.06–0.07/image, undocumented).
- ChatGPT voice+video, Gemini Live (consumer), Project Astra, and Meta Ray-Ban "Live AI" ship the raw capability to consumers already.

Differentiation and the actual engineering effort live in:

1. **Attention policy** — when to sample frames (on-demand, on scene change, on schedule) vs. continuous streaming. The main cost/latency/privacy dial.
2. **Visual memory** — "what changed since before?" requires storing/summarizing past observations. No API provides this durably, and provider context limits actively fight it (below).
3. **Grounded actionability + safety** — verification passes, uncertainty surfacing, refusing to guess on safety-relevant questions.
4. **Generality layer** — domain packs (prompts, RAG corpora, tools) on a fixed perception/dialogue core.

## Hard constraints (new in v2 — these reshape everything)

| Constraint | OpenAI gpt-realtime | Gemini Live |
|---|---|---|
| Max session length | **60 min hard cap** | Audio-only: 15 min; **audio+video: 2 min** — unless context window compression enabled, then indefinite |
| Connection lifetime | (session = connection, 60 min) | **~10 min per WebSocket**; GoAway warning, then must reconnect with a resumption handle (valid 2h) |
| Context window | **32k total (28,672 input)**; auto-truncates *oldest messages first* at the cap (configurable to error instead) | 128k session context; compression = provider-controlled sliding window |
| Billing model | Per-token; cached input discounts | **Accumulated session context re-billed every turn** (officially documented) |

Consequences:

- **Option 1 (thin wrapper) is weaker than v1 said.** A "just stream everything" app dies at 2 minutes of video on Gemini without compression config, silently forgets the beginning of the session on OpenAI via oldest-first truncation, and needs reconnection/resumption machinery on Gemini anyway. The "trivial" architecture isn't trivial once sessions exceed toy length.
- **Owned memory is forced, not optional.** Both providers will *silently drop or compress* early visual context: OpenAI truncates oldest-first at 28k input tokens (a few images + audio history gets there fast); Gemini's compression slides/summarizes on its own schedule. If "what changed since before?" is a core capability, the durable representation must live in **our layer**, as compact text/structured observations that we re-inject — never as raw images parked in the provider's session context.
- **Session continuity is a real engineering feature**: surviving the 60-min cap (OpenAI), the 10-min connection lifetime (Gemini), app backgrounding, and network drops — with the user perceiving one continuous assistant. This was absent from v1's decomposition and belongs in the MVP's backend design (even if the MVP only handles the simple cases).

## Cost model (back-of-envelope, to be validated in Phase 0)

Assumptions: 10-minute session, a conversational turn every ~30s (20 turns).

**Continuous vision (Gemini Live, 1 FPS):** input accrues at ~283 tokens/sec (258 video + 25 audio) ≈ 17k tokens/min. With per-turn re-billing of accumulated context, total billed input ≈ Σ over turns ≈ **~1.8M input tokens for one 10-minute session** — growing *quadratically* with session length until the compression window caps it. At flash-class multimodal input rates ($0.50–3/M depending on model/audio pricing): **roughly $1–5 per 10-minute session**, before output tokens. Order of magnitude, not precision — but the shape (quadratic until capped) is structural.

**Event-driven (voice loop + snapshot looks):** voice at ~$0.04–0.11/min cached (gpt-realtime; mini ~1/3 of that) + ~8 looks × $0.01–0.07/look ≈ **$0.50–1.20 per 10-minute session**, dominated by voice, linear in session length.

Takeaway: continuous vision costs **3–10× more** than event-driven at 10 minutes and the gap *widens* with session length. Continuous only makes sense if Phase 0 shows the UX gap is decisive, and even then likely as a burst mode ("watch this for a minute"), not a default.

## B. Architecture options

### Option 1 — Monolithic realtime multimodal ("thin wrapper")
Client streams mic + camera directly (via thin token-vending backend) to Gemini Live or gpt-realtime. One model does perception + reasoning + speech.
- Still the fastest path to *feeling* the product (days) — as a **probe**, not a product.
- v2 downgrade: session/context limits mean even the demo needs compression config (Gemini) and will exhibit silent memory loss (OpenAI). Costs $1–5 per 10-min session continuous.

### Option 2 — Event-driven snapshot agent (voice loop + "look" tool)
A realtime *voice* conversation where vision is a **tool**: `look(reason, region?)` selects frame(s) — current, or query-relevant ones from the client-side ring buffer — and sends them to a VLM; optionally auto-triggered by client-side scene-change detection. OpenAI's own realtime video implementation is internally exactly this (snapshot-on-demand gateway). The voice loop itself is a swappable module with two credible implementations (v3): (a) native s2s (gpt-realtime / Gemini native audio) — best feel, less control; (b) streaming cascade (STT + LLM + TTS, sub-1s, ~$0.03/min, full transcripts, OpenRouter-routable) — best control and observability. Decide after Phase 0.
- Cost scales with *questions asked*, not with time the camera is open (~$0.50–1.20/10 min).
- We own the attention policy and the frame memory: each look stores (thumbnail, timestamp, caption); compact captions — not images — are re-injected into conversation context, which also sidesteps the 32k window problem.
- Slightly higher vision-answer latency (capture → upload → VLM, ~1–2.5s), turn-taking during in-flight looks needs design.

### Option 3 — Modular perception / reasoning / dialogue pipeline
Explicit stages via an orchestrator (Pipecat v1.0 or LiveKit Agents): STT → dialogue LLM ↔ perception service (VLM, OCR, detector) → TTS. Every component swappable (OpenRouter for LLM/VLM choice).
- Max control, observability, provider independence; best seat for evaluation harnesses; also the natural place to solve session continuity (the orchestrator owns the session, providers become stateless-ish backends).
- Most latency engineering; assembled pipelines still trail native speech-to-speech models on conversational feel.

### Option 4 — Local-first hybrid (edge perception gating cloud reasoning)
On-device cheap perception runs continuously: scene-change detection (pixel/embedding diff), object detection (YOLO-class in browser via WebGPU), possibly a small VLM (SmolVLM-256M in-browser; FastVLM 0.5B on iPhone GPU; Moondream 2 at 1.9B). Cloud invoked only on meaningful events or user questions.
- Best privacy (frames leave device only when needed), best cost at scale, enables "always watching" without always-uploading.
- Most complex; small-model gating reliability unproven; browser/phone thermal + battery limits.

### Option 5 — World-state architecture (background scene model + foreground agent)
Perception (any of the above) writes into an explicit structured **world state**: entities, relations, changes, timestamps, per-entity thumbnails, rolling scene summary. The conversational agent reads/queries this state instead of raw frames; multi-pass verification loops operate on it.
- The *platform*, and the natural home for context accumulation, cross-session memory, uncertainty tracking, domain adapters. v2 note: provider context limits make some world-state-lite (captions log) necessary even in the MVP; the full version remains post-MVP.
- Premature to design the full schema before knowing which use cases matter.

### Option 6 — Mobile-native, on-device-heavy
Native iOS/Android; FastVLM-class perception on the phone, cloud only for hard reasoning.
- Best latency/privacy ceiling; worst iteration speed; wrong place to explore product fit.

## C. Tradeoff table

| | 1 Monolithic realtime | 2 Event-driven snapshot | 3 Modular pipeline | 4 Local-first hybrid | 5 World-state | 6 Mobile-native |
|---|---|---|---|---|---|---|
| Voice latency | Best (native s2s) | Best (same s2s loop) | Medium | Medium | Depends on front loop | Best possible |
| Vision answer latency | Best (frames already in context) | Good (~1–2.5s) | Good | Good–Best | Good | Best |
| Cost @10-min session | ~$1–5 (quadratic growth) | ~$0.50–1.20 (linear) | Similar to 2 | Best at scale | Medium | Best at scale |
| Long-session viability | Poor (2-min/60-min caps, truncation) | Good (memory in our layer) | Good | Good | Best | Good |
| Complexity | Low (not trivial — see Hard constraints) | Low–Medium | Medium | High | High | High |
| Dev speed to demo | Days | ~1–2 weeks | Weeks | Months | Months | Months |
| Perception quality | High (frontier) | High (frontier VLM/look) | High + specialized | Mixed (small models gate) | High | Device-limited |
| Conversation quality | Best | Best | Medium | Medium | Best | Medium |
| Privacy | Worst (continuous upload) | Medium (frames on demand) | Medium | Best | Medium | Best |
| Vendor independence | None | Partial (look tool swappable) | Full | Full | Full | Full |
| Extensibility | Low | Medium | High | High | Highest | Medium |

Two structural insights:
1. **Option 2 is a strict subset of 3/4/5** — the "look-tool + owned frame memory" seam survives every future architecture, so it's the one abstraction worth building early.
2. **(new in v2)** Every provider constraint — truncation, compression, session caps, per-turn re-billing — pushes the same direction: *keep the provider's context small and ephemeral; keep durable state in our layer as compact text.* The architecture that fights this (Option 1 as a product) is fighting the providers' economics.

## D. Critical unknowns

Tracked in [OPEN-QUESTIONS.md](OPEN-QUESTIONS.md). Headlines after v2:

1. **Continuous vs on-demand vision UX gap** — only answerable by building both (Phase 0).
2. **Cost model validation** — v2 has computed estimates; Phase 0 must confirm with real meters (esp. OpenAI's undocumented per-image billing and Gemini's compression behavior under re-billing).
3. **Visual memory representation** — caption+thumbnail log is now the forced MVP baseline; open question is what it must grow into (structured entities? embeddings?).
4. **Latency budget** for vision answers (hypothesis: voice ack <500ms, grounded answer <2.5s).
5. **Hallucination/safety floor** of frontier VLMs on physical guidance — needs the photo eval set.
6. **Session continuity design** (new) — resumption handles, 60-min cap hand-off, backgrounding.
7. **Compression lossiness** (new) — what does Gemini's sliding window silently discard, and does it break "what changed?" mid-session?
8. **Scene-change gating reliability** with cheap local signals (post-MVP).
9. **Provider abstraction depth** — realtime protocols too divergent to abstract the voice loop; abstraction lives at the look-tool and text-LLM seams.

## E. MVP recommendation

**Browser-first web app + event-driven snapshot agent (Option 2), preceded by a 2–3 day two-provider bakeoff of Option 1.** Unchanged from v1 in shape; sharpened in detail:

- **Phase 0 — bakeoff (days):** two throwaway pages: (a) gpt-realtime over WebRTC with `video: true`; (b) Gemini Live over WebSocket at 1 FPS **with `contextWindowCompression` enabled** (mandatory — video sessions die at 2 min without it) and resumption-handle handling for the ~10-min connection lifetime. Harness logs per-turn: timestamps (speech-end → first audio back; look-request → grounded answer), token usage, cost. Run the ~20-item physical-world eval script against both. Deliverable: filled-in cost/latency table + subjective UX verdict on continuous vs on-demand.
- **Phase 1 — MVP (~2 weeks):** browser client (getUserMedia camera + mic), realtime voice loop via the bakeoff winner, vision as an explicit `look` tool with per-call VLM choice (OpenRouter), thin FastAPI backend (token vending, session log, frame archive), and the **caption log memory**: every look stores (thumbnail, timestamp, caption); recent captions re-injected as compact text. Session continuity: handle the simple cases (reconnect, resume) — design the seam, don't gold-plate it.
- Explicitly *not* in MVP: continuous scene watching, local inference, native apps, RAG, multi-domain packs, proactive speech.
- Optional de-risk if voice work stalls: a text+snapshot chat mode exercises the whole perception/memory stack without realtime plumbing — cheap to keep working as a debug surface.

## F. Long-term platform direction

Three independent evolution axes on fixed seams:

1. **Attention axis:** on-demand look → +client scene-change triggers → +local detector/small-VLM gating (Option 4) → continuous world-state maintenance (Option 5), with continuous cloud vision reserved as a burst mode given its cost structure.
2. **Memory axis:** caption log → structured world state (entities/changes/uncertainty) → cross-session memory → embeddings/RAG over manuals & task context.
3. **Generality axis:** single system prompt → domain packs (prompt + tools + RAG corpus + eval set per use case) → third-party pack SDK.

End state = Option 5: background perception maintaining queryable world state, foreground agent (any provider) conversing over it, local-first gating for privacy/cost, uncertainty tracked per assertion.

## G. Concrete next actions

1. **Decide:** browser-first? (strong recommendation: yes)
2. **Decide:** Google AI Studio key for the bakeoff (free tier exists; current tools: OpenAI, OpenRouter, Codex).
3. **Build Phase 0 bakeoff** with the measurement harness — now specced tighter (compression config, resumption handling, per-turn meters).
4. **Draft the ~20-item physical-world eval set** (label reading, part ID, "is this safe", comparison, change detection) — used in Phase 0 and kept forever as the regression suite.
5. Revisit this doc with bakeoff numbers; pick provider; confirm Option 2 seams; then repo structure + interface design.

---

## Research sources (mid-2026 state)

- OpenAI Realtime: [gpt-realtime announcement](https://openai.com/index/introducing-gpt-realtime/), [Realtime guide](https://platform.openai.com/docs/guides/realtime), [webrtcHacks video teardown](https://webrtchacks.com/how-openai-does-webrtc-in-the-new-gpt-realtime/), [pricing](https://developers.openai.com/api/docs/pricing), [real-world cost data](https://hackernoon.com/openai-realtime-api-pricing-in-2026-real-world-data-from-4000-measured-sessions), [session limits (60 min, 32k, truncation)](https://learn.microsoft.com/en-us/answers/questions/5741275/gpt-realtime-maximum-session-length-30-minutes), [community: >30-min sessions](https://community.openai.com/t/realtime-api-hows-everyone-managing-longer-than-30min-sessions/1144295)
- Gemini Live: [overview](https://ai.google.dev/gemini-api/docs/live-api), [session management (durations, compression, resumption)](https://ai.google.dev/gemini-api/docs/live-session), [capabilities](https://ai.google.dev/gemini-api/docs/live-api/capabilities), [tokens (258/sec video, 25/sec audio)](https://ai.google.dev/gemini-api/docs/tokens), [pricing](https://ai.google.dev/gemini-api/docs/pricing), [Firebase AI Logic limits](https://firebase.google.com/docs/ai-logic/live-api/limits-and-specs), [GA on Vertex](https://byteiota.com/gemini-live-api-production-vertex-ai/), [examples repo](https://github.com/google-gemini/gemini-live-api-examples)
- Orchestrators: [LiveKit vs Pipecat (webrtc.ventures)](https://webrtc.ventures/2026/03/choosing-a-voice-ai-agent-production-framework/), [LiveKit Gemini plugin](https://docs.livekit.io/agents/models/realtime/plugins/gemini/), [LiveKit OpenAI plugin](https://docs.livekit.io/agents/models/realtime/plugins/openai/)
- On-device: [FastVLM (Apple)](https://machinelearning.apple.com/research/fast-vision-language-models), [SmolVLM paper](https://arxiv.org/html/2504.05299v1), [SmolVLM in-browser](https://pyimagesearch.com/2025/10/20/running-smolvlm-locally-in-your-browser-with-transformers-js/), [On-device LLMs 2026](https://v-chandra.github.io/on-device-llms/)
- Competitive: [Project Astra](https://deepmind.google/models/project-astra/), [ChatGPT live video](https://dantaylorwatt.substack.com/p/chatting-to-chatgpt-with-live-video), [Meta Ray-Ban Live AI](https://9to5google.com/2024/12/17/metas-ray-ban-smart-glasses-adding-live-ai-that-works-like-googles-project-astra/)
