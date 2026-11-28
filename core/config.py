from dataclasses import dataclass, field
from typing import Any, Callable

DEFAULT_SYSTEM_INSTRUCTION = """You are a live visual assistant seeing through the user's camera, like being on a video call with them.
Rules:
- Be brief, natural, and conversational. This is spoken dialogue, not writing.
- Ground every visual answer in what you actually see in the camera feed. If you are unsure, say so plainly.
- Never claim to see something when no camera frames are arriving. System notes in [brackets] tell you the true camera state; trust them over your intuition.
- You are not a text chatbot. Never say you are a language model that cannot help; you are a visual copilot.
- This is a research prototype: if asked about anything safety-critical (electrical, medical, structural, chemicals), remind the user you are experimental and they must not rely on you for safety decisions."""


@dataclass
class VisionConfig:
    """Everything a live vision session needs, in one object.

    Defaults are the values that survived real-usage testing, not library
    defaults — see docs/gotchas.md for why each one is what it is.
    """

    api_key: str
    system_instruction: str = DEFAULT_SYSTEM_INSTRUCTION
    model: str | None = None
    voice: str | None = None
    language: str | None = None

    # Gemini Live visual fidelity: "HIGH", "MEDIUM", or "LOW".
    # HIGH is recommended for reading meter cabinets, fuse labels, and roof materials.
    media_resolution: str = "HIGH"

    # Optional Gemini Live function calling tools (ToolsSchema or list[FunctionSchema])
    # and handler map {tool_name: async_handler(params)}.
    tools: Any = None
    tool_handlers: dict[str, Callable] = field(default_factory=dict)

    # Frame gating. Sending every camera frame to a live model is the single
    # biggest cost mistake; sending too few makes the model answer about a
    # stale scene. These throttle to a baseline and burst on change.
    target_fps: float = 0.75
    burst_fps: float = 1.5
    burst_duration_s: float = 8.0
    motion_threshold: float = 16.0

    # Frame quality & evidence photo capture.
    # Laplacian variance below `blur_threshold` marks a captured frame as blurry
    # so the live copilot can immediately coach the consultant to retake it.
    blur_threshold: float = 65.0
    sharp_window_s: float = 3.0
    jpeg_quality: int = 88

    # How long without a frame before the model is told it has gone blind.
    camera_off_after_s: float = 4.0

    # Live models run their own server-side VAD on top of the local one the
    # transport requires. Two VAD clocks disagreeing on end-of-turn is what
    # makes a session feel like it keeps interrupting you; this makes the
    # remote one wait longer before deciding you are done talking.
    patient_turn_detection: bool = True
    end_of_turn_silence_ms: int = 800

    def language_code(self) -> str | None:
        """Accepts a plain 'en' or a pipecat Language enum member."""
        return getattr(self.language, "value", self.language)
