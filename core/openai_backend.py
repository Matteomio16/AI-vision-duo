from pipecat.services.openai.realtime.events import (
    AudioConfiguration,
    AudioInput,
    AudioOutput,
    InputAudioTranscription,
    SemanticTurnDetection,
    SessionProperties,
    TurnDetection,
)
from pipecat.services.openai.realtime.llm import (
    OpenAIRealtimeLLMService,
    OpenAIRealtimeLLMSettings,
)

from core.config import VisionConfig

DEFAULT_MODEL = "gpt-realtime"
DEFAULT_VOICE = "marin"


def create_llm(config: VisionConfig) -> OpenAIRealtimeLLMService:
    """The same VisionConfig, pointed at OpenAI Realtime instead of Gemini Live.

    This exists to keep the abstraction honest: everything above it — frame
    gating, camera-state injection, memory, the pipeline itself — is unchanged.
    Only the knob names differ.

    Cost note: OpenAI bills each forwarded frame as an image input, and does not
    have Gemini's low media-resolution mode. Run this backend at a lower
    `target_fps` than the Gemini one.
    """
    if config.patient_turn_detection:
        # OpenAI's semantic VAD decides end-of-turn from meaning rather than
        # silence alone, so "low" eagerness is the closer analogue to Gemini's
        # low end-sensitivity than tuning a silence timeout would be.
        turn_detection = SemanticTurnDetection(eagerness="low")
    else:
        turn_detection = TurnDetection(silence_duration_ms=config.end_of_turn_silence_ms)

    transcription_kwargs = {}
    language = config.language_code()
    if language is not None:
        transcription_kwargs["language"] = language

    return OpenAIRealtimeLLMService(
        api_key=config.api_key,
        # Frames arrive pre-throttled by VideoGate, so pay for detail on the few
        # that get through rather than sending many cheap ones.
        video_frame_detail="high",
        settings=OpenAIRealtimeLLMSettings(
            model=config.model or DEFAULT_MODEL,
            system_instruction=config.system_instruction,
            session_properties=SessionProperties(
                audio=AudioConfiguration(
                    input=AudioInput(
                        turn_detection=turn_detection,
                        transcription=InputAudioTranscription(**transcription_kwargs),
                    ),
                    output=AudioOutput(voice=config.voice or DEFAULT_VOICE),
                ),
            ),
        ),
    )
