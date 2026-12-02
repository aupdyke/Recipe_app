"""Media library service: uploads, background processing, import/export."""

from __future__ import annotations

import io
import json
import logging
import secrets
import shutil
import threading
import zipfile
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import BinaryIO

from sqlalchemy import select

from ..config import Settings
from ..db import session_scope
from ..events import EventBus
from ..models import Media, MediaType, ProcessingStatus, new_id
from .formats import (
    FRAME_BYTES,
    FRAMES_NAME,
    MANIFEST_NAME,
    PREVIEW_NAME,
    SOURCE_THUMB_NAME,
    THUMB_NAME,
    InvalidBundleError,
    Manifest,
    ProcessingSettings,
    validate_bundle,
)
from .processor import ProcessingError, classify, process_original, video_allowed
from .storage import (
    UnsupportedMediaError,
    check_extension,
    detect_format,
    from_relative,
    remove_tree,
    sanitize_filename,
    title_from_filename,
    to_relative,
)

log = logging.getLogger(__name__)

BUNDLE_FILES = {MANIFEST_NAME, FRAMES_NAME, THUMB_NAME, PREVIEW_NAME, SOURCE_THUMB_NAME, "media.json"}
CHUNK = 1024 * 1024


class UploadTooLargeError(ValueError):
    pass


class MediaService:
    def __init__(self, cfg: Settings, bus: EventBus, on_processed: Callable[[str], None] | None = None) -> None:
        self.cfg = cfg
        self.bus = bus
        # A single worker keeps peak RAM predictable on the Pi.
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="media-worker")
        self._futures: dict[str, Future[None]] = {}
        self._lock = threading.Lock()
        self.on_processed = on_processed

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)

    # ------------------------------------------------------------------ upload
    def save_upload(self, stream: BinaryIO, filename: str, media_type: str | None, title: str | None) -> Media:
        safe = sanitize_filename(filename)
        check_extension(safe)
        header = stream.read(32)
        fmt = detect_format(header)
        if fmt is None:
            raise UnsupportedMediaError("File content is not a supported JPG, PNG, GIF, MP4 or WebM file")
        kind = classify(fmt)
        if kind == "video" and not video_allowed(self.cfg):
            raise UnsupportedMediaError(
                "Video conversion is disabled on this device. Convert the clip on a computer running "
                "PIXELFRAME and import the bundle (see README → 'Processing video for the Pi')."
            )
        if media_type is None:
            media_type = {"image": MediaType.IMAGE, "animation": MediaType.ANIMATION, "video": MediaType.VIDEO}[kind].value
        elif media_type == MediaType.ALBUM_ART.value and kind != "image":
            raise UnsupportedMediaError("Album artwork must be a still image (JPG or PNG)")

        media = Media(
            id=new_id("media"),
            title=(title or title_from_filename(safe))[:200],
            original_filename=safe,
            source_format=fmt,
            media_type=media_type,
            processing_status=ProcessingStatus.PENDING.value,
            metadata_json="{}",
        )
        ext = "jpg" if fmt == "jpeg" else fmt
        dest_dir = self.cfg.originals_dir
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / f"{media.id}.{ext}"
        written = len(header)
        try:
            with open(dest, "wb") as out:
                out.write(header)
                while chunk := stream.read(CHUNK):
                    written += len(chunk)
                    if written > self.cfg.max_upload_bytes:
                        raise UploadTooLargeError(f"File exceeds the {self.cfg.max_upload_mb} MB upload limit")
                    out.write(chunk)
        except Exception:
            dest.unlink(missing_ok=True)
            raise
        media.original_path = to_relative(self.cfg, dest)
        media.meta = {"size_bytes": written, "processing": ProcessingSettings().model_dump()}
        with session_scope() as s:
            s.add(media)
        self.schedule(media.id)
        return media

    # -------------------------------------------------------------- processing
    def schedule(self, media_id: str, settings: ProcessingSettings | None = None) -> Future[None]:
        with session_scope() as s:
            m = s.get(Media, media_id)
            if m is None:
                raise KeyError(media_id)
            if settings is not None:
                meta = m.meta
                meta["processing"] = settings.model_dump()
                m.meta = meta
            m.processing_status = ProcessingStatus.PENDING.value
            m.processing_error = None
        fut = self._executor.submit(self._process, media_id)
        with self._lock:
            self._futures[media_id] = fut
        self.bus.publish("processing.progress", {"media_id": media_id, "status": "pending", "progress": 0.0})
        return fut

    def wait(self, media_id: str, timeout: float = 60.0) -> None:
        with self._lock:
            fut = self._futures.get(media_id)
        if fut:
            fut.result(timeout)

    def _process(self, media_id: str) -> None:
        with session_scope() as s:
            m = s.get(Media, media_id)
            if m is None:
                return
            m.processing_status = ProcessingStatus.PROCESSING.value
            original = from_relative(self.cfg, m.original_path)
            filename, fmt, mtype = m.original_filename, m.source_format, m.media_type
            settings = ProcessingSettings.model_validate(m.meta.get("processing") or {})
            old_processed = m.processed_path
        self.bus.publish("processing.progress", {"media_id": media_id, "status": "processing", "progress": 0.0})

        out_dir = self.cfg.processed_dir / media_id / secrets.token_hex(4)
        last = [0.0]

        def progress(p: float) -> None:
            if p - last[0] >= 0.05 or p >= 1.0:
                last[0] = p
                self.bus.publish("processing.progress", {"media_id": media_id, "status": "processing", "progress": round(p, 3)})

        try:
            if original is None or not original.exists():
                raise ProcessingError("Original file is missing; re-upload the media")
            manifest = process_original(
                media_id=media_id, original=original, original_filename=filename, source_format=fmt,
                media_type=mtype, ps=settings, out_dir=out_dir, cfg=self.cfg, progress=progress,
            )
        except Exception as exc:  # noqa: BLE001 - report any failure to the user
            log.exception("Processing failed for %s", media_id)
            remove_tree(out_dir)
            msg = str(exc) if isinstance(exc, ProcessingError | ValueError) else f"Processing failed: {exc}"
            with session_scope() as s:
                m = s.get(Media, media_id)
                if m:
                    m.processing_status = ProcessingStatus.ERROR.value
                    m.processing_error = msg
            self.bus.publish("processing.progress", {"media_id": media_id, "status": "error", "error": msg})
            return

        with session_scope() as s:
            m = s.get(Media, media_id)
            if m is None:  # deleted while processing
                remove_tree(out_dir)
                return
            self._apply_manifest(m, manifest, out_dir)
        if old_processed:
            self._remove_old_revision(old_processed)
        self.bus.publish("processing.progress", {"media_id": media_id, "status": "ready", "progress": 1.0})
        self.bus.publish("media.updated", {"media_id": media_id})
        if self.on_processed:
            self.on_processed(media_id)

    def _apply_manifest(self, m: Media, manifest: Manifest, out_dir: Path) -> None:
        m.processed_path = to_relative(self.cfg, out_dir)
        m.thumbnail_path = to_relative(self.cfg, out_dir / THUMB_NAME)
        m.width, m.height = manifest.width, manifest.height
        m.fps = manifest.fps
        m.frame_count = manifest.frame_count
        m.duration = manifest.duration
        m.loop = manifest.loop
        m.processing_status = ProcessingStatus.READY.value
        m.processing_error = None
        meta = m.meta
        meta["processing"] = manifest.processing.model_dump()
        meta["variable_timing"] = manifest.frame_durations_ms is not None
        m.meta = meta

    def _remove_old_revision(self, rel: str) -> None:
        path = from_relative(self.cfg, rel)
        if path is not None and not remove_tree(path):
            log.info("Old revision %s still in use; it will be cleaned at next start", rel)

    def cleanup_orphans(self) -> int:
        """Delete processed revisions / originals no longer referenced (startup)."""
        removed = 0
        with session_scope() as s:
            media = s.scalars(select(Media)).all()
            keep = {m.processed_path for m in media if m.processed_path}
            keep_orig = {m.original_path for m in media if m.original_path}
            ids = {m.id for m in media}
        for media_dir in self.cfg.processed_dir.glob("*"):
            if not media_dir.is_dir():
                continue
            if media_dir.name not in ids:
                removed += remove_tree(media_dir)
                continue
            for rev in media_dir.iterdir():
                if to_relative(self.cfg, rev) not in keep:
                    removed += remove_tree(rev)
        for orig in self.cfg.originals_dir.glob("*"):
            if to_relative(self.cfg, orig) not in keep_orig:
                removed += remove_tree(orig)
        return removed

    # ------------------------------------------------------------------ delete
    def delete(self, media_id: str) -> bool:
        with session_scope() as s:
            m = s.get(Media, media_id)
            if m is None:
                return False
            processed = from_relative(self.cfg, m.processed_path)
            original = from_relative(self.cfg, m.original_path)
            s.delete(m)
        if processed is not None:
            remove_tree(processed.parent)
        remove_tree(original)
        return True

    # ------------------------------------------------------------ bundle I/O
    def bundle_dir(self, m: Media) -> Path | None:
        return from_relative(self.cfg, m.processed_path)

    def load_manifest(self, m: Media) -> tuple[Path, Manifest]:
        bundle = self.bundle_dir(m)
        if bundle is None or m.processing_status != ProcessingStatus.READY.value:
            raise InvalidBundleError("media is not processed yet")
        return bundle, validate_bundle(bundle)

    def first_frame(self, m: Media) -> bytes | None:
        try:
            bundle, manifest = self.load_manifest(m)
        except (InvalidBundleError, PermissionError):
            return None
        with open(bundle / manifest.frames.file, "rb") as fh:
            return fh.read(FRAME_BYTES)

    def export_bundle(self, m: Media) -> bytes:
        bundle, _manifest = self.load_manifest(m)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for name in (MANIFEST_NAME, FRAMES_NAME, THUMB_NAME, PREVIEW_NAME, SOURCE_THUMB_NAME):
                p = bundle / name
                if p.exists():
                    zf.write(p, name)
            zf.writestr("media.json", json.dumps({
                "title": m.title, "media_type": m.media_type, "original_filename": m.original_filename,
                "source_format": m.source_format, "metadata": m.meta,
            }))
        return buf.getvalue()

    def import_bundle(self, data: BinaryIO, title: str | None = None) -> Media:
        """Install a processed bundle produced elsewhere (no conversion on this device)."""
        try:
            zf = zipfile.ZipFile(data)
        except zipfile.BadZipFile as exc:
            raise InvalidBundleError("not a PIXELFRAME bundle (.zip)") from exc
        with zf:
            names = set(zf.namelist())
            unknown = names - BUNDLE_FILES
            if unknown:
                raise InvalidBundleError(f"unexpected files in bundle: {', '.join(sorted(unknown))[:200]}")
            if MANIFEST_NAME not in names or FRAMES_NAME not in names:
                raise InvalidBundleError("bundle is missing manifest.json or frames.rgb")
            total = sum(i.file_size for i in zf.infolist())
            if total > self.cfg.max_upload_bytes:
                raise UploadTooLargeError("bundle is too large")
            info = json.loads(zf.read("media.json")) if "media.json" in names else {}
            media = Media(
                id=new_id("media"),
                title=(title or info.get("title") or "Imported clip")[:200],
                original_filename=sanitize_filename(str(info.get("original_filename") or "bundle.zip")),
                source_format=str(info.get("source_format") or "bundle")[:16],
                media_type=info.get("media_type") if info.get("media_type") in {t.value for t in MediaType} else "animation",
                processing_status=ProcessingStatus.PROCESSING.value,
                metadata_json="{}",
            )
            out_dir = self.cfg.processed_dir / media.id / secrets.token_hex(4)
            out_dir.mkdir(parents=True)
            try:
                for name in names - {"media.json"}:
                    # Names were whitelisted above, so no path traversal is possible.
                    with zf.open(name) as src, open(out_dir / name, "wb") as dst:
                        shutil.copyfileobj(src, dst, CHUNK)
                manifest = validate_bundle(out_dir)
                manifest = manifest.model_copy(update={"id": media.id})
                manifest.save(out_dir)
            except Exception:
                remove_tree(out_dir.parent)
                raise
        meta = info.get("metadata") if isinstance(info.get("metadata"), dict) else {}
        meta["imported"] = True
        media.meta = meta
        self._apply_manifest(media, manifest, out_dir)
        with session_scope() as s:
            s.add(media)
        self.bus.publish("media.updated", {"media_id": media.id})
        return media


__all__ = ["MediaService", "UploadTooLargeError", "UnsupportedMediaError", "InvalidBundleError"]
