"""Playlist routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..context import AppContext
from ..db import get_db
from ..models import Media, Playlist, PlaylistItem, new_id
from ..playback.manager import PlaybackError
from ..schemas import PlaylistCreate, PlaylistItemIn, PlaylistItemOut, PlaylistOut, PlaylistUpdate, PlayPlaylistRequest
from .deps import get_ctx
from .media import media_out

router = APIRouter(prefix="/api/playlists", tags=["playlists"])

Ctx = Annotated[AppContext, Depends(get_ctx)]
Db = Annotated[Session, Depends(get_db)]


def playlist_out(pl: Playlist, ctx: AppContext) -> PlaylistOut:
    items = []
    total = 0.0
    for it in sorted(pl.items, key=lambda i: i.position):
        m = it.media
        if m is not None:
            if m.frame_count > 1:
                total += it.duration or m.duration
            else:
                total += it.duration or pl.default_item_duration
        items.append(PlaylistItemOut(
            id=it.id, media_id=it.media_id, position=it.position, duration=it.duration,
            media=media_out(m, ctx) if m else None,
        ))
    return PlaylistOut(
        id=pl.id, name=pl.name, loop=pl.loop, shuffle=pl.shuffle, transition_type=pl.transition_type,
        transition_duration=pl.transition_duration, default_item_duration=pl.default_item_duration,
        created_at=pl.created_at, updated_at=pl.updated_at, items=items, total_duration=round(total, 2),
    )


def _get(db: Session, playlist_id: str) -> Playlist:
    pl = db.get(Playlist, playlist_id)
    if pl is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Playlist not found")
    return pl


def _set_items(db: Session, pl: Playlist, items: list[PlaylistItemIn]) -> None:
    ids = {i.media_id for i in items}
    found = set(db.scalars(select(Media.id).where(Media.id.in_(ids)))) if ids else set()
    missing = ids - found
    if missing:
        raise HTTPException(422, f"Unknown media: {', '.join(sorted(missing))}")
    pl.items.clear()
    db.flush()
    for pos, it in enumerate(items):
        pl.items.append(PlaylistItem(id=new_id("pli"), media_id=it.media_id, position=pos, duration=it.duration))


@router.get("", response_model=list[PlaylistOut])
def list_playlists(ctx: Ctx, db: Db) -> list[PlaylistOut]:
    return [playlist_out(p, ctx) for p in db.scalars(select(Playlist).order_by(Playlist.created_at))]


@router.post("", response_model=PlaylistOut, status_code=status.HTTP_201_CREATED)
def create_playlist(body: PlaylistCreate, ctx: Ctx, db: Db) -> PlaylistOut:
    pl = Playlist(
        id=new_id("pl"), name=body.name.strip(), loop=body.loop, shuffle=body.shuffle,
        transition_type=body.transition_type, transition_duration=body.transition_duration,
        default_item_duration=body.default_item_duration,
    )
    db.add(pl)
    _set_items(db, pl, body.items)
    db.commit()
    db.refresh(pl)
    ctx.bus.publish("playlist.updated", {"playlist_id": pl.id})
    return playlist_out(pl, ctx)


@router.get("/{playlist_id}", response_model=PlaylistOut)
def get_playlist(playlist_id: str, ctx: Ctx, db: Db) -> PlaylistOut:
    return playlist_out(_get(db, playlist_id), ctx)


@router.put("/{playlist_id}", response_model=PlaylistOut)
def update_playlist(playlist_id: str, body: PlaylistUpdate, ctx: Ctx, db: Db) -> PlaylistOut:
    pl = _get(db, playlist_id)
    fields = body.model_dump(exclude_unset=True, exclude={"items"})
    for key, value in fields.items():
        if key == "name" and value is not None:
            value = value.strip()
        setattr(pl, key, value)
    if body.items is not None:
        _set_items(db, pl, body.items)
    db.commit()
    db.refresh(pl)
    ctx.bus.publish("playlist.updated", {"playlist_id": pl.id})
    return playlist_out(pl, ctx)


@router.delete("/{playlist_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_playlist(playlist_id: str, ctx: Ctx, db: Db) -> Response:
    pl = _get(db, playlist_id)
    db.delete(pl)
    db.commit()
    plan = ctx.playback.engine.plan
    if plan is not None and plan.playlist_id == playlist_id:
        ctx.playback.stop()
    ctx.bus.publish("playlist.deleted", {"playlist_id": playlist_id})
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{playlist_id}/play", status_code=status.HTTP_202_ACCEPTED)
def play_playlist(playlist_id: str, ctx: Ctx, db: Db, body: PlayPlaylistRequest | None = None) -> dict:
    _get(db, playlist_id)
    db.close()
    try:
        ctx.playback.play_playlist(playlist_id, body.start_index if body else 0)
    except PlaybackError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return {"accepted": True, "playlist_id": playlist_id}
