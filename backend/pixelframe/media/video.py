"""FFmpeg integration: locate binaries, probe metadata, stream decoded frames.

Frames are decoded by FFmpeg at the target frame rate and pre-scaled so the
long side is at most ``WORK_SIZE`` pixels, then piped as raw RGB24 to Python
one frame at a time. Final cropping / colour work happens in
:func:`pixelframe.media.image.render_frame` so videos match the editor
preview exactly. Memory use is one working frame regardless of clip length.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache

from PIL import Image

log = logging.getLogger(__name__)

WORK_SIZE = 320


class VideoError(RuntimeError):
    pass


class FFmpegUnavailableError(VideoError):
    pass


@dataclass(frozen=True)
class VideoInfo:
    width: int
    height: int
    duration: float
    fps: float
    codec: str | None = None


@lru_cache
def find_ffmpeg(configured: str | None = None) -> str:
    if configured:
        return configured
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg  # type: ignore[import-not-found]

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # noqa: BLE001
        raise FFmpegUnavailableError(
            "FFmpeg was not found. Install FFmpeg or `pip install imageio-ffmpeg`."
        ) from exc


@lru_cache
def find_ffprobe(configured: str | None = None) -> str | None:
    return configured or shutil.which("ffprobe")


def ffmpeg_available(configured: str | None = None) -> bool:
    try:
        find_ffmpeg(configured)
        return True
    except FFmpegUnavailableError:
        return False


def _parse_rate(rate: str | None) -> float:
    if not rate or rate in ("0/0", "N/A"):
        return 0.0
    if "/" in rate:
        num, den = rate.split("/", 1)
        return float(num) / float(den) if float(den) else 0.0
    return float(rate)


def probe(path: str, ffmpeg: str | None = None, ffprobe: str | None = None) -> VideoInfo:
    """Read width/height/duration/fps. Uses ffprobe when available, else parses ffmpeg."""
    probe_bin = find_ffprobe(ffprobe)
    if probe_bin:
        proc = subprocess.run(
            [probe_bin, "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=width,height,avg_frame_rate,r_frame_rate,codec_name,duration:format=duration",
             "-of", "json", path],
            capture_output=True, text=True, timeout=30,
        )
        if proc.returncode == 0:
            data = json.loads(proc.stdout or "{}")
            streams = data.get("streams") or []
            if not streams:
                raise VideoError("File contains no video stream")
            s = streams[0]
            duration = float(s.get("duration") or data.get("format", {}).get("duration") or 0)
            fps = _parse_rate(s.get("avg_frame_rate")) or _parse_rate(s.get("r_frame_rate"))
            return VideoInfo(int(s["width"]), int(s["height"]), duration, fps, s.get("codec_name"))
        log.warning("ffprobe failed (%s); falling back to ffmpeg parsing", proc.stderr.strip()[:200])

    proc = subprocess.run([find_ffmpeg(ffmpeg), "-hide_banner", "-i", path], capture_output=True, text=True, timeout=30)
    text = proc.stderr
    stream = re.search(r"Stream #\S+.*?Video: (\w+).*?, (\d{2,5})x(\d{2,5})", text)
    if not stream:
        raise VideoError("Could not read video stream (file may be corrupt or unsupported)")
    dur = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", text)
    duration = (int(dur[1]) * 3600 + int(dur[2]) * 60 + float(dur[3])) if dur else 0.0
    fps_m = re.search(r"(\d+(?:\.\d+)?) fps", text) or re.search(r"(\d+(?:\.\d+)?) tbr", text)
    fps = float(fps_m[1]) if fps_m else 0.0
    return VideoInfo(int(stream[2]), int(stream[3]), duration, fps, stream[1])


def work_size(width: int, height: int) -> tuple[int, int]:
    scale = min(1.0, WORK_SIZE / max(width, height))
    w = max(2, int(round(width * scale / 2)) * 2)
    h = max(2, int(round(height * scale / 2)) * 2)
    return w, h


def iter_frames(
    path: str,
    info: VideoInfo,
    fps: float,
    start: float = 0.0,
    duration: float | None = None,
    ffmpeg: str | None = None,
) -> Iterator[Image.Image]:
    """Yield decoded frames (PIL RGB, working resolution) at ``fps``."""
    w, h = work_size(info.width, info.height)
    cmd = [find_ffmpeg(ffmpeg), "-v", "error", "-nostdin"]
    if start > 0:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", path]
    if duration is not None:
        cmd += ["-t", f"{duration:.3f}"]
    cmd += ["-an", "-vf", f"fps={fps:g},scale={w}:{h}:flags=area", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]

    frame_size = w * h * 3
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=frame_size)
    assert proc.stdout is not None
    produced = 0
    try:
        while True:
            buf = proc.stdout.read(frame_size)
            if len(buf) < frame_size:
                break
            produced += 1
            yield Image.frombuffer("RGB", (w, h), buf, "raw", "RGB", 0, 1)
    finally:
        proc.stdout.close()
        try:
            proc.kill()
        except OSError:
            pass
        stderr = proc.stderr.read().decode(errors="ignore") if proc.stderr else ""
        proc.wait()
        if proc.stderr:
            proc.stderr.close()
    if produced == 0:
        raise VideoError(f"FFmpeg produced no frames: {stderr.strip()[:300] or 'unknown error'}")


def encode_test_video(path: str, frames: Iterator[Image.Image], size: tuple[int, int], fps: int, ffmpeg: str | None = None) -> None:
    """Encode PIL frames into an MP4 (used for sample media and tests)."""
    w, h = size
    cmd = [find_ffmpeg(ffmpeg), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
           "-r", str(fps), "-i", "pipe:0", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", path]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for frame in frames:
            proc.stdin.write(frame.convert("RGB").tobytes())
    finally:
        proc.stdin.close()
        err = proc.stderr.read().decode(errors="ignore") if proc.stderr else ""
        rc = proc.wait()
    if rc != 0:
        raise VideoError(f"FFmpeg encode failed: {err.strip()[:300]}")
