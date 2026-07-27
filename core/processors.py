import time

import numpy as np
from loguru import logger

from pipecat.frames.frames import (
    Frame,
    InputAudioRawFrame,
    LLMRunFrame,
    UserStartedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from core.config import VisionConfig

try:
    from pipecat.frames.frames import InputImageRawFrame as ImageFrame
except ImportError:
    from pipecat.frames.frames import UserImageRawFrame as ImageFrame

CAMERA_ON_NOTE = "[system note: camera feed is now ON — you can see again]"
CAMERA_OFF_NOTE = (
    "[system note: camera feed stopped — you can NOT see anything now. "
    "Briefly tell the user you lost the video.]"
)


class VideoGate(FrameProcessor):
    """Throttles camera frames to a target FPS and keeps the model honest about
    whether it can currently see.

    Two jobs, both load-bearing:

    1. Rate limiting. A webcam pushes ~30 fps. Forwarding that to a live model
       is enormously expensive and buys nothing, because the scene rarely
       changes 30 times a second. This passes `target_fps` normally and
       escalates to `burst_fps` for `burst_duration_s` whenever something
       happens that means the next frame actually matters: pixels changed, or
       the user just started talking (they are probably about to ask about
       whatever they are holding up right now).

    2. Camera-state injection. When frames stop arriving, the model does not
       notice — it keeps answering visual questions confidently from whatever
       it last saw. The fix that actually works is telling it in-context that
       it has gone blind and prompting it to say so out loud.
    """

    def __init__(self, context, config: VisionConfig, store=None, session_id: int | None = None):
        super().__init__()
        self._context = context
        self._config = config
        self._store = store
        self._session_id = session_id
        self._base_interval = 1.0 / config.target_fps
        self._burst_interval = 1.0 / config.burst_fps
        self._burst_until = 0.0
        self._prev_sample: np.ndarray | None = None
        self._last_passed = 0.0
        self._last_frame_at = 0.0
        self._camera_on = False
        self.seen = 0
        self.passed = 0
        self.bursts = 0

    @staticmethod
    def _sample(frame) -> np.ndarray | None:
        # Every 173rd byte: a prime stride, so the sample does not land on the
        # same colour channel or pixel column every time and alias the image.
        image = getattr(frame, "image", None)
        if image is None:
            return None
        return np.frombuffer(image, dtype=np.uint8)[::173].astype(np.int16)

    def _start_burst(self, now: float, reason: str) -> bool:
        if now < self._burst_until:
            return False
        self._burst_until = now + self._config.burst_duration_s
        self.bursts += 1
        logger.info(f"[gate] {reason} burst #{self.bursts}")
        return True

    def _detect_motion(self, frame, now: float):
        # Diff against the last frame the *model* saw, not the last frame that
        # arrived: the question is "has the scene changed since the AI looked?"
        sample = self._sample(frame)
        if sample is None or self._prev_sample is None or self._prev_sample.shape != sample.shape:
            return
        diff = float(np.abs(sample - self._prev_sample).mean())
        if diff > self._config.motion_threshold:
            self._start_burst(now, f"motion (diff={diff:.1f})")

    @property
    def camera_on(self) -> bool:
        return self._camera_on

    async def _set_camera_state(self, on: bool):
        self._camera_on = on
        if self._store and self._session_id is not None:
            self._store.log_event(self._session_id, "camera", "system", "on" if on else "off")
        if on:
            self._context.add_message({"role": "user", "content": CAMERA_ON_NOTE})
            logger.info("[gate] camera ON")
        else:
            self._context.add_message({"role": "user", "content": CAMERA_OFF_NOTE})
            # The note alone is not enough — without a run frame the model sits
            # silent until the user next speaks, still believing it can see.
            await self.push_frame(LLMRunFrame())
            logger.info("[gate] camera OFF — notified model")

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if isinstance(frame, ImageFrame):
            now = time.monotonic()
            self.seen += 1
            self._last_frame_at = now
            if not self._camera_on:
                await self._set_camera_state(True)
            self._detect_motion(frame, now)
            interval = self._burst_interval if now < self._burst_until else self._base_interval
            if now - self._last_passed < interval:
                return
            self._last_passed = now
            self._prev_sample = self._sample(frame)
            self.passed += 1
            if self.passed % 10 == 1:
                logger.info(
                    f"[gate] frames seen={self.seen} passed={self.passed} bursts={self.bursts}"
                )
        elif isinstance(frame, InputAudioRawFrame):
            # Audio keeps flowing when video stops, so it doubles as the clock
            # for noticing that video stopped.
            if (
                self._camera_on
                and time.monotonic() - self._last_frame_at > self._config.camera_off_after_s
            ):
                await self._set_camera_state(False)
        elif isinstance(frame, UserStartedSpeakingFrame):
            self._start_burst(time.monotonic(), "speech-triggered")

        await self.push_frame(frame, direction)


class SessionLogger(FrameProcessor):
    """Persists transcripts and token usage flowing through the pipeline."""

    def __init__(self, store, session_id: int):
        super().__init__()
        self._store = store
        self._session_id = session_id

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        # Matched by class name rather than isinstance: the concrete frame
        # classes differ between backends, but these names are stable.
        name = frame.__class__.__name__
        if name == "TranscriptionFrame":
            text = getattr(frame, "text", "")
            if text:
                self._store.log_event(self._session_id, "transcript", "user", text)
        elif name == "TTSTextFrame":
            text = getattr(frame, "text", "")
            if text:
                self._store.log_event(self._session_id, "transcript", "assistant", text)
        elif name == "MetricsFrame":
            for item in getattr(frame, "data", []) or []:
                value = getattr(item, "value", None)
                prompt = getattr(value, "prompt_tokens", None)
                if prompt is not None:
                    self._store.log_usage(
                        self._session_id, prompt, getattr(value, "completion_tokens", 0) or 0
                    )

        await self.push_frame(frame, direction)
