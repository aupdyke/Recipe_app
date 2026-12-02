"""Procedurally generated sample media (first run / development).

Creates original-resolution files and feeds them through the normal upload
pipeline, so samples exercise exactly the same code paths as user uploads.
"""

from __future__ import annotations

import io
import logging
import math
from collections.abc import Iterator

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .config import Settings
from .media.processor import video_allowed
from .media.service import MediaService
from .media.video import encode_test_video, ffmpeg_available

log = logging.getLogger(__name__)
MARKER = ".samples_generated"


def _gradient(size: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    t = np.linspace(0, 1, size, dtype=np.float32)[:, None, None]
    arr = np.array(top, np.float32) * (1 - t) + np.array(bottom, np.float32) * t
    return Image.fromarray(np.repeat(arr, size, axis=1).astype(np.uint8), "RGB")


def sunset_grid(size: int = 600) -> Image.Image:
    img = _gradient(size, (38, 12, 64), (250, 110, 70))
    d = ImageDraw.Draw(img)
    cx, cy, r = size // 2, int(size * 0.52), int(size * 0.24)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(255, 196, 92))
    for i in range(6):  # sun stripes
        y = cy + int(r * 0.15) + i * int(r * 0.14)
        d.rectangle((cx - r, y, cx + r, y + 3 + i * 2), fill=(250, 120, 80))
    horizon = int(size * 0.66)
    d.rectangle((0, horizon, size, size), fill=(22, 6, 36))
    for i in range(1, 12):  # perspective grid
        y = horizon + int((i / 12) ** 2 * (size - horizon))
        d.line((0, y, size, y), fill=(236, 72, 153), width=2)
    for i in range(-10, 11):
        d.line((cx + i * 18, horizon, cx + i * 90, size), fill=(236, 72, 153), width=2)
    return img


def blue_hour(size: int = 600) -> Image.Image:
    img = _gradient(size, (10, 24, 48), (40, 90, 140))
    d = ImageDraw.Draw(img)
    for i, rr in enumerate(range(260, 20, -30)):
        shade = 60 + i * 20
        d.ellipse((size / 2 - rr, size / 2 - rr, size / 2 + rr, size / 2 + rr), outline=(shade, shade + 30, 230), width=10)
    return img.filter(ImageFilter.GaussianBlur(1.2))


def paper_moon(size: int = 600) -> Image.Image:
    img = Image.new("RGB", (size, size), (14, 16, 30))
    d = ImageDraw.Draw(img)
    rng = np.random.default_rng(3)
    for _ in range(160):
        x, y = rng.integers(0, size, 2)
        b = int(rng.integers(120, 255))
        d.point((int(x), int(y)), fill=(b, b, b))
    d.ellipse((150, 120, 450, 420), fill=(238, 232, 210))
    d.ellipse((215, 95, 505, 385), fill=(14, 16, 30))  # crescent cut-out
    d.rectangle((0, 470, size, size), fill=(30, 26, 22))
    d.text((40, 520), "PAPER MOON", fill=(238, 232, 210))
    return img


def plasma_frames(n: int = 48, size: int = 96) -> Iterator[Image.Image]:
    ys, xs = np.mgrid[0:size, 0:size].astype(np.float32) / size * 6.0
    for i in range(n):
        t = i / n * 2 * math.pi
        v = np.sin(xs + t) + np.sin(ys * 1.3 - t) + np.sin((xs + ys) * 0.7 + t) + np.sin(np.sqrt(xs**2 + ys**2) * 1.5 - t)
        r = (np.sin(v * math.pi / 2) * 0.5 + 0.5) * 255
        g = (np.sin(v * math.pi / 2 + 2.1) * 0.5 + 0.5) * 200
        b = (np.sin(v * math.pi / 2 + 4.2) * 0.5 + 0.5) * 255
        yield Image.fromarray(np.dstack([r, g, b]).astype(np.uint8), "RGB")


def test_pattern_frames(n: int = 32, size: int = 128) -> Iterator[Image.Image]:
    colors = [(255, 255, 255), (255, 255, 0), (0, 255, 255), (0, 255, 0), (255, 0, 255), (255, 0, 0), (0, 0, 255), (0, 0, 0)]
    for i in range(n):
        img = Image.new("RGB", (size, size))
        d = ImageDraw.Draw(img)
        w = size / len(colors)
        for k, c in enumerate(colors):
            d.rectangle((k * w, 0, (k + 1) * w, size * 0.7), fill=c)
        for k in range(16):
            g = int(k * 17)
            d.rectangle((k * size / 16, size * 0.7, (k + 1) * size / 16, size), fill=(g, g, g))
        x = int(i / n * size)
        d.rectangle((x, 0, x + 6, size), fill=(255, 255, 255))
        yield img


def ocean_frames(n: int = 72, w: int = 320, h: int = 180) -> Iterator[Image.Image]:
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    for i in range(n):
        t = i / n * 2 * math.pi
        wave = np.sin(xs / 23 + t * 2) * 6 + np.sin(xs / 9 - t * 3) * 2
        sea = ys > (h * 0.45 + wave)
        sky = 1 - ys / h
        r = np.where(sea, 10 + 20 * np.sin(ys / 5 + t * 4) ** 2, 250 * sky)
        g = np.where(sea, 60 + 50 * np.sin(ys / 5 + t * 4) ** 2, 150 * sky + 40)
        b = np.where(sea, 120 + 60 * np.sin(ys / 7 - t * 2) ** 2, 120 + 80 * sky)
        yield Image.fromarray(np.dstack([r, g, b]).clip(0, 255).astype(np.uint8), "RGB")


def _png(img: Image.Image) -> io.BytesIO:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    buf.seek(0)
    return buf


def _gif(frames: Iterator[Image.Image], duration: int) -> io.BytesIO:
    frames_l = list(frames)
    buf = io.BytesIO()
    frames_l[0].save(buf, "GIF", save_all=True, append_images=frames_l[1:], duration=duration, loop=0)
    buf.seek(0)
    return buf


def generate_samples(cfg: Settings, media: MediaService, force: bool = False) -> list[str]:
    marker = cfg.data_dir / MARKER
    if marker.exists() and not force:
        return []
    created: list[str] = []
    specs = [
        ("Sunset Grid", "sunset-grid.png", lambda: _png(sunset_grid()), "album_art"),
        ("Blue Hour", "blue-hour.png", lambda: _png(blue_hour()), "album_art"),
        ("Paper Moon", "paper-moon.png", lambda: _png(paper_moon()), "album_art"),
        ("Plasma", "plasma.gif", lambda: _gif(plasma_frames(), 60), "animation"),
        ("Test Pattern", "test-pattern.gif", lambda: _gif(test_pattern_frames(), 80), "animation"),
    ]
    for title, filename, make, mtype in specs:
        try:
            m = media.save_upload(make(), filename, mtype, title)
            created.append(m.id)
        except Exception:  # noqa: BLE001
            log.exception("Failed to create sample %s", title)
    if video_allowed(cfg) and ffmpeg_available(cfg.ffmpeg_path):
        tmp = cfg.cache_dir / "ocean-drift.mp4"
        try:
            encode_test_video(str(tmp), ocean_frames(), (320, 180), 24, cfg.ffmpeg_path)
            with open(tmp, "rb") as fh:
                created.append(media.save_upload(fh, "ocean-drift.mp4", "video", "Ocean Drift").id)
        except Exception:  # noqa: BLE001
            log.exception("Failed to create sample video")
        finally:
            tmp.unlink(missing_ok=True)
    marker.write_text("\n".join(created))
    log.info("Generated %d sample media items", len(created))
    return created
