from google.genai.types import EndSensitivity

from pipecat.services.google.gemini_live.llm import (
    ContextWindowCompressionParams,
    GeminiLiveLLMService,
    GeminiLiveLLMSettings,
    GeminiMediaResolution,
    GeminiVADParams,
)
from pipecat.transcriptions.language import Language

from core.config import VisionConfig

DEFAULT_MODEL = "models/gemini-3.1-flash-live-preview"
DEFAULT_VOICE = "Charon"

_RESOLUTIONS = {
    "LOW": GeminiMediaResolution.LOW,
    "MEDIUM": GeminiMediaResolution.MEDIUM,
    "HIGH": GeminiMediaResolution.HIGH,
}


def create_llm(config: VisionConfig) -> GeminiLiveLLMService:
    settings_kwargs = {}

    # Left unset, ASR re-detects the language on every utterance and will
    # happily transcribe an English speaker into Korean mid-session. Only pin
    # it when the session really is monolingual — a bilingual site visit mixing
    # English and German technical terms should leave it free (None).
    if config.language is not None:
        settings_kwargs["language"] = (
            config.language if isinstance(config.language, Language) else Language(config.language)
        )

    if config.patient_turn_detection:
        # Gemini runs its own VAD in addition to the transport's local one.
        # At default sensitivity it calls end-of-turn during ordinary thinking
        # pauses, which the pipeline then sees as the user interrupting
        # themselves. Lower sensitivity + a longer silence window fixes it.
        settings_kwargs["vad"] = GeminiVADParams(
            end_sensitivity=EndSensitivity.END_SENSITIVITY_LOW,
            silence_duration_ms=config.end_of_turn_silence_ms,
        )

    resolution = _RESOLUTIONS.get(
        (config.media_resolution or "HIGH").upper(),
        GeminiMediaResolution.HIGH,
    )

    service_kwargs = {}
    if config.tools is not None:
        service_kwargs["tools"] = config.tools

    llm = GeminiLiveLLMService(
        api_key=config.api_key,
        settings=GeminiLiveLLMSettings(
            model=config.model or DEFAULT_MODEL,
            voice=config.voice or DEFAULT_VOICE,
            system_instruction=config.system_instruction,
            media_resolution=resolution,
            context_window_compression=ContextWindowCompressionParams(enabled=True),
            **settings_kwargs,
        ),
        **service_kwargs,
    )

    for tool_name, handler in (config.tool_handlers or {}).items():
        llm.register_function(tool_name, handler)

    return llm
