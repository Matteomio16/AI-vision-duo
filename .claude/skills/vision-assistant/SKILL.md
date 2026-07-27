---
name: vision-assistant
description: Build a live camera AI assistant — continuous video and voice streaming to a model that can see and talk back, like a video call. Use when adding live vision, camera streaming, screen-sharing assistants, or real-time visual Q&A to a project, or when working with Gemini Live / OpenAI Realtime video.
---

# Building a live vision assistant

Scaffold on top of `core/` in this repo. It is plain Python — import it, do not reimplement it.

## Before writing anything

Read [`docs/gotchas.md`](../../../docs/gotchas.md). It is not background reading; it is the reason this layer exists. Every entry is a failure that looks like a different bug than it is, and several are silent — the naive implementation appears to work and is wrong.

The three that will bite fastest:

1. Frames never reach the model unless you call `capture_participant_video("camera")` **and** `("screenVideo")` on connect.
2. Removing the local `SileroVADAnalyzer` because the model has its own VAD kills turn detection entirely.
3. When video stops, the model keeps confidently describing the last thing it saw. It must be *told*, in-context, plus given an `LLMRunFrame` — otherwise it stays silent and still believes it can see.

## Minimum viable session

```python
from core import VisionConfig, run_vision_session

config = VisionConfig(
    api_key=os.environ["GEMINI_API_KEY"],
    system_instruction="You are a live visual assistant. Be brief and conversational.",
)

await run_vision_session(webrtc_connection, config)
```

The server routes and browser client are in [`docs/quickstart.md`](../../../docs/quickstart.md). Copy [`app/server.py`](../../../app/server.py) and [`client/`](../../../client) rather than writing them — the `PATCH /api/offer` trickle-ICE route in particular never varies and is easy to get subtly wrong.

## Decisions to make with the user

- **Backend.** `backend="gemini"` (default) or `"openai"`. Gemini is cheaper for continuous video; OpenAI bills every frame as an image input and has no low-resolution mode, so drop `target_fps` if using it.
- **Memory.** Omit `store=` for stateless. With a `SessionStore`, pick a `memory_scope` per assistant — sharing a scope between two assistants makes each one boot up remembering the other's conversations.
- **Language.** Pin `language="en"` for monolingual sessions or ASR will drift mid-session into languages nobody spoke. Leave it unset for genuinely bilingual ones (a language tutor needs it free).
- **Frame rate.** `target_fps=0.75` is the tested default and the main cost dial. Raise for fast-moving scenes, lower for cost.

## Writing the system instruction

Two clauses are load-bearing, not stylistic. Include them in every prompt:

- *"System notes in [brackets] tell you the true camera state; trust them over your intuition."* Without this the model argues with the camera-state notes instead of obeying them.
- *"Ground every visual answer in what you actually see. If you are unsure, say so."* Otherwise it fills gaps confidently.

Start from `DEFAULT_SYSTEM_INSTRUCTION` in [`core/config.py`](../../../core/config.py) and add the domain on top. [`usecases/tutor/prompt.py`](../../../usecases/tutor/prompt.py) is a worked example.

One non-obvious prompt rule, if the user will hold objects up: state explicitly that whatever is being held or pointed at is the current subject. Without it the model wanders to more interesting objects in the background.

## Don't

- **Don't build a `look_at_camera()` tool instead of streaming.** It is the obvious design and it loses: the model under-calls it because deciding to look requires already having looked, and the extra round-trip breaks the conversational feel. This is also why there is no MCP server here — MCP is request/response and cannot carry a continuous stream. See [`docs/architecture.md`](../../../docs/architecture.md).
- **Don't forward every camera frame.** ~30fps naive is thousands of images per session. `VideoGate` handles this; use it.
- **Don't reimplement `VideoGate` or `SessionStore`.** The behaviour that looks incidental — bursting on speech start, diffing against the last frame the *model* saw, refusing to summarize sessions where the user never spoke — is the part that took the debugging.

## Verifying

```bash
python -m pytest tests/ -q
```

Runs without an API key or network. If you change gating or memory behaviour, these tests are what tells you whether you broke it.

For live testing you need a real microphone and camera; automated checks cannot cover turn-taking or transcription quality.
