# Architecture

## What this is

`core/` is an implementation layer over a live multimodal model. It is not an API wrapper — Pipecat already wraps the APIs, and wrapping them again would add nothing. What is missing between "the API works" and "the assistant is usable" is a set of behaviours nobody's SDK provides, because each one only shows up once you have a real camera pointed at a real room.

Those behaviours are the whole product:

- knowing **when** a frame is worth sending
- keeping the model **honest** about whether it can currently see
- keeping two VAD clocks from **fighting**
- remembering across sessions **without fabricating** memories

Everything else here is scaffolding around those four.

## Shape

```
browser (camera + mic)
   │  WebRTC
   ▼
SmallWebRTCTransport ──── SileroVADAnalyzer (required, see gotchas)
   │
   ▼
RTVIProcessor            client-facing events
   │
   ▼
VideoGate                ◄── the interesting part
   │                         · throttle to target_fps
   │                         · burst on motion or speech
   │                         · inject camera on/off state
   ▼
user aggregator
   │
   ▼
LLM service              gemini_backend | openai_backend
   │
   ▼
SessionLogger            transcripts + token usage → SQLite
   │
   ▼
transport.output() ──► assistant aggregator
```

`run_vision_session` in [`core/session.py`](../core/session.py) assembles exactly this. The pipeline is identical for every backend; only `create_llm` changes.

## Why continuous video, not snapshots

The obvious design is a tool call: the model decides it needs to see, calls `look_at_camera()`, gets an image back. It is cheaper, it fits every existing agent framework, and it is what an MCP server would have to do.

It was tried and it lost. Two reasons:

**The model doesn't know when to look.** Deciding to call `look()` requires already knowing something visual changed — which requires having looked. In practice it under-calls badly: the user holds something up, and the assistant answers from stale context because nothing prompted it to check.

**Round-trip latency breaks the conversational feel.** A tool call is a full extra hop mid-turn. The thing that makes this feel like a video call rather than a chatbot with a camera is that the model is *already looking* when you start talking.

So the frame gate lives below the model, not above it. The model never decides when to see; it simply always can, and the gate decides how often that costs anything. This is also why **there is no MCP server here** — MCP is request/response, and cannot carry a continuous bidirectional stream. An MCP version would necessarily be the snapshot design.

## Why frame gating is where the intelligence goes

Given continuous video, frame rate is the single dial controlling both cost and quality, and a fixed rate is wrong in both directions: too high while nothing moves, too low the instant something does.

`VideoGate` runs a baseline rate with two burst triggers:

- **Motion** — mean delta against the last frame *the model saw*, over a strided pixel sample. Cheap enough to run on every frame.
- **Speech start** — the user talking is the strongest available signal that the next frame matters, and it fires *before* the question reaches the model. Motion alone is too late: lifting an object is motion, but the burst would arrive after the question.

Both are heuristics reading the physical situation, which is why they belong in a shared layer rather than in each application.

## Why the model has to be told it is blind

Covered in detail in [gotchas.md](gotchas.md). Architecturally the point is: **camera state is not a property the model can observe**, so it has to be a message. `VideoGate` is the only component that knows whether frames are arriving, so it owns injecting that state — which is why a rate limiter also holds the context reference. That coupling is deliberate, not an accident of layering.

## Backends

A backend is one function:

```python
def create_llm(config: VisionConfig) -> LLMService
```

Two ship: [`gemini_backend.py`](../core/gemini_backend.py) and [`openai_backend.py`](../core/openai_backend.py). Pass your own callable to `backend=` for anything else.

The OpenAI adapter exists mainly to keep the abstraction honest. If `VisionConfig` were secretly Gemini-shaped, adding a second backend would have forced changes above it — it didn't, which is the evidence that the gating, memory and camera-state logic really are provider-independent.

They are not equivalent in behaviour. OpenAI bills each forwarded frame as an image input and has no low-resolution mode, so the same `target_fps` costs more; and its turn detection is semantic rather than silence-based, so `patient_turn_detection` maps to `eagerness="low"` rather than a millisecond threshold. Same intent, different mechanism.

## Memory

SQLite, three tables (`sessions`, `events`, `usage`), one `SessionStore` per application. Sessions are summarized on disconnect; the newest summary for a scope is loaded as opening context.

Two design constraints, both learned the hard way:

- **Scoped.** Assistants sharing a database must not share a memory chain.
- **Refuses to summarize nothing.** Sessions with no user speech produce no summary. Without this, the summarizer invents detail from a greeting, that fiction is stored as fact, and it compounds across sessions.

Memory is optional. `store=None` gives a fully stateless assistant, and the pipeline drops `SessionLogger` entirely.

## Layout

| Path | Role |
| --- | --- |
| `core/` | The reusable layer. No application logic, no prompts, no web server. |
| `app/` | Example application. Picks values, owns a prompt, serves a client. |
| `usecases/` | Domain packs — same core, different prompt and UI. |
| `client/` | Browser client. No build step. |
| `tests/` | Fake clock, synthetic frames, no network. |
| `docs/` | This, plus quickstart and gotchas. |
| `research/`, `spikes/` | The trail that produced the decisions above. |

`app/` is deliberately thin. If something in it looks reusable, it belongs in `core/` — that boundary is the point of the split.
