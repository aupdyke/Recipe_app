"""Display settings routes."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status

from ..context import AppContext
from ..db import session_scope
from ..models import Playlist
from ..playback.manager import PlaybackError, get_display_settings
from ..schemas import BrightnessRequest, DisplaySettingsOut, DisplaySettingsUpdate, ModeRequest
from .deps import get_ctx

router = APIRouter(prefix="/api/display", tags=["display"])
Ctx = Annotated[AppContext, Depends(get_ctx)]


@router.get("/settings", response_model=DisplaySettingsOut)
def get_settings_(ctx: Ctx) -> DisplaySettingsOut:
    with session_scope() as s:
        return DisplaySettingsOut.model_validate(get_display_settings(s))


@router.put("/settings", response_model=DisplaySettingsOut)
def update_settings(body: DisplaySettingsUpdate, ctx: Ctx) -> DisplaySettingsOut:
    changes = body.model_dump(exclude_unset=True)
    with session_scope() as s:
        if changes.get("default_playlist") and s.get(Playlist, changes["default_playlist"]) is None:
            raise HTTPException(422, "Unknown playlist")
        ds = get_display_settings(s)
        for key, value in changes.items():
            setattr(ds, key, value)
        s.flush()
        out = DisplaySettingsOut.model_validate(ds)
        ctx.playback.apply_settings(ds)
    ctx.bus.publish("display.settings", out.model_dump())
    return out


@router.post("/brightness")
def set_brightness(body: BrightnessRequest, ctx: Ctx) -> dict[str, Any]:
    value = ctx.playback.set_brightness(body.brightness)
    ctx.bus.publish("display.settings", {"brightness": value})
    return {"brightness": value}


@router.post("/mode", status_code=status.HTTP_202_ACCEPTED)
def set_mode(body: ModeRequest, ctx: Ctx) -> dict[str, Any]:
    try:
        ctx.playback.set_mode(body.mode, body.media_id)
    except KeyError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Media or playlist not found") from exc
    except PlaybackError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return {"accepted": True, "mode": body.mode}


@router.get("/frame")
def current_frame(ctx: Ctx):  # type: ignore[no-untyped-def]
    """The frame currently on the display (raw RGB24) – for snapshots/tests."""
    from fastapi import Response

    return Response(ctx.playback.engine.last_frame_bytes(), media_type="application/octet-stream")
