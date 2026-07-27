"""Live camera AI assistants, without the parts that took a month to get right.

    from core import VisionConfig, run_vision_session

    config = VisionConfig(api_key=os.environ["GEMINI_API_KEY"])
    await run_vision_session(webrtc_connection, config)

See docs/quickstart.md for a full server, and docs/gotchas.md for why the
defaults are what they are.
"""

from core.config import DEFAULT_SYSTEM_INSTRUCTION, VisionConfig
from core.memory import SessionStore
from core.processors import SessionLogger, VideoGate
from core.session import run_vision_session

__all__ = [
    "DEFAULT_SYSTEM_INSTRUCTION",
    "SessionLogger",
    "SessionStore",
    "VideoGate",
    "VisionConfig",
    "run_vision_session",
]
