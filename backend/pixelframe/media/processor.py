"""Media processing orchestration: originals -> processed 64×64 bundles."""

from __future__ import annotations

import io
import logging
import math
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageSequence

from ..config import ProcessingRole, Settings
from . import video as videomod
from .formats import (
    FRAME_BYTES,
    FRAMES_NAME,
    PREVIEW_NAME,
    SOURCE_THUMB_NAME,
    THUMB_NAME,
    Manifest,
    ProcessingSettings,
)
from .image import render_frame, source_thumbnail
from .storage import ANIMATION_FORMATS, IMAGE_FORMATS, VIDEO_FORMATS

log = logging.getLogger(__name__)

ProgressCallback = Callable[[float], None]
PREVIEW_MAX_FRAMES = 240
MIN_GIF_FRAME_MS = 20
Image.MAX_IMAGE_PIXELS = 80_000_000  # refuse decompression bombs (> ~80 MP)


class ProcessingError(RuntimeError):
    pass


@dataclass
class RenderedFrames:
    """In-memory result used by the editor preview (bounded frame count)."""

    frames: list[bytes] = field(default_factory=list)
    durations_ms: list[int] = field(default_factory=list)

    @property
    def fps(self) -> float:
        total = sum(self.durations_ms)
        return round(len(self.frames) * 1000.0 / total, 3) if total else 0.0


def classify(source_format: str) -> str:
    if source_format in IMAGE_FORMATS:
        return "image"
    if source_format in ANIMATION_FORMATS:
        return "animation"
    if source_format in VIDEO_FORMATS:
        return "video"
    raise ProcessingError(f"Unsupported source format: {source_format}")


def video_allowed(cfg: Settings) -> bool:
    return cfg.effective_processing_role is ProcessingRole.FULL


# ---------------------------------------------------------------------------
# Source frame iterators -> (PIL image, duration_ms)
# ---------------------------------------------------------------------------


def _gif_frames(path: Path) -> tuple[Iterator[tuple[Image.Image, int]], int]:
    img = Image.open(path)
    n = getattr(img, "n_frames", 1)

    def gen() -> Iterator[tuple[Image.Image, int]]:
        with img:
            for frame in ImageSequence.Iterator(img):
                dur = int(frame.info.get("duration") or img.info.get("duration") or 100)
                if dur < MIN_GIF_FRAME_MS:
                    dur = 100  # matches browser behaviour for 0/10ms delays
                yield frame.convert("RGBA"), dur

    return gen(), n


def _resample_timeline(frames: Iterable[tuple[Image.Image, int]], fps: float) -> Iterator[tuple[Image.Image, int]]:
    """Convert variable-duration frames to a constant frame rate."""
    step = 1000.0 / fps
    out_ms = int(round(step))
    t_next = 0.0
    t = 0.0
    for img, dur in frames:
        end = t + dur
        while t_next < end:
            yield img, out_ms
            t_next += step
        t = end


def _video_frames(path: Path, ps: ProcessingSettings, cfg: Settings, limit_seconds: float | None = None):
    info = videomod.probe(str(path), cfg.ffmpeg_path, cfg.ffprobe_path)
    fps = ps.fps or float(cfg.default_fps)
    start = ps.start_time
    end = ps.end_time if ps.end_time else (info.duration or cfg.max_video_seconds)
    length = max(0.1, min(end - start, cfg.max_video_seconds))
    if limit_seconds is not None:
        length = min(length, limit_seconds)
    expected = max(1, math.ceil(length * fps))
    ms = int(round(1000.0 / fps))
    frames = ((f, ms) for f in videomod.iter_frames(str(path), info, fps, start, length, cfg.ffmpeg_path))
    return frames, expected, info


# ---------------------------------------------------------------------------
# Full processing (writes a bundle)
# ---------------------------------------------------------------------------


def process_original(
    *,
    media_id: str,
    original: Path,
    original_filename: str,
    source_format: str,
    media_type: str,
    ps: ProcessingSettings,
    out_dir: Path,
    cfg: Settings,
    progress: ProgressCallback | None = None,
) -> Manifest:
    """Convert ``original`` into a processed bundle in ``out_dir``.

    ``out_dir`` must be a fresh directory; callers swap it in atomically.
    """
    progress = progress or (lambda _p: None)
    kind = classify(source_format)
    out_dir.mkdir(parents=True, exist_ok=True)

    if kind == "video" and not video_allowed(cfg):
        raise ProcessingError(
            "Video conversion is disabled on this device (processing role 'light'). "
            "Process the clip on a computer and import the bundle, e.g. "
            "`python -m pixelframe.cli process clip.mp4 --push http://<frame>:8000`."
        )

    if kind != "video":
        try:
            with Image.open(original) as src:
                source_thumbnail(src).save(out_dir / SOURCE_THUMB_NAME, "JPEG", quality=88)
        except Exception as exc:  # noqa: BLE001
            raise ProcessingError(f"Could not read image: {exc}") from exc

    if kind == "image":
        with Image.open(original) as src:
            src.load()
            frames_iter: Iterable[tuple[Image.Image, int]] = iter([(src.copy(), 0)])
        expected = 1
    elif kind == "animation":
        frames_iter, expected = _gif_frames(original)
        if ps.fps:
            frames_iter = _resample_timeline(frames_iter, ps.fps)
            expected = max(expected, 1)
    else:
        frames_iter, expected, _info = _video_frames(original, ps, cfg)

    durations: list[int] = []
    preview_frames: list[Image.Image] = []
    thumb: Image.Image | None = None
    count = 0
    with open(out_dir / FRAMES_NAME, "wb") as fh:
        for img, dur in frames_iter:
            if count >= cfg.max_animation_frames:
                log.info("%s: truncated at %d frames", media_id, count)
                break
            if count == 0 and kind == "video":
                source_thumbnail(img).save(out_dir / SOURCE_THUMB_NAME, "JPEG", quality=88)
            frame = render_frame(img, ps)
            fh.write(frame.tobytes())
            durations.append(dur)
            if len(preview_frames) < PREVIEW_MAX_FRAMES:
                preview_frames.append(frame)
            count += 1
            if count % 4 == 0:
                progress(min(0.95, count / max(expected, count + 1)))

    if count == 0:
        raise ProcessingError("No frames could be decoded from the file")

    thumb_index = 0 if count == 1 else min(len(preview_frames) - 1, count // 3)
    thumb = preview_frames[thumb_index]
    thumb.save(out_dir / THUMB_NAME, "PNG")
    _save_preview(preview_frames, durations[: len(preview_frames)], out_dir / PREVIEW_NAME)

    if count == 1:
        fps, duration, frame_durations = 0.0, 0.0, None
        manifest_type = "album_art" if media_type == "album_art" else "image"
    else:
        total_ms = sum(durations)
        duration = total_ms / 1000.0
        fps = round(count / duration, 3) if duration else float(cfg.default_fps)
        frame_durations = durations if len(set(durations)) > 1 else None
        manifest_type = "video" if kind == "video" else "animation"

    manifest = Manifest(
        id=media_id,
        type=manifest_type,
        fps=fps,
        frame_count=count,
        loop=ps.loop,
        duration=round(duration, 3),
        frame_durations_ms=frame_durations,
        original_filename=original_filename,
        processing=ps,
    )
    manifest.save(out_dir)
    progress(1.0)
    return manifest


def _save_preview(frames: list[Image.Image], durations: list[int], path: Path) -> None:
    if len(frames) == 1:
        frames[0].save(path, "PNG")
        return
    frames[0].save(
        path,
        "PNG",
        save_all=True,
        append_images=frames[1:],
        duration=[max(MIN_GIF_FRAME_MS, d) for d in durations],
        loop=0,
        disposal=0,
        blend=0,
    )


# ---------------------------------------------------------------------------
# Editor preview (no disk writes)
# ---------------------------------------------------------------------------


def render_preview(
    *,
    original: Path,
    source_format: str,
    ps: ProcessingSettings,
    cfg: Settings,
    max_frames: int = 48,
) -> RenderedFrames:
    kind = classify(source_format)
    out = RenderedFrames()
    if kind == "image":
        with Image.open(original) as src:
            src.load()
            out.frames.append(render_frame(src, ps).tobytes())
            out.durations_ms.append(0)
        return out
    if kind == "animation":
        frames, _ = _gif_frames(original)
        it: Iterable[tuple[Image.Image, int]] = _resample_timeline(frames, ps.fps) if ps.fps else frames
    else:
        if not video_allowed(cfg):
            raise ProcessingError("Video preview requires a computer with FFmpeg (processing role 'full').")
        fps = ps.fps or float(cfg.default_fps)
        it, _, _ = _video_frames(original, ps, cfg, limit_seconds=max_frames / fps)
    for img, dur in it:
        out.frames.append(render_frame(img, ps).tobytes())
        out.durations_ms.append(dur)
        if len(out.frames) >= max_frames:
            break
    if not out.frames:
        raise ProcessingError("No frames could be decoded")
    return out


def frames_to_png_strip(frames: list[bytes]) -> bytes:
    """Encode frames as a vertical PNG strip (64 × 64N) — compact for the browser."""
    strip = Image.new("RGB", (64, 64 * len(frames)))
    for i, fb in enumerate(frames):
        strip.paste(Image.frombytes("RGB", (64, 64), fb), (0, 64 * i))
    buf = io.BytesIO()
    strip.save(buf, "PNG", compress_level=3)
    return buf.getvalue()


def read_frame(bundle_dir: Path, manifest: Manifest, index: int) -> bytes:
    with open(bundle_dir / manifest.frames.file, "rb") as fh:
        fh.seek((index % manifest.frame_count) * FRAME_BYTES)
        return fh.read(FRAME_BYTES)
