import os
import time
from pathlib import Path

from dotenv import load_dotenv
from loguru import logger

from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair
from pipecat.runner.types import RunnerArguments
from pipecat.runner.utils import create_transport
from pipecat.services.google.gemini_live.llm import GeminiLiveLLMService, GeminiLiveLLMSettings
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.transports.base_transport import BaseTransport, TransportParams

from pipecat.frames.frames import LLMRunFrame

try:
    from pipecat.frames.frames import InputImageRawFrame as ImageFrame
except ImportError:
    from pipecat.frames.frames import UserImageRawFrame as ImageFrame

load_dotenv(Path(__file__).parent / ".env")

SYSTEM_INSTRUCTION = (
    "You are a live visual assistant seeing through the user's camera. Be brief and conversational. "
    "Ground every answer in what you actually see; say so plainly when you are unsure or cannot see something. "
    "You are not a text chatbot: never say you are a language model that cannot help. "
    "If no camera frames are arriving you will be told; in that case say you cannot see right now."
)


class VideoGateProcessor(FrameProcessor):
    """The VisionDuo seam demo: sits in the frame path, sees every camera frame,
    and gates them to a target FPS. In the MVP this same slot hosts motion-burst,
    camera-state injection, and caption memory."""

    def __init__(self, target_fps: float = 0.5):
        super().__init__()
        self._min_interval = 1.0 / target_fps
        self._last_passed = 0.0
        self.seen = 0
        self.passed = 0

    async def process_frame(self, frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, ImageFrame):
            self.seen += 1
            now = time.monotonic()
            if now - self._last_passed < self._min_interval:
                return  # drop: over target FPS
            self._last_passed = now
            self.passed += 1
            if self.passed % 5 == 1:
                logger.info(f"[gate] frames seen={self.seen} passed={self.passed} (target 0.5 FPS)")
        await self.push_frame(frame, direction)


async def run_bot(transport: BaseTransport):
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    llm = GeminiLiveLLMService(
        api_key=api_key,
        settings=GeminiLiveLLMSettings(
            model="models/gemini-3.1-flash-live-preview",
            voice="Charon",
            system_instruction=SYSTEM_INSTRUCTION,
        ),
    )

    context = LLMContext()
    aggregators = LLMContextAggregatorPair(context)
    gate = VideoGateProcessor(target_fps=0.5)

    pipeline = Pipeline(
        [
            transport.input(),
            gate,
            aggregators.user(),
            llm,
            transport.output(),
            aggregators.assistant(),
        ]
    )

    task = PipelineTask(pipeline, params=PipelineParams(enable_metrics=True, enable_usage_metrics=True))

    @transport.event_handler("on_client_connected")
    async def on_client_connected(transport, client):
        logger.info("client connected — capturing video sources + triggering greeting")
        await transport.capture_participant_video("camera")
        await transport.capture_participant_video("screenVideo")
        context.add_message({"role": "user", "content": "Greet the user briefly and tell them you can see through their camera once they enable it."})
        await task.queue_frames([LLMRunFrame()])

    @transport.event_handler("on_client_disconnected")
    async def on_client_disconnected(transport, client):
        logger.info(f"client disconnected. gate stats: seen={gate.seen} passed={gate.passed}")
        await task.cancel()

    runner = PipelineRunner(handle_sigint=False)
    await runner.run(task)


async def bot(runner_args: RunnerArguments):
    transport = await create_transport(
        runner_args,
        {
            "webrtc": lambda: TransportParams(
                audio_in_enabled=True,
                audio_out_enabled=True,
                video_in_enabled=True,
                vad_analyzer=SileroVADAnalyzer(),
            ),
        },
    )
    await run_bot(transport)


if __name__ == "__main__":
    from pipecat.runner.run import main

    main()
