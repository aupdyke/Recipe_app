"""File-system helpers: safe names, upload type detection, path containment."""

from __future__ import annotations

import re
import shutil
import unicodedata
from pathlib import Path

from ..config import Settings

ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "gif", "mp4", "webm"}
IMAGE_FORMATS = {"jpeg", "png"}
ANIMATION_FORMATS = {"gif"}
VIDEO_FORMATS = {"mp4", "webm"}


class UnsupportedMediaError(ValueError):
    pass


def sanitize_filename(name: str, max_length: int = 120) -> str:
    """Strip directories and unsafe characters from a client-supplied name."""
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    name = re.sub(r"[^A-Za-z0-9._ -]+", "_", name).strip(" .")
    name = re.sub(r"_+", "_", name)
    if not name:
        name = "upload"
    if len(name) > max_length:
        stem, dot, ext = name.rpartition(".")
        name = (stem[: max_length - len(ext) - 1] + "." + ext) if dot else name[:max_length]
    return name


def title_from_filename(name: str) -> str:
    stem = sanitize_filename(name).rsplit(".", 1)[0]
    return re.sub(r"[_-]+", " ", stem).strip().title() or "Untitled"


def detect_format(header: bytes) -> str | None:
    """Identify an upload from its leading bytes (never trust the extension)."""
    if header.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if header[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if header.startswith(b"\x1a\x45\xdf\xa3"):
        return "webm"  # EBML (WebM / Matroska)
    if len(header) >= 12 and header[4:8] == b"ftyp":
        brand = header[8:12]
        if brand in (b"isom", b"iso2", b"iso4", b"iso5", b"iso6", b"mp41", b"mp42", b"avc1", b"M4V ", b"MSNV", b"dash", b"3gp4", b"3gp5"):
            return "mp4"
        if brand in (b"qt  ",):
            return "mp4"  # QuickTime container; FFmpeg handles it identically
    return None


def check_extension(filename: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise UnsupportedMediaError(
            f"Unsupported file type '.{ext or '?'}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}"
        )
    return ext


def ensure_within(base: Path, candidate: Path) -> Path:
    """Resolve ``candidate`` and refuse anything outside ``base`` (path traversal)."""
    base_r = base.resolve()
    cand_r = candidate.resolve()
    if cand_r != base_r and base_r not in cand_r.parents:
        raise PermissionError(f"Path escapes storage root: {candidate}")
    return cand_r


def to_relative(settings: Settings, path: Path) -> str:
    return ensure_within(settings.data_dir, path).relative_to(settings.data_dir.resolve()).as_posix()


def from_relative(settings: Settings, rel: str | None) -> Path | None:
    if not rel:
        return None
    return ensure_within(settings.data_dir, settings.data_dir / rel)


def remove_tree(path: Path | None) -> bool:
    """Best-effort recursive delete. Returns False if something is still locked."""
    if path is None or not path.exists():
        return True
    if path.is_file():
        try:
            path.unlink()
            return True
        except OSError:
            return False
    shutil.rmtree(path, ignore_errors=True)
    return not path.exists()
