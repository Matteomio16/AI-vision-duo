# VisionTutor — Deutsch (use-case pack #1)

German tutor "Lena" that teaches through what she sees: objects around you become vocabulary, your spoken attempts get corrected in context ("das ist keine Flasche, das ist eine Tasse"). Levels A1/A2/B1 picked before each lesson.

First proof of the domain-pack pattern from the research: the core (`app/`) is untouched except for additive parameters on `run_bot` (system_instruction, greeting, memory_scope). This pack = a prompt ([prompt.py](prompt.py)) + a thin server ([server.py](server.py), port 8091) + its own UI skin ([client/](client/)). Tutor sessions live in their own memory scope (`tutor-de`), so Lena's cross-session memory (what vocabulary you learned) never mixes with the main assistant's.

## Run

```powershell
python -m usecases.tutor.server
```

Open http://localhost:8091 → pick level → Start lesson.

## Verified by automation (2026-07-19)

Level picker → prompt calibration (A1/A2/B1 each produce the right instruction), Gemini connect with the Lena persona, greeting trigger, scoped memory (no leakage from the main assistant), speaking-state indicator wiring, mobile layout (375px), teardown. Untested until a human runs it: actual German audio quality, correction behavior, vision-grounded vocab.

## Ideas for v2 (post-first-lesson)

- Vocab notebook: extract taught words from transcripts into a per-student list; quiz mode from it
- More languages (prompt is parametric except the persona)
- Lesson recap card after disconnect (from the session summary)
