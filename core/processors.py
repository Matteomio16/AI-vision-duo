from dataclasses import dataclass
from pathlib import Path
import time
import uuid

import numpy as np
from loguru import logger
from PIL import Image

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


@dataclass
class CapturedPhoto:
    """A saved JPEG evidence frame captured from the live camera stream."""

    photo_id: str
    path: Path
    filename: str
    slot_id: str
    label: str
    notes: str
    sharpness: float
    is_blurry: bool
    trigger: str
    captured_at: float

    def to_dict(self) -> dict:
        return {
            "photo_id": self.photo_id,
            "filename": self.filename,
            "path": str(self.path),
            "slot_id": self.slot_id,
            "label": self.label,
            "notes": self.notes,
            "sharpness": round(self.sharpness, 2),
            "is_blurry": self.is_blurry,
            "trigger": self.trigger,
            "captured_at": self.captured_at,
        }


def _frame_to_pil(frame) -> Image.Image | None:
    """Convert a Pipecat raw image frame to a PIL RGB Image."""
    raw = getattr(frame, "image", None)
    size = getattr(frame, "size", None)
    fmt = (getattr(frame, "format", None) or "RGB").upper()
    if not raw or not size:
        return None
    w, h = int(size[0]), int(size[1])
    if w <= 0 or h <= 0:
        return None
    mode = fmt if fmt in ("RGB", "RGBA", "L") else "RGB"
    expected = w * h * (4 if mode == "RGBA" else 1 if mode == "L" else 3)
    if len(raw) < expected:
        return None
    img = Image.frombytes(mode, (w, h), raw[:expected])
    if img.mode != "RGB":
        img = img.convert("RGB")
    return img


def compute_sharpness(frame) -> float:
    """Estimate frame sharpness via 2D discrete Laplacian variance (pure NumPy).

    Higher values indicate crisper edges; blurry or featureless frames score low.
    Downsamples large frames so it runs in <1ms per frame on CPU.
    """
    raw = getattr(frame, "image", None)
    size = getattr(frame, "size", None)
    if not raw or not size:
        return 0.0
    w, h = int(size[0]), int(size[1])
    if w < 3 or h < 3:
        return 0.0
    fmt = (getattr(frame, "format", None) or "RGB").upper()
    channels = 4 if fmt == "RGBA" else 1 if fmt == "L" else 3
    needed = w * h * channels
    if len(raw) < needed:
        return 0.0

    arr = np.frombuffer(raw[:needed], dtype=np.uint8).reshape((h, w, channels))
    # Stride down large frames (e.g. 1280x720 -> ~320x180) for sub-ms compute.
    step = max(1, min(w, h) // 160)
    sub = arr[::step, ::step]
    if channels >= 3:
        gray = (
            0.299 * sub[:, :, 0].astype(np.float32)
            + 0.587 * sub[:, :, 1].astype(np.float32)
            + 0.114 * sub[:, :, 2].astype(np.float32)
        )
    else:
        gray = sub[:, :, 0].astype(np.float32)

    if gray.shape[0] < 3 or gray.shape[1] < 3:
        return 0.0

    lap = (
        -4.0 * gray[1:-1, 1:-1]
        + gray[:-2, 1:-1]
        + gray[2:, 1:-1]
        + gray[1:-1, :-2]
        + gray[1:-1, 2:]
    )
    return float(lap.var())


class VideoGate(FrameProcessor):
    """Throttles camera frames, keeps the model honest about camera state, and
    buffers the sharpest recent frame for instant evidence photo capture.

    Three jobs, all load-bearing for live site inspections:

    1. Rate limiting. Passes `target_fps` normally and escalates to `burst_fps`
       for `burst_duration_s` whenever pixels change or the user starts talking.
    2. Camera-state injection. Tells the model in-context when frames stop
       arriving so it never hallucinates about a stale scene in a basement.
    3. Sharp-frame buffering & evidence capture. Scores passed frames for
       sharpness and keeps the crispest frame within `sharp_window_s` so
       Gemini Live tool calls or a manual mobile tap save a sharp JPEG.
    """

    def __init__(
        self,
        context,
        config: VisionConfig,
        store=None,
        session_id: int | None = None,
        capture_dir: str | Path | None = None,
    ):
        super().__init__()
        self._context = context
        self._config = config
        self._store = store
        self._session_id = session_id
        self._capture_dir = Path(capture_dir) if capture_dir else None
        self._base_interval = 1.0 / config.target_fps
        self._burst_interval = 1.0 / config.burst_fps
        self._burst_until = 0.0
        self._prev_sample: np.ndarray | None = None
        self._last_passed = 0.0
        self._last_frame_at = 0.0
        self._camera_on = False

        # Latest passed frame + sharpest frame within `sharp_window_s`.
        self._latest_frame = None
        self._latest_sharpness: float = 0.0
        self._best_frame = None
        self._best_sharpness: float = 0.0
        self._best_frame_at: float = 0.0

        self.seen = 0
        self.passed = 0
        self.bursts = 0
        self.captures = 0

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

    def _update_frame_buffer(self, frame, now: float):
        sharpness = compute_sharpness(frame)
        self._latest_frame = frame
        self._latest_sharpness = sharpness
        window_expired = (now - self._best_frame_at) > self._config.sharp_window_s
        if self._best_frame is None or window_expired or sharpness >= self._best_sharpness:
            self._best_frame = frame
            self._best_sharpness = sharpness
            self._best_frame_at = now

    @property
    def camera_on(self) -> bool:
        return self._camera_on

    @property
    def latest_sharpness(self) -> float:
        return self._latest_sharpness

    def capture_evidence_photo(
        self,
        *,
        slot_id: str = "unassigned",
        label: str = "Site photo",
        notes: str = "",
        trigger: str = "manual",
        prefer_sharpest: bool = True,
        output_dir: str | Path | None = None,
    ) -> CapturedPhoto | None:
        """Save the sharpest recent (or latest) camera frame as a JPEG artifact."""
        now = time.monotonic()
        use_best = (
            prefer_sharpest
            and self._best_frame is not None
            and (now - self._best_frame_at) <= self._config.sharp_window_s
        )
        frame = self._best_frame if use_best else self._latest_frame
        sharpness = self._best_sharpness if use_best else self._latest_sharpness
        if frame is None:
            return None

        img = _frame_to_pil(frame)
        if img is None:
            return None

        target_dir = Path(output_dir) if output_dir else self._capture_dir
        if target_dir is None:
            return None
        session_folder = (
            target_dir / f"session_{self._session_id}"
            if self._session_id is not None
            else target_dir / "session_untracked"
        )
        session_folder.mkdir(parents=True, exist_ok=True)

        photo_id = uuid.uuid4().hex[:10]
        safe_slot = "".join(c if c.isalnum() or c in "-_" else "_" for c in slot_id)[:40] or "photo"
        filename = f"{safe_slot}_{photo_id}.jpg"
        path = session_folder / filename
        img.save(path, format="JPEG", quality=self._config.jpeg_quality)

        is_blurry = sharpness < self._config.blur_threshold
        photo = CapturedPhoto(
            photo_id=photo_id,
            path=path,
            filename=filename,
            slot_id=slot_id,
            label=label,
            notes=notes,
            sharpness=sharpness,
            is_blurry=is_blurry,
            trigger=trigger,
            captured_at=time.time(),
        )
        self.captures += 1

        if self._store and self._session_id is not None:
            self._store.log_artifact(
                self._session_id,
                photo_id=photo.photo_id,
                slot_id=photo.slot_id,
                label=photo.label,
                filename=photo.filename,
                path=str(photo.path),
                sharpness=photo.sharpness,
                is_blurry=photo.is_blurry,
                trigger=photo.trigger,
                notes=photo.notes,
            )

        logger.info(
            f"[gate] captured {filename} (slot={slot_id}, sharpness={sharpness:.1f}, blurry={is_blurry})"
        )
        return photo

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
            self._update_frame_buffer(frame, now)
            self.passed += 1
            if self.passed % 10 == 1:
                logger.info(
                    f"[gate] frames seen={self.seen} passed={self.passed} bursts={self.bursts} "
                    f"sharpness={self._latest_sharpness:.1f}"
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
