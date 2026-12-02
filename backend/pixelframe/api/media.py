"""Media library routes."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..context import AppContext
from ..db import get_db, session_scope
from ..media.formats import (
    PREVIEW_NAME,
    SOURCE_THUMB_NAME,
    THUMB_NAME,
    InvalidBundleError,
    ProcessingSettings,
)
from ..media.processor import ProcessingError, frames_to_png_strip, render_preview
from ..media.service import UploadTooLargeError
from ..media.storage import UnsupportedMediaError, from_relative
from ..models import Media, MediaType, ProcessingStatus, PlaylistItem
from ..schemas import MediaOut, MediaUpdate
from .deps import get_ctx

router = APIRouter(prefix="/api/media", tags=["media"])

Ctx = Annotated[AppContext, Depends(get_ctx)]
Db = Annotated[Session, Depends(get_db)]


def media_out(m: Media, ctx: AppContext) -> MediaOut:
    ready = m.processing_status == ProcessingStatus.READY.value
    version = int(m.updated_at.timestamp()) if m.updated_at else 0
    computed = {"metadata", "thumbnail_url", "preview_url", "source_thumbnail_url", "has_original"}
    # Built explicitly: ``Media.metadata`` is SQLAlchemy's table registry, not ours.
    out = MediaOut(**{f: getattr(m, f) for f in MediaOut.model_fields if f not in computed}, metadata=m.meta)
    base = f"/api/media/{m.id}"
    if ready:
        out.thumbnail_url = f"{base}/thumbnail?v={version}"
        out.preview_url = f"{base}/preview?v={version}"
        bundle = from_relative(ctx.cfg, m.processed_path)
        if bundle and (bundle / SOURCE_THUMB_NAME).exists():
            out.source_thumbnail_url = f"{base}/source-thumbnail?v={version}"
    original = from_relative(ctx.cfg, m.original_path)
    out.has_original = bool(original and original.exists())
    return out


def _get(db: Session, media_id: str) -> Media:
    m = db.get(Media, media_id)
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Media not found")
    return m


def _check_length(request: Request, ctx: AppContext) -> None:
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > ctx.cfg.max_upload_bytes + 1024 * 1024:
        raise HTTPException(413, f"Upload exceeds {ctx.cfg.max_upload_mb} MB")


@router.get("", response_model=list[MediaOut])
def list_media(
    ctx: Ctx,
    db: Db,
    q: str | None = Query(None, max_length=100),
    type: Literal["album_art", "image", "animation", "video"] | None = None,  # noqa: A002
    status_: str | None = Query(None, alias="status"),
    sort: Literal["newest", "oldest", "title"] = "newest",
) -> list[MediaOut]:
    stmt = select(Media)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Media.title.ilike(like), Media.original_filename.ilike(like), Media.metadata_json.ilike(like)))
    if type:
        stmt = stmt.where(Media.media_type == type)
    if status_:
        stmt = stmt.where(Media.processing_status == status_)
    order = {"newest": Media.created_at.desc(), "oldest": Media.created_at.asc(), "title": Media.title.asc()}[sort]
    return [media_out(m, ctx) for m in db.scalars(stmt.order_by(order))]


@router.post("/upload", response_model=MediaOut, status_code=status.HTTP_202_ACCEPTED)
def upload_media(
    request: Request,
    ctx: Ctx,
    db: Db,
    file: UploadFile = File(...),
    media_type: Literal["album_art", "image", "animation", "video"] | None = Form(None),
    title: str | None = Form(None, max_length=200),
) -> MediaOut:
    _check_length(request, ctx)
    try:
        media = ctx.media.save_upload(file.file, file.filename or "upload", media_type, title)
    except UnsupportedMediaError as exc:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(exc)) from exc
    except UploadTooLargeError as exc:
        raise HTTPException(413, str(exc)) from exc
    return media_out(_get(db, media.id), ctx)


@router.post("/import", response_model=MediaOut, status_code=status.HTTP_201_CREATED)
def import_bundle(request: Request, ctx: Ctx, db: Db, file: UploadFile = File(...), title: str | None = Form(None)) -> MediaOut:
    """Install a pre-processed bundle exported by another PIXELFRAME (e.g. a desktop)."""
    _check_length(request, ctx)
    try:
        media = ctx.media.import_bundle(file.file, title)
    except InvalidBundleError as exc:
        raise HTTPException(422, str(exc)) from exc
    except UploadTooLargeError as exc:
        raise HTTPException(413, str(exc)) from exc
    return media_out(_get(db, media.id), ctx)


@router.get("/{media_id}", response_model=MediaOut)
def get_media(media_id: str, ctx: Ctx, db: Db) -> MediaOut:
    return media_out(_get(db, media_id), ctx)


@router.put("/{media_id}", response_model=MediaOut)
def update_media(media_id: str, body: MediaUpdate, ctx: Ctx, db: Db) -> MediaOut:
    m = _get(db, media_id)
    if body.title is not None:
        m.title = body.title.strip()
    if body.media_type is not None:
        if body.media_type == MediaType.ALBUM_ART.value and m.frame_count > 1:
            raise HTTPException(422, "Album artwork must be a still image")
        m.media_type = body.media_type
    if body.loop is not None:
        m.loop = body.loop
        meta = m.meta
        proc = meta.get("processing") or {}
        proc["loop"] = body.loop
        meta["processing"] = proc
        m.meta = meta
    meta = m.meta
    for key in ("artist", "album", "tags"):
        value = getattr(body, key)
        if value is not None:
            meta[key] = value
    m.meta = meta
    db.commit()
    db.refresh(m)
    ctx.bus.publish("media.updated", {"media_id": m.id})
    return media_out(m, ctx)


@router.delete("/{media_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_media(media_id: str, ctx: Ctx, db: Db) -> Response:
    _get(db, media_id)
    in_playlists = db.scalars(select(PlaylistItem.playlist_id).where(PlaylistItem.media_id == media_id)).all()
    db.close()
    ctx.media.delete(media_id)
    ctx.playback.on_media_deleted(media_id)
    ctx.bus.publish("media.deleted", {"media_id": media_id, "playlists": sorted(set(in_playlists))})
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{media_id}/process", response_model=MediaOut, status_code=status.HTTP_202_ACCEPTED)
def process_media(media_id: str, settings: ProcessingSettings, ctx: Ctx, db: Db) -> MediaOut:
    m = _get(db, media_id)
    original = from_relative(ctx.cfg, m.original_path)
    if original is None or not original.exists():
        raise HTTPException(status.HTTP_409_CONFLICT, "The original file is not on this device (imported bundle); re-process it where it was created")
    if m.processing_status == ProcessingStatus.PROCESSING.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "Media is already being processed")
    db.close()
    ctx.media.schedule(media_id, settings)
    with session_scope() as s:
        return media_out(_get(s, media_id), ctx)


@router.get("/{media_id}/preview")
def get_preview(
    media_id: str,
    ctx: Ctx,
    db: Db,
    format: Literal["apng", "raw"] = "apng",  # noqa: A002
) -> Response:
    """Processed 64×64 output: animated PNG (default) or raw RGB24 frames."""
    m = _get(db, media_id)
    try:
        bundle, manifest = ctx.media.load_manifest(m)
    except InvalidBundleError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    if format == "raw":
        headers = {
            "X-Frame-Count": str(manifest.frame_count),
            "X-Frame-Width": "64",
            "X-Frame-Height": "64",
            "X-Fps": str(manifest.fps),
            "Cache-Control": "private, max-age=3600",
        }
        if manifest.frame_durations_ms:
            headers["X-Frame-Durations"] = ",".join(map(str, manifest.frame_durations_ms))
        return FileResponse(bundle / manifest.frames.file, media_type="application/octet-stream", headers=headers)
    return FileResponse(bundle / PREVIEW_NAME, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


@router.post("/{media_id}/preview")
def live_preview(media_id: str, settings: ProcessingSettings, ctx: Ctx, db: Db, max_frames: int = Query(36, ge=1, le=96)) -> Response:
    """Render the original with unsaved settings (editor). Returns a vertical PNG strip."""
    m = _get(db, media_id)
    original = from_relative(ctx.cfg, m.original_path)
    if original is None or not original.exists():
        raise HTTPException(status.HTTP_409_CONFLICT, "Original not available on this device")
    try:
        rendered = render_preview(original=original, source_format=m.source_format, ps=settings, cfg=ctx.cfg, max_frames=max_frames)
    except ProcessingError as exc:
        raise HTTPException(422, str(exc)) from exc
    return Response(
        frames_to_png_strip(rendered.frames),
        media_type="image/png",
        headers={
            "X-Frame-Count": str(len(rendered.frames)),
            "X-Frame-Durations": ",".join(map(str, rendered.durations_ms)),
            "Cache-Control": "no-store",
        },
    )


@router.get("/{media_id}/thumbnail")
def get_thumbnail(media_id: str, ctx: Ctx, db: Db) -> FileResponse:
    m = _get(db, media_id)
    bundle = from_relative(ctx.cfg, m.processed_path)
    if bundle is None or not (bundle / THUMB_NAME).exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Thumbnail not available")
    return FileResponse(bundle / THUMB_NAME, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/{media_id}/source-thumbnail")
def get_source_thumbnail(media_id: str, ctx: Ctx, db: Db) -> FileResponse:
    m = _get(db, media_id)
    bundle = from_relative(ctx.cfg, m.processed_path)
    if bundle is None or not (bundle / SOURCE_THUMB_NAME).exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Source thumbnail not available")
    return FileResponse(bundle / SOURCE_THUMB_NAME, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/{media_id}/original")
def get_original(media_id: str, ctx: Ctx, db: Db) -> FileResponse:
    """Original still image (used by the editor's crop view). Videos/GIFs return the source thumbnail."""
    m = _get(db, media_id)
    original = from_relative(ctx.cfg, m.original_path)
    if m.source_format in ("jpeg", "png") and original and original.exists():
        return FileResponse(original, media_type=f"image/{m.source_format}")
    return get_source_thumbnail(media_id, ctx, db)


@router.get("/{media_id}/export")
def export_media(media_id: str, ctx: Ctx, db: Db) -> Response:
    m = _get(db, media_id)
    try:
        data = ctx.media.export_bundle(m)
    except InvalidBundleError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    name = "".join(c if c.isalnum() or c in "-_" else "_" for c in m.title)[:60] or m.id
    return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}.pixelframe.zip"'})
