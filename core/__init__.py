"""Live camera AI assistants tailored for Reonic Site Visit Copilot.

Built on VisionDuo's proven live-vision core (adaptive frame gating, camera-state
honesty, dual-VAD tuning, scoped memory) and extended with:
- Pure-NumPy frame sharpness / blur scoring and best-frame buffering
- On-demand & Gemini-tool-triggered evidence photo capture (JPEG + metadata)
- Native Gemini Live function calling support
- Structured artifact, observation, and hazard persistence in SQLite
"""

from core.config import DEFAULT_SYSTEM_INSTRUCTION, VisionConfig
from core.memory import SessionStore
from core.processors import (
    CapturedPhoto,
    SessionLogger,
    VideoGate,
    compute_sharpness,
)
from core.session import LiveSessionHandle, run_vision_session

__all__ = [
    "CapturedPhoto",
    "DEFAULT_SYSTEM_INSTRUCTION",
    "LiveSessionHandle",
    "SessionLogger",
    "SessionStore",
    "VideoGate",
    "VisionConfig",
    "compute_sharpness",
    "run_vision_session",
]
