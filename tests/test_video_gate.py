import asyncio

import pytest

from pipecat.frames.frames import (
    InputAudioRawFrame,
    InputImageRawFrame,
    LLMRunFrame,
    UserStartedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection

from core import VisionConfig, VideoGate
from core.memory import SessionStore
from core.processors import CAMERA_OFF_NOTE, CAMERA_ON_NOTE

WIDTH, HEIGHT = 64, 64
PIXELS = WIDTH * HEIGHT * 3
CONFIG = VisionConfig(api_key="test")
BASE_INTERVAL = 1 / CONFIG.target_fps
BURST_INTERVAL = 1 / CONFIG.burst_fps


def image(fill: int = 128) -> InputImageRawFrame:
    return InputImageRawFrame(image=bytes([fill]) * PIXELS, size=(WIDTH, HEIGHT), format="RGB")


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
    """Drives a VideoGate synchronously so the tests read as a timeline.

    Frames are pushed into a list instead of downstream, and the clock is fake,
    so a test can say "0.7 seconds later" without sleeping.
    """

    def __init__(self, loop, store=None, session_id=None):
        self.loop = loop
        self.context = FakeContext()
        self.pushed = []
        self.gate = VideoGate(self.context, CONFIG, store=store, session_id=session_id)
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
    # A webcam pushes ~30fps. At the default target only the first frame should
    # reach the model; the rest are dropped, not merely counted.
    for _ in range(30):
        gate.send(image())
        clock.advance(1 / 30)

    assert gate.seen == 30
    assert gate.passed == 1
    assert sum(isinstance(f, InputImageRawFrame) for f in gate.pushed) == 1


def test_a_frame_passes_once_the_interval_elapses(gate, clock):
    gate.send(image())
    clock.advance(BASE_INTERVAL + 0.01)
    gate.send(image())

    assert gate.passed == 2


def test_speech_starts_a_burst(gate):
    gate.send(UserStartedSpeakingFrame())

    assert gate.bursts == 1


def test_bursting_raises_the_frame_rate(gate, clock):
    gate.send(image())
    gate.send(UserStartedSpeakingFrame())

    # Past the burst interval but short of the base one: passes only if bursting.
    clock.advance(BURST_INTERVAL + 0.01)
    gate.send(image())

    assert gate.passed == 2


def test_rate_returns_to_baseline_after_the_burst_expires(gate, clock):
    gate.send(image())
    gate.send(UserStartedSpeakingFrame())
    clock.advance(CONFIG.burst_duration_s + 1)

    gate.send(image())
    clock.advance(BURST_INTERVAL + 0.01)
    gate.send(image())

    assert gate.passed == 2


def test_speech_during_a_burst_does_not_stack_bursts(gate, clock):
    gate.send(UserStartedSpeakingFrame())
    clock.advance(1.0)
    gate.send(UserStartedSpeakingFrame())

    assert gate.bursts == 1


def test_a_changing_scene_starts_a_burst(gate, clock):
    gate.send(image(fill=10))
    clock.advance(BASE_INTERVAL + 0.01)
    gate.send(image(fill=200))

    assert gate.bursts == 1


def test_a_static_scene_does_not_burst(gate, clock):
    for _ in range(10):
        gate.send(image(fill=128))
        clock.advance(BASE_INTERVAL + 0.01)

    assert gate.bursts == 0


def test_small_changes_stay_under_the_motion_threshold(gate, clock):
    gate.send(image(fill=128))
    clock.advance(BASE_INTERVAL + 0.01)
    gate.send(image(fill=133))

    assert gate.bursts == 0


def test_losing_the_camera_tells_the_model_it_is_blind(gate, clock):
    gate.send(image())
    clock.advance(CONFIG.camera_off_after_s + 1)
    gate.send(audio())

    assert not gate.camera_on
    assert CAMERA_OFF_NOTE in gate.context.texts()
    # Without a run frame the model stays silent and keeps believing it can see.
    assert any(isinstance(f, LLMRunFrame) for f in gate.pushed)


def test_camera_stays_on_while_frames_keep_arriving(gate, clock):
    gate.send(image())
    for _ in range(10):
        clock.advance(1.0)
        gate.send(image())
        gate.send(audio())

    assert gate.camera_on
    assert CAMERA_OFF_NOTE not in gate.context.texts()


def test_camera_coming_back_is_announced(gate, clock):
    gate.send(image())
    clock.advance(CONFIG.camera_off_after_s + 1)
    gate.send(audio())
    gate.send(image())

    assert gate.camera_on
    assert gate.context.texts().count(CAMERA_ON_NOTE) == 2


def test_audio_is_always_forwarded(gate):
    frame = audio()
    gate.send(frame)

    assert frame in gate.pushed


def test_camera_state_is_recorded_when_a_store_is_given(loop, clock, tmp_path):
    store = SessionStore(tmp_path / "gate.db")
    session_id = store.start_session()
    harness = Harness(loop, store=store, session_id=session_id)

    harness.send(image())

    assert store.get_events(session_id)[0]["kind"] == "camera"


def test_gate_works_without_a_store(gate):
    gate.send(image())

    assert gate.camera_on
