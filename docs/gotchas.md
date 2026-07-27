# Gotchas

Everything here cost real debugging time. Most of it is not in any API doc, because none of it is a bug — it is what happens when a live model, a WebRTC transport and a webcam all behave exactly as documented and the combination still feels broken.

Each entry is a symptom first, because that is how you will arrive.

---

## "It confidently describes things that aren't there"

**Symptom.** You cover the camera, close the laptop lid, or the video track drops. The assistant carries on answering visual questions in detail, describing a scene from a minute ago as if it were live.

**Cause.** The model has no concept of a video feed. It sees a context window with images in it. When images stop arriving, nothing tells it anything changed — the most recent image is still right there, and it answers from that.

**Fix.** Tell it, in-context, that it has gone blind:

```
[system note: camera feed stopped — you can NOT see anything now.
Briefly tell the user you lost the video.]
```

Two details make or break this:

- **The system instruction must pre-authorize the notes.** Add something like *"System notes in [brackets] tell you the true camera state; trust them over your intuition."* Without it the model treats the note as user text to be reasoned about and sometimes argues with it.
- **The note alone is not enough.** Injecting a message does not make the model speak. You have to push an `LLMRunFrame` too, or it sits silent — still believing it can see — until the user happens to speak again.

This is `VideoGate._set_camera_state` in [`core/processors.py`](../core/processors.py). Detection is a timer: video frames stop, but audio frames keep arriving, so audio doubles as the clock for noticing that video stopped.

---

## "The model insists it can't see anything, and it's right"

**Symptom.** Camera light is on, the browser preview shows video, WebRTC negotiated successfully, and the model says it has no visual input. No errors anywhere.

**Cause.** Pipecat's transport negotiates the video track but does not subscribe to it. Frames stay in the browser.

**Fix.** Two calls in `on_client_connected`:

```python
await transport.capture_participant_video("camera")
await transport.capture_participant_video("screenVideo")
```

The second is screen sharing. Omit it and screen share silently produces nothing, which looks identical to the camera case.

---

## "Nothing responds to speech at all"

**Symptom.** Audio is clearly flowing. Nothing downstream ever fires — no turn frames, no transcription, no response.

**Cause.** Live models run their own VAD server-side, so removing the local VAD analyzer looks like an obvious optimization. It isn't. Without a local analyzer the transport never emits `UserStartedSpeakingFrame` / `UserStoppedSpeakingFrame`, so nothing in your pipeline learns a turn happened, including your own processors.

**Fix.** Keep it, always:

```python
TransportParams(..., vad_analyzer=SileroVADAnalyzer())
```

You are running two VADs. That is not a mistake — see the next entry.

---

## "It keeps cutting me off mid-sentence"

**Symptom.** Pause to think and the assistant jumps in. Interruptions land unpredictably. Short utterances come back garbled or transcribed as a different language. Sessions feel jumpy in a way no single setting explains.

**Cause.** Two VAD clocks, one local and one server-side, disagreeing about when your turn ended. The local one is required (above); the remote one is not optional either. Each independently decides you have stopped talking, and at default sensitivity the remote one is eager — an ordinary thinking pause reads as end-of-turn. The pipeline then sees your continued sentence as a *new* turn interrupting the first.

**Fix.** Make the remote VAD more patient. `patient_turn_detection=True` (the default) does this per backend:

```python
# Gemini
GeminiVADParams(
    end_sensitivity=EndSensitivity.END_SENSITIVITY_LOW,
    silence_duration_ms=800,
)

# OpenAI Realtime
SemanticTurnDetection(eagerness="low")
```

**Confidence: this is the best available explanation, not a proven one.** The symptoms all fit two-clock disagreement and the tuning helps, but it has not been isolated under controlled conditions — that needs instrumented A/B runs with a real microphone. If you have measurements, they would be genuinely useful.

---

## "The bill is enormous"

**Symptom.** A ten-minute session costs multiples of what you estimated.

**Cause.** A webcam produces ~30 fps. Forwarded naively, that is 18,000 images for a ten-minute call. Live video pricing assumes you are sending far less.

**Fix.** Gate the frames. `VideoGate` passes `target_fps` (default 0.75, i.e. one frame every ~1.3s) and escalates to `burst_fps` only when the next frame actually matters. On Gemini, also set `media_resolution=GeminiMediaResolution.HIGH` deliberately rather than by default — it is a real cost lever.

Rough shape at these defaults: single-digit cents per minute on Gemini Live. Measure your own; it moves with model and resolution.

**Do not gate on a fixed timer alone.** A pure timer either wastes money on a static scene or leaves the model looking at a stale one. The interesting part is *when* you burst.

---

## "It describes the wrong thing when I ask about what I'm holding"

**Symptom.** You hold something up and ask about it. The assistant describes the room from a moment ago, or an object in the background. Ask again and it gets it right.

**Cause.** At 0.75 fps the newest frame the model has can be over a second old — and it is precisely the moment *before* you held the thing up, because holding it up is what prompted the question.

**Fix.** Burst on `UserStartedSpeakingFrame`, not just on motion. When the user starts talking, a fresh frame is about to become the most important thing in the context window.

```python
elif isinstance(frame, UserStartedSpeakingFrame):
    self._start_burst(time.monotonic(), "speech-triggered")
```

Motion bursting alone does not cover it: lifting an object *is* motion, but the burst arrives after the question already went out.

Diff against **the last frame the model actually saw**, not the last frame that arrived. The question is "has the scene changed since the AI looked?" — diffing consecutive dropped frames answers a different question and misses slow drift entirely.

---

## "It remembers things that never happened"

**Symptom.** A new session opens by referring to objects or activities from "last time" that do not exist. The fabrications get more elaborate over successive sessions.

**Cause.** Summarizing every session, including ones where the user connected, heard the greeting, and left. Asked to summarize a bare greeting, the model produces plausible detail. That fiction is stored, loaded as fact next session, and can then be summarized *again* — it compounds.

**Fix.** Two parts, both needed:

1. **Do not summarize sessions with no user speech.** `end_session` checks `any(role == "user" ...)` and stores nothing otherwise. An empty summary is skipped by the lookup, so the last *real* memory survives instead of being buried under an empty one.
2. **Constrain the summarizer.** *"Use ONLY facts explicitly present in the transcript. Never infer, extrapolate, or invent. If almost nothing happened, say exactly that."*

---

## "My other assistant's memories are showing up here"

**Symptom.** Your cooking assistant greets the user by referring to their German lesson.

**Cause.** One database, one memory chain.

**Fix.** The `scope` column, and `memory_scope=` on every session. Different assistant, different scope. Retrofitting this is annoying — do it before you build the second assistant, not after.

---

## "Two bots are talking over each other"

**Symptom.** Choppy, garbled audio. The assistant seems to interrupt itself. Transcripts come out fragmentary. Looks exactly like a VAD or latency problem.

**Cause.** Not a pipeline problem at all — a UI one. The user clicked Connect twice. Each click opens a full session; both bots consume the microphone and both talk.

**Fix.** Disable the connect button on click, re-enable it in exactly three places: on ready, in the error path, and in teardown. Miss one and the button is permanently dead.

Diagnostic that finds this fast: check session start times in the database. Three sessions within a few seconds of each other is the tell.

---

## "The transcript switched to Korean"

**Symptom.** Mid-session, transcription starts coming back in a language nobody spoke.

**Cause.** With no language pinned, ASR re-detects per utterance. A short or noisy utterance can be confidently misidentified, and it happens per-turn, so it flips back and forth.

**Fix.** Pin it when the session is monolingual:

```python
VisionConfig(..., language="en")
```

**Do not pin it for genuinely bilingual sessions.** A language tutor mixing English and German needs it free — the pin costs you the other language.

---

## "It won't transcribe my mispronunciation"

**Symptom.** A learner mispronounces a word and the transcript shows the *correct* word. Pronunciation feedback becomes impossible: you cannot show someone what they actually said.

**This one has no fix at this layer.** Live-model ASR is generative — it self-corrects toward the word you plausibly meant. That is a feature everywhere except here, and it cannot be prompted away, because the correction happens before any text you could influence.

Real pronunciation feedback needs a phoneme-level scorer as a separate component. Budget for it as its own build rather than expecting to configure your way there.

---

## Pipecat API surface

Version-sensitive; current as of pipecat 1.5.0.

- `GeminiLiveLLMService` lives at `pipecat.services.google.gemini_live.llm`. Older paths and most search results are wrong.
- `GeminiLiveLLMSettings` is a standalone class, not nested under the service.
- `GeminiVADParams` is a pydantic model, not a dataclass — construct it with keywords, and `dataclasses.fields()` on it will fail.
- `OpenAIRealtimeLLMSettings` *is* a dataclass, and takes `model=`. Passing `model=` to the service constructor instead is deprecated.
- Enums come from `google.genai.types`, not from pipecat: `EndSensitivity.END_SENSITIVITY_LOW`, not the bare string.

---

## Windows

- **Emoji crash pipecat's logging.** Pipecat's banner contains non-ASCII characters, and the default Windows console encoding cannot render them, so your server dies at import with a `UnicodeEncodeError`. Fix at the top of your entrypoint, before other imports:

  ```python
  import sys
  sys.stdout.reconfigure(encoding="utf-8")
  sys.stderr.reconfigure(encoding="utf-8")
  ```

  `PYTHONUTF8=1` in the environment works too.

- **PowerShell's `Set-Content` writes UTF-16 by default.** Write a `.py` or `.env` file that way and Python cannot read it, with an error that does not mention encoding. Use `-Encoding ascii` or `-Encoding utf8`.

- **Port 8090 is often taken** by `WsToastNotification.exe`. Not something you did.

- **The first bind triggers a firewall prompt.** If a server appears to start but nothing connects, check for a dialog behind your windows before debugging anything else. `Get-NetTCPConnection -LocalPort <port>` confirms whether it is actually listening.
