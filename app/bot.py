from loguru import logger

from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.frames.frames import LLMRunFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair
from pipecat.processors.frameworks.rtvi import RTVIObserver, RTVIProcessor
from pipecat.services.google.gemini_live.llm import (
    ContextWindowCompressionParams,
    GeminiLiveLLMService,
    GeminiLiveLLMSettings,
    GeminiMediaResolution,
    GeminiVADParams,
)
from pipecat.transcriptions.language import Language
from pipecat.transports.base_transport import TransportParams
from pipecat.transports.smallwebrtc.transport import SmallWebRTCTransport
from google.genai.types import EndSensitivity

from app import config, memory
from app.processors import SessionLogger, VideoGate


async def run_bot(
    webrtc_connection,
    *,
    system_instruction: str | None = None,
    greeting: str | None = None,
    memory_scope: str = "default",
    language: Language | None = None,
):
    system_instruction = system_instruction or config.SYSTEM_INSTRUCTION
    session_id = memory.start_session(memory_scope)
    logger.info(f"session {session_id}: starting bot (scope={memory_scope})")

    transport = SmallWebRTCTransport(
        webrtc_connection=webrtc_connection,
        params=TransportParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            video_in_enabled=True,
            vad_analyzer=SileroVADAnalyzer(),
        ),
    )

    settings_kwargs = {}
    if language is not None:
        settings_kwargs["language"] = language

    llm = GeminiLiveLLMService(
        api_key=config.GEMINI_API_KEY,
        settings=GeminiLiveLLMSettings(
            model=config.LIVE_MODEL,
            voice=config.VOICE,
            system_instruction=system_instruction,
            media_resolution=GeminiMediaResolution.HIGH,
            context_window_compression=ContextWindowCompressionParams(enabled=True),
            # less eager end-of-turn detection: default sensitivity was cutting users off
            # mid-sentence during pauses, which fragmented turns into spurious "interruptions"
            vad=GeminiVADParams(end_sensitivity=EndSensitivity.END_SENSITIVITY_LOW, silence_duration_ms=800),
            **settings_kwargs,
        ),
    )

    context = LLMContext()
    last_summary = memory.get_last_summary(memory_scope)
    if last_summary:
        context.add_message(
            {
                "role": "user",
                "content": "[system note: context from your previous session with this user: "
                + last_summary
                + "]",
            }
        )

    aggregators = LLMContextAggregatorPair(context)
    gate = VideoGate(context, session_id)
    session_logger = SessionLogger(session_id)
    rtvi = RTVIProcessor()

    pipeline = Pipeline(
        [
            transport.input(),
            rtvi,
            gate,
            aggregators.user(),
            llm,
            session_logger,
            transport.output(),
            aggregators.assistant(),
        ]
    )

    task = PipelineTask(
        pipeline,
        params=PipelineParams(enable_metrics=True, enable_usage_metrics=True),
        observers=[RTVIObserver(rtvi)],
    )

    @transport.event_handler("on_client_connected")
    async def on_client_connected(transport, client):
        logger.info(f"session {session_id}: client connected")
        await transport.capture_participant_video("camera")
        await transport.capture_participant_video("screenVideo")
        greet = greeting or "Greet the user in one short sentence."
        if last_summary and not greeting:
            greet = (
                "Greet the user in one short sentence and, briefly and naturally, show that you "
                "remember what you did together last time."
            )
        context.add_message({"role": "user", "content": greet})
        await task.queue_frames([LLMRunFrame()])

    @transport.event_handler("on_client_disconnected")
    async def on_client_disconnected(transport, client):
        stats = memory.get_session_stats(session_id)
        logger.info(
            f"session {session_id}: disconnected. gate seen={gate.seen} passed={gate.passed} "
            f"usage={stats}"
        )
        memory.end_session(session_id)
        await task.cancel()

    runner = PipelineRunner(handle_sigint=False)
    await runner.run(task)
    logger.info(f"session {session_id}: bot finished")
