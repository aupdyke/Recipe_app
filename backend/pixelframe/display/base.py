"""Hardware-independent display interface.

Only the playback engine's render thread may call these methods; the API
never talks to a display directly (see :mod:`pixelframe.playback.engine`).
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from PIL import Image

from ..config import MATRIX_SIZE


class Display(ABC):
    width: int = MATRIX_SIZE
    height: int = MATRIX_SIZE
    name: str = "display"

    def __init__(self) -> None:
        self._brightness = 100
        self._rotation = 0

    @property
    def brightness(self) -> int:
        return self._brightness

    @property
    def rotation(self) -> int:
        return self._rotation

    def set_rotation(self, degrees: int) -> None:
        if degrees not in (0, 90, 180, 270):
            raise ValueError("rotation must be 0, 90, 180 or 270")
        self._rotation = degrees

    @property
    @abstractmethod
    def connected(self) -> bool:
        """True when the output device is present and initialised."""

    @abstractmethod
    def initialize(self) -> None: ...

    @abstractmethod
    def display_frame(self, frame: bytes | bytearray | memoryview) -> None:
        """Show one raw RGB24 64×64 frame (12 288 bytes)."""

    def display_image(self, image: Image.Image) -> None:
        if image.size != (self.width, self.height):
            image = image.resize((self.width, self.height), Image.Resampling.LANCZOS)
        self.display_frame(image.convert("RGB").tobytes())

    @abstractmethod
    def set_brightness(self, percent: int) -> None: ...

    @abstractmethod
    def clear(self) -> None: ...

    @abstractmethod
    def shutdown(self) -> None: ...

    def info(self) -> dict[str, object]:
        return {
            "driver": self.name,
            "connected": self.connected,
            "width": self.width,
            "height": self.height,
            "brightness": self._brightness,
            "rotation": self._rotation,
        }
