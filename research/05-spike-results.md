# VisionDuo — Spike Results

## Spike 1 — Gemini Live probe (2026-07-18, model gemini-3.1-flash-live-preview)

Three runs, same 8-question test script, laptop Chrome, 768px frames. Raw JSONs in Matteo's Downloads (`spike1-metrics-*.json`).

| | Run 2: audio-only | Run 3: 0.5 FPS | Run 1: 1 FPS |
|---|---|---|---|
| Duration | ~82s (2 merged mini-sessions) | 3.9 min | 5.2 min |
| Frames sent | 0 | 114 | 310 |
| Median turn latency | ~1.43s | ~1.42s (outliers 4.3s, 8.9s) | ~1.35s (range 0.6–2.2s) |
| Billed tokens in/out | 7,279 / 1,434 | 146,073 / 2,574 | (meter bug — last-context only) |
| Cost per 10 min | **$0.28 measured** | **~$1.20 measured** | ~$2+ estimated |
| Context (last turn) | 2k | 13.1k | 27.6k (compression capping) |

### Findings

1. **FaceTime standard met.** Matteo verdict run 1: "FaceTime-ish, really really good — live conversing with an AI seeing what I see." Run 3 (0.5 FPS): "general feeling the same."
2. **Latency is vision-independent**: ~1.4s median across all configs → frames cost money, not time. Well under the 2.5s bar; beats the 2.0–4.5s reported for cascaded production loops (Q3, Q21 partially answered for the native-session path).
3. **Cost scales with FPS as modeled** (Q2): $0.28 (audio) → ~$1.20 (0.5 FPS, in budget) → ~$2+ (1 FPS, over budget). Sliding-window compression held context bounded (13k–28k) as designed.
4. **0.5 FPS degradation is specific**: fast-moving objects missed (phone passed in front) — one frame per 2s can't catch motion. Everything else held.
5. **"What changed?" + negative tests passed** at both FPS settings; nothing needed re-showing in 4–5-min sessions (Q17: no observed compression loss at this session length).
6. **Perceptual hallucination confirmed** (Q5): audio-only run, zero frames sent → model claimed to see "black screen / white wall". Hard MVP requirement: inject true camera state into model context at all times.
7. **Model quirk**: one episode of canned "I'm just a language model, I can't help" persona-slip mid-session. Known model-class issue; system-prompt hardening + recovery nudge needed in MVP.
8. **Missing capability noted** (Q23, parked): niche entity recognition (F1 drivers) needs live web grounding; only famous ones identified.
9. Mechanics verified live: ephemeral tokens, sliding-window compression, resumption handles captured, barge-in interruption clean (4 events across runs), no GoAway under 10 min.

### Consequences for Checkpoint A

- Continuous vision @0.5 FPS is a viable, in-budget default; 1 FPS reserved as a "high-motion" mode.
- Spike 2 (OpenAI event-driven) must match: feel vs $1.20/10min vs 1.4s latency. Its wins would be per-look pricing and possibly motion (snapshot at full res on demand); its risk is "photo-ish" feel.
- MVP must add regardless of provider: camera-state injection, persona-slip recovery, cross-session memory (amnesia experienced first-hand), and eventually a motion-burst mode (temporary FPS raise on detected motion — cheap client-side trigger).

## Spike 2 — OpenAI gpt-realtime probe (2026-07-18, WebRTC snapshot-on-demand)

| | Camera off (37s) | Camera on (4.1 min) |
|---|---|---|
| Median turn latency | **~0.38s** | ~0.92s (rising 0.4→1.6s as context grew) |
| Usage | 2k in / 0.8k out | 147k in (79% cached; **115k image tokens**) / 5.4k out |
| Est. cost / 10 min | (included below) | **$1.45/10min MEASURED** — dashboard billed $0.68 for both runs (148,899 tokens, matching our meters token-for-token); image tokens mostly cached-rate |
| Interruptions | clean | clean (13 events) |

### Findings

1. **Voice latency clearly better than Gemini**: 0.4s blind, ~0.9s with vision (vs Gemini's flat 1.4s). OpenAI wins raw conversational snappiness.
2. **Scene awareness clearly worse — the predicted event-driven failure mode, observed exactly**: answered visual questions *before* looking; after camera moved, stayed stuck on the last-seen scene until explicitly told to look again ("needed re-showing" — the thing that never happened on Gemini). Matteo: "clearly less precise than the Gemini one."
3. **Change detection failed**: missed a shifted pillow; misattributed the removal to a box that had appeared for one frame earlier. Gemini passed the same test cleanly. Temporal/scene continuity is where continuous ingestion beats snapshots.
4. **Camera-state injection validated** (small sample): with the session told "camera is OFF", no blind hallucination occurred — the spike-1 mitigation works.
5. **Snapshot-on-demand cost, measured**: $0.68 for ~4.7 min total → ~$1.45/10min — comparable to Gemini's ~$1.20 (which itself rests on placeholder per-token prices). 115k image tokens flowed (~3.1k/response) but were mostly cached re-sends at the cheap rate. Conclusion: **cost is a wash between the two arms; the decision rests entirely on feel and scene awareness**, where Gemini won. Dashboard also validated our meter: billed tokens matched page-side counts exactly (148,899).

## Checkpoint A — decision record (2026-07-18)

**Data verdict: the two arms split exactly along the researched fault line.** OpenAI = faster mouth, staler eyes; Gemini = slower mouth (still under bar), continuously-current eyes. The product standard is "FaceTime with an AI" — staleness is the one unforgivable failure against that standard, and fixing OpenAI's staleness means building the full attention-policy machinery immediately.

**Recommendation (ratified by Matteo — pending):** MVP perception+voice core = **Gemini Live, continuous video @0.5 FPS** (measured in-budget at ~$1.20/10min, feel equal to 1 FPS), plus, in our layer:
- **Motion burst**: client-side motion detection temporarily raises to 1–2 FPS (fixes the fast-object miss cheaply)
- **Camera-state injection** (validated in spike 2)
- Persona-slip hardening in system prompt + recovery nudge
- Caption memory + persistence (the amnesia fix; unchanged from research)

OpenAI stays as: fallback voice provider, and per-look VLM candidate for future event-driven modes. The look-tool/ring-buffer seam remains in the architecture — it becomes the *cost-optimization path* (drop FPS when scene is static), not the MVP default.

Remaining spikes: #3 Pipecat seam (now specifically with the Gemini Live plugin), #4 iPhone ring buffer (now doubles as motion-burst prototype), #5 VLM comparison (deprioritized — no longer MVP-blocking).

## Spike 3 — Pipecat seam test (2026-07-18) — PASSED

Pipecat 1.5.0 pipeline: SmallWebRTC transport → **custom VideoGateProcessor** → aggregators → GeminiLiveLLMService (gemini-3.1-flash-live-preview) → out. Verified live: greeting on connect (TTFB 0.54s), full voice conversation with clean barge-in (Gemini server VAD), input transcription, usage metrics per turn, and screen-share video reaching Gemini *through our processor* (model correctly described the user's screen).

Integration lessons (all now encoded in bot.py — the MVP's skeleton):
1. Class moved: `pipecat.services.google.gemini_live.llm` → `GeminiLiveLLMService` + standalone `GeminiLiveLLMSettings` (has native `context_window_compression`, `media_resolution`, `proactivity` fields). Pin the model — Pipecat's default was stale.
2. UI package renamed `pipecat-ai-prebuilt`; Windows needs `PYTHONUTF8=1`.
3. `SileroVADAnalyzer` on TransportParams required — without local VAD the turn loop never fires for realtime services.
4. **Video frames flow only after `transport.capture_participant_video("camera"/"screenVideo")`** — the non-obvious one; transport receives tracks but doesn't read them unless captured.
5. Greeting kick-off = `context.add_message` + `LLMRunFrame` on connect.
6. Prebuilt Playground UI has screen share, no camera toggle — fine for spikes; MVP ships its own client.
7. PipelineTask/PipelineRunner deprecated in favor of PipelineWorker/WorkerRunner (works with warnings; migrate during MVP build).

MVP build notes from observed quality gaps: (a) screen text was hard for the model to read — set `media_resolution` higher and/or send larger frames for detail tasks; (b) audio from a playing video was transcribed as user speech — mic echo/system-audio leakage needs attention in the client (echo cancellation, possibly push-to-talk fallback).

**Stage A verdict: done.** Spike 4 (iPhone ring buffer) runs in parallel with Stage B; spike 5 deprioritized. Next: MVP build on this skeleton.
