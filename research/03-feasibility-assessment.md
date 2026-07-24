# VisionDuo — Feasibility Assessment

Date: 2026-07-17. Judges the strategy in [01-architecture-exploration.md](01-architecture-exploration.md) (v5) and [02-implementation-research.md](02-implementation-research.md). Honest probabilities, not cheerleading.

## Verdict up front

| Bar | Definition | Probability | Bottleneck |
|---|---|---|---|
| **Tier 1 — Working demo** | Camera + live voice + grounded answers about the scene, 5-min sessions, one device | **~95%** | None — capability is commodity; failure would be execution accident, not feasibility |
| **Tier 2 — Daily-usable assistant** | Feels live (<2.5s grounded answers), 30+ min sessions, reliable memory of what it saw, usable on a phone, <$1/session | **~70%** | Latency engineering + iOS Safari quirks + session continuity |
| **Tier 3 — Differentiated product** | Better than pointing ChatGPT/Gemini's own app at the scene; retention; a moat | **~40–50%** | Product, not technology: attention policy + memory + domain packs must create value the giants' generic apps don't |

Overall: **the strategy is technically sound and buildable by one developer with AI assistance.** The MVP path deliberately rides on commodity components (realtime APIs, orchestrators, OpenRouter) and reserves custom work for four small, well-scoped modules (look tool, ring buffer, caption memory, attention policy). Nothing in the plan requires research-grade invention. The real risk concentrates in Tier 3 — differentiation — which is a product question the research phase cannot answer.

## Component-by-component confidence

| Component | Evidence status | Confidence | Notes |
|---|---|---|---|
| Browser camera + mic capture | Standard web APIs, verified patterns (grabFrame/canvas fallback) | Very high | iOS papercuts known + mitigations listed (Q19) |
| Realtime voice loop | GA products from two vendors; cascade alternative benchmarked sub-1s in production | Very high | Model bugs exist (gpt-realtime loops); swappable module hedges |
| look() tool seam | Function-calling + image-as-tool-output verified in vendor docs on both providers | High | 1-day spike needed for realtime-session specifics; flagged quirks |
| Frame ring buffer | Simple engineering; memory/thermal on iPhone unverified (Q22) | High | Worst case: shrink buffer, drop to 1 Hz |
| Caption memory | Plain engineering on our side (SQLite + context injection) | Very high | Quality of "what changed?" answers unproven (Q4) — medium |
| Query-aware frame selection | Literature-proven technique (+8–10pp); our integration untested | Medium-high | Cheap cues first; CLIP embeddings only if needed |
| Orchestrator (Pipecat) | v1.0 framework, plugins for both providers, zero-infra transport | High | Demo-grade transport; production swap planned |
| Session continuity | Vendor mechanisms documented (resumption handles, compression) | Medium | Fiddly engineering; degrades UX if wrong, doesn't block MVP |
| VLM answer quality | Frontier VLMs strong at OCR/object ID; 4.6–6.1% hallucination floor, worse on counting/negatives | Medium | Cannot be engineered away; must be *designed around* (uncertainty language, verification looks, refusal policy) |
| Vision-answer latency <2.5s | Production stacks report 2.0–4.5s (Q21) | **Medium — weakest link for Tier 2** | Speak-then-look pattern + fast VLM hosts (Groq-class TTFT 0.6–0.9s) are the levers |
| Cost <$1/session | Computed model, event-driven design | High | Continuous-vision mode would break it; that's why it's not default |

## Risk register (likelihood × impact, with mitigations)

1. **Latency disappoints (M × H).** Reported 2.0–4.5s loops vs our 2.5s bar. Mitigations: speak-then-look, pre-encoded frames, Groq/Cerebras-class VLM hosts, stream VLM→TTS. Phase 0 measures per-stage before we commit. If floor is truly ~4s, product reframes toward "considered second opinion" not "instant copilot" — damaged, not dead.
2. **VLM hallucination on safety-adjacent asks (M × H).** 5%+ base error is incompatible with "is this safe to touch" answered confidently. Mitigation is *policy*: uncertainty phrasing, second-look verification, hard refusal categories (electrical, medical, structural), eval set with negatives. Residual risk: users over-trust anyway — a product-design burden the plan already names.
3. **iOS Safari sabotages sessions (M × M).** Permission re-prompts, muting, backgrounding. Mitigations listed (Q19); worst case MVP demos on Android/desktop while iOS narrows to Chrome-on-iOS or native later. Embarrassing, not fatal.
4. **Giants absorb the category (H × M for MVP, H × H for Tier 3).** ChatGPT/Gemini/Astra/Meta glasses all ship "see and talk." Nothing we build at the capability layer is defensible. Defense: the plan's differentiation axes (memory, attention policy, domain packs, deployability into niches the giants won't serve). This is the honest weak point of the whole venture — it's a bet on product focus, not technology.
5. **Provider churn (H × L).** APIs/prices moved 3× during this research alone. Mitigations: seams (look tool, OpenRouter routing, swappable voice loop), open-model fallbacks now exist (Qwen3-Omni for the whole loop, Moondream 3 per look — see [04-tools-landscape.md](04-tools-landscape.md)).
6. **Cost model wrong (L × M).** Computed from official token rates; Phase 0 meters validate. Even 3× error keeps event-driven sessions under ~$3.
7. **Solo-founder scope creep (M × H).** Six architectures, three evolution axes — the research is broad by design, but the build must stay on the narrow Phase 0 → Phase 1 path. Mitigation: the five ordered spikes; anything not on the list is deferred by default.

## What would change the verdict

- **Upgrade to ~85% Tier 2:** Phase 0 shows grounded answers consistently under ~2s and Gemini/OpenAI session costs at or below the model.
- **Downgrade below 50% Tier 2:** measured latency floor >4s with speak-then-look already applied, *or* iOS Safari proves unable to hold a 10-min foreground camera+audio session, *and* Android/desktop-only is unacceptable for the product vision.
- **Tier 3 reassessment trigger:** first 10 external test users — if none returns for a second session unprompted, the differentiation thesis (memory + attention + domain focus) needs rework before more engineering.

## Kill criteria (agreed-upon early, so we don't rationalize later)

- Two weeks of latency work cannot get perceived response under ~3.5s → stop, reframe product.
- Eval set shows >15% hallucination on our physical-guidance items across all frontier VLMs → stop safety-adjacent claims entirely; reframe as inspection/description tool.
- Cost per active hour cannot be brought under Matteo's target (to be set — Q2) with event-driven design → rethink before building more.
