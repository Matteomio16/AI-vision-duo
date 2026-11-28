import asyncio

import numpy as np
import pytest

from pipecat.frames.frames import (
    InputAudioRawFrame,
    InputImageRawFrame,
    LLMRunFrame,
    UserStartedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection

from core import VisionConfig, VideoGate, compute_sharpness
from core.memory import SessionStore
from core.processors import CAMERA_OFF_NOTE, CAMERA_ON_NOTE

WIDTH, HEIGHT = 64, 64
PIXELS = WIDTH * HEIGHT * 3
CONFIG = VisionConfig(api_key="test")
BASE_INTERVAL = 1 / CONFIG.target_fps
BURST_INTERVAL = 1 / CONFIG.burst_fps


def image(fill: int = 128) -> InputImageRawFrame:
    return InputImageRawFrame(image=bytes([fill]) * PIXELS, size=(WIDTH, HEIGHT), format="RGB")


def checkerboard_image() -> InputImageRawFrame:
    """High-contrast sharp checkerboard pattern."""
    grid = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)
    for y in range(HEIGHT):
        for x in range(WIDTH):
            if (x // 4 + y // 4) % 2 == 0:
                grid[y, x] = 240
            else:
                grid[y, x] = 15
    return InputImageRawFrame(image=grid.tobytes(), size=(WIDTH, HEIGHT), format="RGB")


def audio() -> InputAudioRawFrame:
    return InputAudioRawFrame(audio=b"\x00" * 320, sample_rate=16000, num_channels=1)


class FakeContext:
    def __init__(self):
        self.messages = []

    def add_message(self, message):
        self.messages.append(message)

    def texts(self):
        return [m["content"] for m in self.messages]


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class Harness:
    def __init__(self, loop, store=None, session_id=None, capture_dir=None):
        self.loop = loop
        self.context = FakeContext()
        self.pushed = []
        self.gate = VideoGate(
            self.context,
            CONFIG,
            store=store,
            session_id=session_id,
            capture_dir=capture_dir,
        )
        self.gate.push_frame = self._capture

    async def _capture(self, frame, direction=FrameDirection.DOWNSTREAM):
        self.pushed.append(frame)

    def send(self, frame):
        self.loop.run_until_complete(self.gate.process_frame(frame, FrameDirection.DOWNSTREAM))

    def __getattr__(self, name):
        return getattr(self.gate, name)


@pytest.fixture
def loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr("core.processors.time.monotonic", c)
    return c


@pytest.fixture
def gate(loop, clock):
    return Harness(loop)


def test_first_image_turns_the_camera_on(gate):
    assert not gate.camera_on
    gate.send(image())
    assert gate.camera_on
    assert CAMERA_ON_NOTE in gate.context.texts()


def test_frames_are_throttled_to_target_fps(gate, clock):
    for _ in range(30):
        gate.send(image())
        clock.advance(1 / 30)
    assert gate.seen == 30
    assert gate.passed == 1
    assert sum(isinstance(f, InputImageRawFrame) for f in gate.pushed) == 1


def test_speech_and_motion_bursting(gate, clock):
    gate.send(image(fill=10))
    gate.send(UserStartedSpeakingFrame())
    assert gate.bursts == 1
    clock.advance(BURST_INTERVAL + 0.01)
    gate.send(image(fill=10))
    assert gate.passed == 2


def test_losing_camera_tells_model_it_is_blind(gate, clock):
    gate.send(image())
    clock.advance(CONFIG.camera_off_after_s + 1)
    gate.send(audio())
    assert not gate.camera_on
    assert CAMERA_OFF_NOTE in gate.context.texts()
    assert any(isinstance(f, LLMRunFrame) for f in gate.pushed)


def test_sharpness_distinguishes_blurry_from_sharp():
    flat = image(fill=128)
    crisp = checkerboard_image()
    assert compute_sharpness(flat) == 0.0
    assert compute_sharpness(crisp) > CONFIG.blur_threshold


def test_best_sharp_frame_is_captured_as_jpeg_and_logged(loop, clock, tmp_path):
    store = SessionStore(tmp_path / "gate.db")
    session_id = store.start_session("reonic:house-1")
    harness = Harness(loop, store=store, session_id=session_id, capture_dir=tmp_path / "captures")

    # First a crisp frame, then a blurry frame 1.5s later (still inside 3s sharp window).
    harness.send(checkerboard_image())
    clock.advance(BASE_INTERVAL + 0.2)
    harness.send(image(fill=120))

    photo = harness.gate.capture_evidence_photo(
        slot_id="photo_meter_cabinet_open",
        label="Open meter cabinet",
        trigger="gemini_live_tool",
    )
    assert photo is not None
    assert photo.path.exists()
    assert not photo.is_blurry
    assert photo.sharpness > CONFIG.blur_threshold

    artifacts = store.get_artifacts(session_id)
    assert len(artifacts) == 1
    assert artifacts[0]["slot_id"] == "photo_meter_cabinet_open"
    assert artifacts[0]["is_blurry"] is False


def test_blurry_only_capture_is_flagged_blurry(loop, clock, tmp_path):
    harness = Harness(loop, capture_dir=tmp_path / "captures")
    harness.send(image(fill=100))

    photo = harness.gate.capture_evidence_photo(slot_id="photo_roof_overview", label="Roof")
    assert photo is not None
    assert photo.is_blurry is True
