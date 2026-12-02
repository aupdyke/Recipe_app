"""The PIXELFRAME processed-media format.

A processed media item is a directory containing::

    manifest.json     – metadata (this module)
    frames.rgb        – raw RGB24 frames, 64*64*3 = 12 288 bytes each, back to back
    thumb.png         – representative 64×64 frame (exactly what the LED shows)
    preview.png       – animated PNG of every frame at 64×64 (web previews)
    source_thumb.jpg  – up to 256px thumbnail of the original upload (optional)

Raw frames were chosen over per-frame image files because the Raspberry Pi
can stream them with ``readinto`` into a pre-allocated buffer: no decoding,
no per-frame allocation and never more than one frame in memory.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from ..config import MATRIX_SIZE

MANIFEST_NAME = "manifest.json"
FRAMES_NAME = "frames.rgb"
THUMB_NAME = "thumb.png"
PREVIEW_NAME = "preview.png"
SOURCE_THUMB_NAME = "source_thumb.jpg"
FORMAT_VERSION = 1

FRAME_BYTES = MATRIX_SIZE * MATRIX_SIZE * 3


class ProcessingSettings(BaseModel):
    """User-adjustable conversion settings (also used by the editor preview)."""

    fit: Literal["fill", "fit"] = "fill"
    crop_x: float = Field(0.5, ge=0.0, le=1.0, description="Horizontal focal point for fill mode")
    crop_y: float = Field(0.5, ge=0.0, le=1.0, description="Vertical focal point for fill mode")
    zoom: float = Field(1.0, ge=1.0, le=8.0)
    background: str = Field("#000000", pattern=r"^#[0-9a-fA-F]{6}$")
    resample: Literal["lanczos", "box", "nearest"] = "lanczos"
    brightness: float = Field(1.0, ge=0.0, le=3.0)
    contrast: float = Field(1.0, ge=0.0, le=3.0)
    saturation: float = Field(1.0, ge=0.0, le=3.0)
    gamma: float = Field(1.0, ge=0.2, le=3.0)
    dither: Literal["none", "floyd_steinberg", "ordered"] = "none"
    color_depth: int = Field(8, ge=2, le=8, description="Bits per channel after dithering")
    fps: float | None = Field(None, gt=0, le=60, description="Target frame rate (None keeps GIF timing)")
    start_time: float = Field(0.0, ge=0.0)
    end_time: float | None = Field(None, gt=0)
    loop: bool = True

    @field_validator("end_time")
    @classmethod
    def _end_after_start(cls, v: float | None, info) -> float | None:
        start = info.data.get("start_time", 0.0) or 0.0
        if v is not None and v <= start:
            raise ValueError("end_time must be greater than start_time")
        return v


class FrameStore(BaseModel):
    file: str = FRAMES_NAME
    format: Literal["rgb24"] = "rgb24"
    frame_bytes: int = FRAME_BYTES


class Manifest(BaseModel):
    version: int = FORMAT_VERSION
    id: str
    type: Literal["image", "animation", "video", "album_art"]
    width: int = MATRIX_SIZE
    height: int = MATRIX_SIZE
    fps: float
    frame_count: int
    loop: bool = True
    duration: float
    frames: FrameStore = Field(default_factory=FrameStore)
    # Per-frame display time in milliseconds when timing is variable (GIFs).
    frame_durations_ms: list[int] | None = None
    original_filename: str
    processing: ProcessingSettings = Field(default_factory=ProcessingSettings)

    def frame_duration(self, index: int) -> float:
        if self.frame_durations_ms:
            return self.frame_durations_ms[index % len(self.frame_durations_ms)] / 1000.0
        return 1.0 / self.fps if self.fps > 0 else 1.0

    def save(self, directory: Path) -> None:
        tmp = directory / (MANIFEST_NAME + ".tmp")
        tmp.write_text(self.model_dump_json(indent=2))
        tmp.replace(directory / MANIFEST_NAME)

    @classmethod
    def load(cls, directory: Path) -> Manifest:
        return cls.model_validate(json.loads((directory / MANIFEST_NAME).read_text()))


class InvalidBundleError(ValueError):
    pass


def validate_bundle(directory: Path) -> Manifest:
    """Check a processed media directory is complete and self-consistent."""
    if not (directory / MANIFEST_NAME).is_file():
        raise InvalidBundleError("manifest.json is missing")
    try:
        manifest = Manifest.load(directory)
    except Exception as exc:  # noqa: BLE001
        raise InvalidBundleError(f"manifest.json is invalid: {exc}") from exc
    if manifest.width != MATRIX_SIZE or manifest.height != MATRIX_SIZE:
        raise InvalidBundleError("only 64×64 media is supported")
    if manifest.frame_count < 1:
        raise InvalidBundleError("media has no frames")
    frames = directory / manifest.frames.file
    if not frames.is_file():
        raise InvalidBundleError("frame data is missing")
    expected = manifest.frame_count * manifest.frames.frame_bytes
    actual = frames.stat().st_size
    if actual != expected:
        raise InvalidBundleError(f"frame data is corrupt (expected {expected} bytes, found {actual})")
    if manifest.frame_durations_ms is not None and len(manifest.frame_durations_ms) != manifest.frame_count:
        raise InvalidBundleError("frame timing table does not match frame count")
    return manifest
