"""Example wiring: how this repo's own demo app consumes core/.

Everything reusable lives in core/. This file only picks the values for one
particular assistant.
"""

from core import SessionStore, VisionConfig, run_vision_session

from app import config

store = SessionStore(
    config.DB_PATH,
    summary_api_key=config.GEMINI_API_KEY,
)


def _api_key(backend: str) -> str:
    return config.OPENAI_API_KEY if backend == "openai" else config.GEMINI_API_KEY


async def run_bot(
    webrtc_connection,
    *,
    system_instruction: str | None = None,
    greeting: str | None = None,
    memory_scope: str = "default",
    language: str | None = None,
    backend: str | None = None,
):
    backend = backend or config.BACKEND
    vision_config = VisionConfig(
        api_key=_api_key(backend),
        system_instruction=system_instruction or config.SYSTEM_INSTRUCTION,
        language=language,
    )
    await run_vision_session(
        webrtc_connection,
        vision_config,
        backend=backend,
        store=store,
        memory_scope=memory_scope,
        greeting=greeting,
    )
