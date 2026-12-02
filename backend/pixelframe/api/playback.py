"""Playback control routes. Every command is queued to the render thread."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status

from ..context import AppContext
from ..playback.manager import PlaybackError
from ..schemas import PlayRequest
from .deps import get_ctx

router = APIRouter(prefix="/api/playback", tags=["playback"])
Ctx = Annotated[AppContext, Depends(get_ctx)]


def _run(fn, *args: Any) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    try:
        fn(*args)
    except KeyError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Not found: {exc.args[0]}") from exc
    except PlaybackError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return {"accepted": True}


@router.get("/status")
def playback_status(ctx: Ctx) -> dict[str, Any]:
    return ctx.playback.status()


@router.post("/play", status_code=status.HTTP_202_ACCEPTED)
def play(ctx: Ctx, body: PlayRequest | None = None) -> dict[str, Any]:
    """Start playback: a media item, a playlist, a mode, or resume what was playing."""
    body = body or PlayRequest()
    if body.media_id:
        return _run(ctx.playback.play_media, body.media_id)
    if body.playlist_id:
        return _run(ctx.playback.play_playlist, body.playlist_id)
    if body.mode:
        return _run(ctx.playback.set_mode, body.mode)
    return _run(ctx.playback.resume)


@router.post("/pause", status_code=status.HTTP_202_ACCEPTED)
def pause(ctx: Ctx) -> dict[str, Any]:
    return _run(ctx.playback.pause)


@router.post("/resume", status_code=status.HTTP_202_ACCEPTED)
def resume(ctx: Ctx) -> dict[str, Any]:
    return _run(ctx.playback.resume)


@router.post("/stop", status_code=status.HTTP_202_ACCEPTED)
def stop(ctx: Ctx) -> dict[str, Any]:
    return _run(ctx.playback.stop)


@router.post("/next", status_code=status.HTTP_202_ACCEPTED)
def next_item(ctx: Ctx) -> dict[str, Any]:
    return _run(ctx.playback.step, 1)


@router.post("/previous", status_code=status.HTTP_202_ACCEPTED)
def previous_item(ctx: Ctx) -> dict[str, Any]:
    return _run(ctx.playback.step, -1)


@router.post("/select/{media_id}", status_code=status.HTTP_202_ACCEPTED)
def select_media(media_id: str, ctx: Ctx) -> dict[str, Any]:
    return _run(ctx.playback.play_media, media_id)
