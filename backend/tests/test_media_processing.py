from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from pixelframe.config import ProcessingRole, Settings
from pixelframe.media import video
from pixelframe.media.formats import FRAME_BYTES, InvalidBundleError, ProcessingSettings, validate_bundle
from pixelframe.media.image import compute_crop_box, render_frame
from pixelframe.media.processor import ProcessingError, process_original, render_preview
from pixelframe.media.storage import detect_format, ensure_within, sanitize_filename

from .conftest import gif_bytes, png_bytes

needs_ffmpeg = pytest.mark.skipif(not video.ffmpeg_available(), reason="FFmpeg not available")


def _write(tmp: Path, name: str, data: bytes) -> Path:
    p = tmp / name
    p.write_bytes(data)
    return p


def _process(cfg: Settings, path: Path, fmt: str, ps: ProcessingSettings | None = None, mtype: str = "image"):
    out = cfg.data_dir / "out" / path.stem
    m = process_original(media_id="m1", original=path, original_filename=path.name, source_format=fmt,
                         media_type=mtype, ps=ps or ProcessingSettings(), out_dir=out, cfg=cfg)
    return m, out


# ---------------------------------------------------------------- images
@pytest.mark.parametrize("size", [(300, 200), (200, 300), (64, 64), (17, 900)])
@pytest.mark.parametrize("fit", ["fill", "fit"])
def test_image_conversion_produces_64x64(size, fit):
    frame = render_frame(Image.new("RGB", size, "red"), ProcessingSettings(fit=fit))
    assert frame.size == (64, 64)
    assert frame.mode == "RGB"
    assert len(frame.tobytes()) == FRAME_BYTES


def test_fit_letterboxes_with_background():
    frame = render_frame(Image.new("RGB", (200, 100), "white"), ProcessingSettings(fit="fit", background="#ff0000"))
    arr = np.asarray(frame)
    assert tuple(arr[0, 32]) == (255, 0, 0)  # top bar is background
    assert tuple(arr[32, 32]) == (255, 255, 255)  # middle is image


def test_fill_crop_position_moves_window():
    img = Image.new("RGB", (200, 100), "black")
    img.paste(Image.new("RGB", (100, 100), "white"), (100, 0))  # right half white
    left = np.asarray(render_frame(img, ProcessingSettings(crop_x=0.0)))
    right = np.asarray(render_frame(img, ProcessingSettings(crop_x=1.0)))
    assert left.mean() < 10 and right.mean() > 245
    assert compute_crop_box(200, 100, ProcessingSettings(crop_x=0.5)) == (50.0, 0.0, 150.0, 100.0)


def test_transparency_is_composited_on_background():
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    frame = render_frame(img, ProcessingSettings(background="#00ff00"))
    assert tuple(np.asarray(frame)[10, 10]) == (0, 255, 0)


def test_adjustments_change_pixels():
    base = Image.new("RGB", (64, 64), (100, 120, 140))
    plain = np.asarray(render_frame(base, ProcessingSettings())).astype(int)
    bright = np.asarray(render_frame(base, ProcessingSettings(brightness=1.5))).astype(int)
    gray = np.asarray(render_frame(base, ProcessingSettings(saturation=0.0)))
    assert bright.mean() > plain.mean()
    assert gray[0, 0, 0] == gray[0, 0, 1] == gray[0, 0, 2]


@pytest.mark.parametrize("method", ["ordered", "floyd_steinberg", "none"])
def test_dithering_limits_colour_levels(method):
    gradient = Image.fromarray(np.tile(np.linspace(0, 255, 64, dtype=np.uint8), (64, 1))).convert("RGB")
    frame = np.asarray(render_frame(gradient, ProcessingSettings(dither=method, color_depth=2)))
    assert set(np.unique(frame)) <= {0, 85, 170, 255}


# ---------------------------------------------------------------- bundles
def test_png_bundle_is_complete(cfg, tmp_path):
    m, out = _process(cfg, _write(tmp_path, "a.png", png_bytes()), "png")
    assert m.frame_count == 1 and m.type == "image"
    assert validate_bundle(out).frame_count == 1
    for name in ("manifest.json", "frames.rgb", "thumb.png", "preview.png", "source_thumb.jpg"):
        assert (out / name).exists()
    assert Image.open(out / "thumb.png").size == (64, 64)


def test_gif_keeps_variable_timing(cfg, tmp_path):
    m, out = _process(cfg, _write(tmp_path, "a.gif", gif_bytes(4, [50, 150, 50, 150])), "gif", mtype="animation")
    assert m.type == "animation" and m.frame_count == 4
    assert m.frame_durations_ms == [50, 150, 50, 150]
    assert m.duration == pytest.approx(0.4)
    assert (out / "frames.rgb").stat().st_size == 4 * FRAME_BYTES


def test_gif_resampled_to_fixed_fps(cfg, tmp_path):
    m, _ = _process(cfg, _write(tmp_path, "a.gif", gif_bytes(4, 250)), "gif", ProcessingSettings(fps=10), "animation")
    assert m.frame_durations_ms is None
    assert m.frame_count == 10  # 1 s at 10 fps
    assert m.fps == pytest.approx(10.0)


def test_corrupt_image_raises(cfg, tmp_path):
    with pytest.raises(ProcessingError):
        _process(cfg, _write(tmp_path, "bad.png", b"\x89PNG\r\n\x1a\n" + b"garbage" * 10), "png")


def test_validate_bundle_detects_truncation(cfg, tmp_path):
    _, out = _process(cfg, _write(tmp_path, "a.gif", gif_bytes(3)), "gif", mtype="animation")
    with open(out / "frames.rgb", "r+b") as fh:
        fh.truncate(FRAME_BYTES + 5)
    with pytest.raises(InvalidBundleError):
        validate_bundle(out)


def test_editor_preview_matches_processed_output(cfg, tmp_path):
    path = _write(tmp_path, "a.png", png_bytes())
    ps = ProcessingSettings(fit="fit", contrast=1.4, dither="ordered", color_depth=5)
    preview = render_preview(original=path, source_format="png", ps=ps, cfg=cfg)
    _, out = _process(cfg, path, "png", ps)
    assert preview.frames[0] == (out / "frames.rgb").read_bytes()


# ---------------------------------------------------------------- video
@needs_ffmpeg
def test_video_conversion_produces_sized_frames(cfg, tmp_path):
    src = tmp_path / "clip.mp4"
    frames = (Image.new("RGB", (320, 180), (i * 8, 50, 200 - i * 4)) for i in range(48))
    video.encode_test_video(str(src), frames, (320, 180), 24)
    info = video.probe(str(src))
    assert (info.width, info.height) == (320, 180)
    assert info.duration == pytest.approx(2.0, abs=0.15)

    m, out = _process(cfg, src, "mp4", ProcessingSettings(fps=10, fit="fit"), "video")
    assert m.type == "video"
    assert m.width == m.height == 64
    assert m.fps == pytest.approx(10, abs=0.5)
    assert 18 <= m.frame_count <= 21
    assert (out / "frames.rgb").stat().st_size == m.frame_count * FRAME_BYTES
    first = np.frombuffer((out / "frames.rgb").read_bytes()[:FRAME_BYTES], np.uint8).reshape(64, 64, 3)
    assert first[0, 32].sum() < 10  # letterbox bar (16:9 in a square)


@needs_ffmpeg
def test_video_trim_window(cfg, tmp_path):
    src = tmp_path / "clip.mp4"
    video.encode_test_video(str(src), (Image.new("RGB", (160, 160), "blue") for _ in range(72)), (160, 160), 24)
    m, _ = _process(cfg, src, "mp4", ProcessingSettings(fps=12, start_time=1.0, end_time=2.0), "video")
    assert 11 <= m.frame_count <= 13


def test_video_refused_in_light_role(tmp_path):
    cfg = Settings(data_dir=tmp_path / "d", processing_role=ProcessingRole.LIGHT, generate_samples=False)
    src = _write(tmp_path, "x.mp4", b"\x00\x00\x00\x18ftypisom" + b"\x00" * 64)
    with pytest.raises(ProcessingError, match="disabled"):
        _process(cfg, src, "mp4", mtype="video")


# ---------------------------------------------------------------- storage
def test_detect_format_uses_magic_bytes():
    assert detect_format(png_bytes()[:32]) == "png"
    assert detect_format(gif_bytes()[:32]) == "gif"
    assert detect_format(b"\xff\xd8\xff\xe0" + b"\x00" * 20) == "jpeg"
    assert detect_format(b"\x1a\x45\xdf\xa3" + b"\x00" * 20) == "webm"
    assert detect_format(b"hello world, not an image") is None


@pytest.mark.parametrize("raw,expected", [
    ("../../etc/passwd.png", "passwd.png"),
    ("C:\\Windows\\evil.gif", "evil.gif"),
    ("my photo (1).jpg", "my photo _1_.jpg"),
    ("....png", "png"),
    ("", "upload"),
])
def test_sanitize_filename(raw, expected):
    assert sanitize_filename(raw) == expected


def test_ensure_within_blocks_traversal(tmp_path):
    with pytest.raises(PermissionError):
        ensure_within(tmp_path / "data", tmp_path / "data" / ".." / "secret")
    assert ensure_within(tmp_path, tmp_path / "a" / "b").name == "b"


def test_decompression_bomb_protection_configured():
    assert Image.MAX_IMAGE_PIXELS is not None and Image.MAX_IMAGE_PIXELS <= 100_000_000
    _ = io  # keep import used
