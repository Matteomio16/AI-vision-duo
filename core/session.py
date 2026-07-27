from typing import Callable

from loguru import logger

from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.frames.frames import LLMRunFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair
from pipecat.processors.frameworks.rtvi import RTVIObserver, RTVIProcessor
from pipecat.transports.base_transport import TransportParams
from pipecat.transports.smallwebrtc.transport import SmallWebRTCTransport

from core.config import VisionConfig
from core.memory import SessionStore
from core.processors import SessionLogger, VideoGate

DEFAULT_GREETING = "Greet the user in one short sentence."
RECALL_GREETING = (
    "Greet the user in one short sentence and, briefly and naturally, show that you "
    "remember what you did together last time."
)


def get_backend(backend: str | Callable) -> Callable:
    if callable(backend):
        return backend
    if backend == "gemini":
        from core.gemini_backend import create_llm
    elif backend == "openai":
        from core.openai_backend import create_llm
    else:
        raise ValueError(f"unknown backend {backend!r} (expected 'gemini', 'openai', or a callable)")
    return create_llm


async def run_vision_session(
    webrtc_connection,
    config: VisionConfig,
    *,
    backend: str | Callable = "gemini",
    store: SessionStore | None = None,
    memory_scope: str = "default",
    greeting: str | None = None,
):
    """Run one live camera+voice session until the client disconnects.

    `webrtc_connection` is a pipecat SmallWebRTC connection, normally handed to
    you by SmallWebRTCRequestHandler in your web server. See docs/quickstart.md.

    Pass `store=None` for a stateless assistant. With a store, each session is
    summarized on disconnect and the last summary for `memory_scope` is loaded
    as context at the start of the next one.
    """
    create_llm = get_backend(backend)
    session_id = store.start_session(memory_scope) if store else None
    logger.info(f"session {session_id}: starting (backend={backend}, scope={memory_scope})")

    transport = SmallWebRTCTransport(
        webrtc_connection=webrtc_connection,
        params=TransportParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            video_in_enabled=True,
            # Required even though the live model does its own VAD server-side.
            # Without a local analyzer no turn frames are produced at all, so
            # nothing downstream ever learns the user started or stopped talking.
            vad_analyzer=SileroVADAnalyzer(),
        ),
    )

    llm = create_llm(config)

    context = LLMContext()
    last_summary = store.get_last_summary(memory_scope) if store else None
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
    gate = VideoGate(context, config, store=store, session_id=session_id)
    rtvi = RTVIProcessor()

    processors = [transport.input(), rtvi, gate, aggregators.user(), llm]
    if store:
        processors.append(SessionLogger(store, session_id))
    processors += [transport.output(), aggregators.assistant()]

    task = PipelineTask(
        Pipeline(processors),
        params=PipelineParams(enable_metrics=True, enable_usage_metrics=True),
        observers=[RTVIObserver(rtvi)],
    )

    @transport.event_handler("on_client_connected")
    async def on_client_connected(transport, client):
        logger.info(f"session {session_id}: client connected")
        # Without these two calls the browser's video track is negotiated but
        # never subscribed to, so frames never reach the model and it insists
        # it cannot see anything. "screenVideo" covers screen sharing.
        await transport.capture_participant_video("camera")
        await transport.capture_participant_video("screenVideo")
        greet = greeting or DEFAULT_GREETING
        if last_summary and not greeting:
            greet = RECALL_GREETING
        context.add_message({"role": "user", "content": greet})
        await task.queue_frames([LLMRunFrame()])

    @transport.event_handler("on_client_disconnected")
    async def on_client_disconnected(transport, client):
        stats = store.get_session_stats(session_id) if store else {}
        logger.info(
            f"session {session_id}: disconnected. gate seen={gate.seen} passed={gate.passed} "
            f"usage={stats}"
        )
        if store:
            store.end_session(session_id)
        await task.cancel()

    runner = PipelineRunner(handle_sigint=False)
    await runner.run(task)
    logger.info(f"session {session_id}: finished")
