from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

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


@dataclass
class LiveSessionHandle:
    """Live control handle exposed to the server and Gemini Live tools."""

    session_id: int | None
    gate: VideoGate
    context: LLMContext
    task: PipelineTask
    store: SessionStore | None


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
    capture_dir: str | Path | None = None,
    session_id: int | None = None,
    bind_tools: Callable[[LiveSessionHandle], tuple[Any, dict[str, Callable]]] | None = None,
    on_session_ready: Callable[[LiveSessionHandle], Any] | None = None,
    on_session_end: Callable[[int | None, SessionStore | None], Any] | None = None,
):
    """Run one live camera+voice session until the client disconnects.

    `bind_tools`, if provided, receives the `LiveSessionHandle` (with live
    `VideoGate` and `SessionStore`) before the LLM is created and returns
    `(tools_schema, tool_handlers)` so Gemini Live tools can capture frames and
    log checklist observations/hazards in real time.
    """
    create_llm = get_backend(backend)
    if session_id is None and store is not None:
        session_id = store.start_session(memory_scope)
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

    context = LLMContext()
    last_summary = store.get_last_summary(memory_scope) if store else None
    if last_summary:
        context.add_message(
            {
                "role": "user",
                "content": "[system note: context from your previous visit at this property: "
                + last_summary
                + "]",
            }
        )

    gate = VideoGate(
        context,
        config,
        store=store,
        session_id=session_id,
        capture_dir=capture_dir,
    )
    rtvi = RTVIProcessor()

    # Create a temporary handle so bind_tools can capture live frames via `gate`.
    handle = LiveSessionHandle(
        session_id=session_id,
        gate=gate,
        context=context,
        task=None,  # type: ignore[arg-type]
        store=store,
    )
    if bind_tools is not None:
        tools_schema, tool_handlers = bind_tools(handle)
        config.tools = tools_schema
        config.tool_handlers = tool_handlers

    llm = create_llm(config)
    aggregators = LLMContextAggregatorPair(context)

    processors = [transport.input(), rtvi, gate, aggregators.user(), llm]
    if store and session_id is not None:
        processors.append(SessionLogger(store, session_id))
    processors += [transport.output(), aggregators.assistant()]

    task = PipelineTask(
        Pipeline(processors),
        params=PipelineParams(enable_metrics=True, enable_usage_metrics=True),
        observers=[RTVIObserver(rtvi)],
    )
    handle.task = task

    if on_session_ready is not None:
        on_session_ready(handle)

    @transport.event_handler("on_client_connected")
    async def on_client_connected(transport, client):
        logger.info(f"session {session_id}: client connected")
        await transport.capture_participant_video("camera")
        await transport.capture_participant_video("screenVideo")
        greet = greeting or DEFAULT_GREETING
        if last_summary and not greeting:
            greet = RECALL_GREETING
        context.add_message({"role": "user", "content": greet})
        await task.queue_frames([LLMRunFrame()])

    @transport.event_handler("on_client_disconnected")
    async def on_client_disconnected(transport, client):
        stats = store.get_session_stats(session_id) if (store and session_id is not None) else {}
        logger.info(
            f"session {session_id}: disconnected. gate seen={gate.seen} passed={gate.passed} "
            f"captures={gate.captures} usage={stats}"
        )
        if store and session_id is not None:
            store.end_session(session_id)
        if on_session_end is not None:
            try:
                res = on_session_end(session_id, store)
                if hasattr(res, "__await__"):
                    await res
            except Exception as e:
                logger.warning(f"session {session_id}: on_session_end failed: {e}")
        await task.cancel()

    runner = PipelineRunner(handle_sigint=False)
    await runner.run(task)
    logger.info(f"session {session_id}: finished")
