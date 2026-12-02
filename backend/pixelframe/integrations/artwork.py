"""Album-artwork cache: download once, keep the original and the LED frame.

Files live in ``data/cache/artwork/<sha1(url)>.{jpg,rgb}``. When the network
is down a cached frame is returned, so album mode keeps working offline.
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import time
from pathlib import Path

import httpx
from PIL import Image

from ..media.formats import FRAME_BYTES, ProcessingSettings
from ..media.image import render_frame

log = logging.getLogger(__name__)

MAX_ARTWORK_BYTES = 10 * 1024 * 1024
MAX_CACHE_FILES = 400


class ArtworkCache:
    def __init__(self, directory: Path, client: httpx.AsyncClient | None = None) -> None:
        self.dir = directory
        self.dir.mkdir(parents=True, exist_ok=True)
        self._client = client

    @staticmethod
    def key(url: str) -> str:
        return hashlib.sha1(url.encode()).hexdigest()

    def frame_path(self, url: str) -> Path:
        return self.dir / f"{self.key(url)}.rgb"

    def cached_frame(self, url: str) -> bytes | None:
        p = self.frame_path(url)
        if p.is_file() and p.stat().st_size == FRAME_BYTES:
            os.utime(p, None)  # LRU touch
            return p.read_bytes()
        return None

    async def get_frame(self, url: str) -> bytes | None:
        cached = self.cached_frame(url)
        if cached is not None:
            return cached
        if not url.startswith(("https://", "http://")):
            return None
        try:
            client = self._client or httpx.AsyncClient(timeout=10.0, follow_redirects=True)
            try:
                resp = await client.get(url)
            finally:
                if self._client is None:
                    await client.aclose()
            resp.raise_for_status()
            if len(resp.content) > MAX_ARTWORK_BYTES:
                raise ValueError("artwork too large")
            img = Image.open(io.BytesIO(resp.content))
            img.load()
        except Exception as exc:  # noqa: BLE001 - network/image errors are non-fatal
            log.warning("Artwork download failed (%s): %s", url[:80], exc)
            return None
        frame = render_frame(img, ProcessingSettings(fit="fill")).tobytes()
        img.convert("RGB").save(self.dir / f"{self.key(url)}.jpg", "JPEG", quality=90)
        self.frame_path(url).write_bytes(frame)
        self._prune()
        return frame

    def original_path(self, url: str) -> Path | None:
        p = self.dir / f"{self.key(url)}.jpg"
        return p if p.is_file() else None

    def _prune(self) -> None:
        files = sorted(self.dir.glob("*.rgb"), key=lambda p: p.stat().st_mtime)
        for old in files[: max(0, len(files) - MAX_CACHE_FILES)]:
            for sib in (old, old.with_suffix(".jpg")):
                try:
                    sib.unlink()
                except OSError:
                    pass

    def stats(self) -> dict[str, float]:
        files = list(self.dir.glob("*.rgb"))
        return {"entries": len(files), "oldest": min((f.stat().st_mtime for f in files), default=time.time())}
