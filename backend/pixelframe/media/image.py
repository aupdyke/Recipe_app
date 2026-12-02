"""Single-frame conversion: any Pillow image -> exact 64×64 LED frame.

Every path that produces pixels for the matrix (uploads, GIF frames, video
frames, the editor preview) goes through :func:`render_frame` so what the
browser previews is exactly what the panel shows.
"""

from __future__ import annotations

import numpy as np
from PIL import Image, ImageEnhance, ImageOps

from ..config import MATRIX_SIZE
from .formats import ProcessingSettings

_RESAMPLE = {
    "lanczos": Image.Resampling.LANCZOS,
    "box": Image.Resampling.BOX,
    "nearest": Image.Resampling.NEAREST,
}

# 4×4 Bayer matrix normalised to (-0.5, 0.5)
_BAYER4 = (np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]], dtype=np.float32) + 0.5) / 16.0 - 0.5


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def flatten_alpha(img: Image.Image, background: str) -> Image.Image:
    """Return an RGB image, compositing any transparency over ``background``."""
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        base = Image.new("RGBA", rgba.size, hex_to_rgb(background) + (255,))
        base.alpha_composite(rgba)
        return base.convert("RGB")
    return img.convert("RGB")


def compute_crop_box(src_w: int, src_h: int, settings: ProcessingSettings) -> tuple[float, float, float, float]:
    """Square crop window for *fill* mode honouring zoom and focal point."""
    side = min(src_w, src_h) / settings.zoom
    max_x = src_w - side
    max_y = src_h - side
    left = max_x * settings.crop_x
    top = max_y * settings.crop_y
    return (left, top, left + side, top + side)


def _fit(img: Image.Image, settings: ProcessingSettings, resample: Image.Resampling) -> Image.Image:
    w, h = img.size
    if settings.zoom > 1.0:
        # Zoom in fit mode crops around the focal point before letterboxing.
        cw, ch = w / settings.zoom, h / settings.zoom
        left = (w - cw) * settings.crop_x
        top = (h - ch) * settings.crop_y
        img = img.crop((left, top, left + cw, top + ch))
        w, h = img.size
    scale = MATRIX_SIZE / max(w, h)
    new_w = max(1, round(w * scale))
    new_h = max(1, round(h * scale))
    resized = img.resize((new_w, new_h), resample, reducing_gap=3.0)
    canvas = Image.new("RGB", (MATRIX_SIZE, MATRIX_SIZE), hex_to_rgb(settings.background))
    canvas.paste(resized, ((MATRIX_SIZE - new_w) // 2, (MATRIX_SIZE - new_h) // 2))
    return canvas


def _fill(img: Image.Image, settings: ProcessingSettings, resample: Image.Resampling) -> Image.Image:
    box = compute_crop_box(img.width, img.height, settings)
    return img.resize((MATRIX_SIZE, MATRIX_SIZE), resample, box=box, reducing_gap=3.0)


def _apply_gamma(img: Image.Image, gamma: float) -> Image.Image:
    inv = 1.0 / gamma
    lut = [min(255, round(((i / 255.0) ** inv) * 255)) for i in range(256)]
    return img.point(lut * 3)


def _quantize(arr: np.ndarray, levels: int) -> np.ndarray:
    step = 255.0 / (levels - 1)
    return np.clip(np.round(arr / step) * step, 0, 255)


def dither(img: Image.Image, method: str, color_depth: int) -> Image.Image:
    if method == "none" and color_depth >= 8:
        return img
    levels = 2**color_depth
    arr = np.asarray(img, dtype=np.float32)
    if method == "ordered":
        step = 255.0 / (levels - 1)
        h, w, _ = arr.shape
        threshold = np.tile(_BAYER4, (h // 4 + 1, w // 4 + 1))[:h, :w, None]
        out = _quantize(arr + threshold * step, levels)
    elif method == "floyd_steinberg":
        out = _floyd_steinberg(arr, levels)
    else:
        out = _quantize(arr, levels)
    return Image.fromarray(out.astype(np.uint8), "RGB")


def _floyd_steinberg(arr: np.ndarray, levels: int) -> np.ndarray:
    """Serpentine Floyd–Steinberg error diffusion.

    Implemented on plain Python float lists per channel: for a 64×64 frame
    this is several times faster than per-pixel NumPy indexing.
    """
    h, w, channels = arr.shape
    step = 255.0 / (levels - 1)
    out = np.empty_like(arr)
    for c in range(channels):
        plane = arr[:, :, c].tolist()
        for y in range(h):
            row = plane[y]
            nxt = plane[y + 1] if y + 1 < h else None
            if y % 2 == 0:
                xs, d = range(w), 1
            else:
                xs, d = range(w - 1, -1, -1), -1
            for x in xs:
                old = row[x]
                new = round(old / step) * step
                if new < 0.0:
                    new = 0.0
                elif new > 255.0:
                    new = 255.0
                row[x] = new
                err = old - new
                xn = x + d
                if 0 <= xn < w:
                    row[xn] += err * 0.4375
                if nxt is not None:
                    xb = x - d
                    if 0 <= xb < w:
                        nxt[xb] += err * 0.1875
                    nxt[x] += err * 0.3125
                    if 0 <= xn < w:
                        nxt[xn] += err * 0.0625
        out[:, :, c] = plane
    return np.clip(out, 0, 255)


def render_frame(img: Image.Image, settings: ProcessingSettings) -> Image.Image:
    """Convert an arbitrary image to the final 64×64 RGB frame."""
    img = ImageOps.exif_transpose(img) if img.format == "JPEG" else img
    rgb = flatten_alpha(img, settings.background)
    resample = _RESAMPLE[settings.resample]
    frame = _fill(rgb, settings, resample) if settings.fit == "fill" else _fit(rgb, settings, resample)

    if settings.brightness != 1.0:
        frame = ImageEnhance.Brightness(frame).enhance(settings.brightness)
    if settings.contrast != 1.0:
        frame = ImageEnhance.Contrast(frame).enhance(settings.contrast)
    if settings.saturation != 1.0:
        frame = ImageEnhance.Color(frame).enhance(settings.saturation)
    if settings.gamma != 1.0:
        frame = _apply_gamma(frame, settings.gamma)
    frame = dither(frame, settings.dither, settings.color_depth)
    assert frame.size == (MATRIX_SIZE, MATRIX_SIZE) and frame.mode == "RGB"
    return frame


def frame_bytes(frame: Image.Image) -> bytes:
    return frame.tobytes()


def source_thumbnail(img: Image.Image, size: int = 256) -> Image.Image:
    thumb = flatten_alpha(img, "#000000")
    thumb.thumbnail((size, size), Image.Resampling.LANCZOS)
    return thumb
