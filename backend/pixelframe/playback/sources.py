"""Frame sources consumed by the render thread.

A source produces ``(frame, hold_seconds)`` pairs. Animated sources stream
from ``frames.rgb`` into one reusable buffer, so memory stays constant no
matter how long the clip is.
"""

from __future__ import annotations

import logging
import math
from abc import ABC, abstractmethod
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from ..media.formats import FRAME_BYTES, Manifest, validate_bundle
from .vinyl import VinylRenderer

log = logging.getLogger(__name__)

STATIC_TICK = 0.5  # how often a static source yields (keeps playlist timing responsive)


class SourceError(RuntimeError):
    pass


class FrameSource(ABC):
    finished: bool = False

    @property
    def cycles(self) -> int:
        """Completed loops (animations); used to end playlist items."""
        return 0

    @property
    def natural_duration(self) -> float | None:
        """Duration of one pass, or None for open-ended sources."""
        return None

    @abstractmethod
    def advance(self, speed: float = 1.0) -> tuple[bytes | bytearray | memoryview, float]: ...

    def close(self) -> None:  # noqa: B027 - optional hook
        pass


class StaticSource(FrameSource):
    def __init__(self, frame: bytes) -> None:
        if len(frame) != FRAME_BYTES:
            raise SourceError("static frame has wrong size")
        self._frame = frame

    def advance(self, speed: float = 1.0):
        return self._frame, STATIC_TICK


class AnimationSource(FrameSource):
    """Streams a processed bundle frame by frame from disk."""

    def __init__(self, bundle_dir: Path, manifest: Manifest | None = None, loop: bool | None = None) -> None:
        try:
            self.manifest = manifest or validate_bundle(bundle_dir)
        except Exception as exc:  # noqa: BLE001
            raise SourceError(f"invalid media bundle: {exc}") from exc
        self._loop = self.manifest.loop if loop is None else loop
        self._path = bundle_dir / self.manifest.frames.file
        try:
            self._fh = open(self._path, "rb", buffering=0)  # noqa: SIM115
        except OSError as exc:
            raise SourceError(f"cannot open frames: {exc}") from exc
        self._buf = bytearray(FRAME_BYTES)
        self._view = memoryview(self._buf)
        self._index = 0
        self._cycles = 0

    @property
    def cycles(self) -> int:
        return self._cycles

    @property
    def natural_duration(self) -> float | None:
        return self.manifest.duration or None

    @property
    def index(self) -> int:
        return self._index

    def advance(self, speed: float = 1.0):
        m = self.manifest
        if self.finished:
            return self._view, STATIC_TICK
        n = self._fh.readinto(self._buf)
        if n != FRAME_BYTES:
            raise SourceError("frame data truncated")
        hold = m.frame_duration(self._index) if m.frame_count > 1 else STATIC_TICK
        self._index += 1
        if self._index >= m.frame_count:
            self._cycles += 1
            if self._loop or m.frame_count == 1:
                self._index = 0
                self._fh.seek(0)
            else:
                self.finished = True
        return self._view, (hold / max(speed, 0.05)) if m.frame_count > 1 else hold

    def close(self) -> None:
        try:
            self._fh.close()
        except OSError:
            pass


class VinylSource(FrameSource):
    FPS = 25.0

    def __init__(self, label: bytes | None, rpm: float, show_progress: bool) -> None:
        self.renderer = VinylRenderer(label=label, rpm=rpm, show_progress=show_progress)
        self._t = 0.0

    def set_label(self, label: bytes | None) -> None:
        self.renderer.set_label(label)

    def advance(self, speed: float = 1.0):
        frame = self.renderer.render(self._t)
        self._t += (1.0 / self.FPS) * speed
        return memoryview(frame).cast("B"), 1.0 / self.FPS


# ---------------------------------------------------------------------------
# Built-in frames
# ---------------------------------------------------------------------------


def idle_frame(label: str = "") -> bytes:
    """Calm placeholder: dark field with a small music note."""
    img = Image.new("RGB", (64, 64), (6, 6, 8))
    d = ImageDraw.Draw(img)
    d.ellipse((22, 36, 31, 44), fill=(70, 70, 76))
    d.ellipse((36, 32, 45, 40), fill=(70, 70, 76))
    d.rectangle((29, 18, 31, 41), fill=(70, 70, 76))
    d.rectangle((43, 14, 45, 37), fill=(70, 70, 76))
    d.polygon([(29, 18), (45, 14), (45, 19), (29, 23)], fill=(70, 70, 76))
    return img.tobytes()


def error_frame() -> bytes:
    img = Image.new("RGB", (64, 64), (8, 0, 0))
    d = ImageDraw.Draw(img)
    d.line((20, 20, 44, 44), fill=(150, 20, 20), width=3)
    d.line((44, 20, 20, 44), fill=(150, 20, 20), width=3)
    return img.tobytes()


def black_frame() -> bytes:
    return bytes(FRAME_BYTES)


def frame_to_array(frame: bytes | bytearray | memoryview) -> np.ndarray:
    return np.frombuffer(frame, dtype=np.uint8).reshape(64, 64, 3)


def loops_needed(item_duration: float | None, natural: float | None) -> int:
    if not natural or not item_duration:
        return 1
    return max(1, math.ceil(item_duration / natural))
