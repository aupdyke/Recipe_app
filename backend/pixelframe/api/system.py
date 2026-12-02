"""System, auth and health routes."""

from __future__ import annotations

import os
import shutil
import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select

from .. import __version__
from ..config import platform_summary
from ..context import AppContext
from ..db import session_scope
from ..media.processor import video_allowed
from ..media.video import ffmpeg_available
from ..models import Media, Playlist, ProcessingStatus
from ..schemas import LoginRequest
from ..security import COOKIE_NAME, check_password, request_token
from .deps import get_ctx

router = APIRouter(prefix="/api", tags=["system"])
Ctx = Annotated[AppContext, Depends(get_ctx)]


@router.get("/health")
def health(ctx: Ctx) -> dict[str, Any]:
    return {"status": "ok", "renderer_alive": ctx.playback.engine.alive, "version": __version__}


@router.get("/status")
def status_(ctx: Ctx) -> dict[str, Any]:
    with session_scope() as s:
        media_count = s.scalar(select(func.count()).select_from(Media)) or 0
        ready = s.scalar(select(func.count()).select_from(Media).where(Media.processing_status == ProcessingStatus.READY.value)) or 0
        playlists = s.scalar(select(func.count()).select_from(Playlist)) or 0
    now = ctx.integrations.now
    active = ctx.integrations.active_provider()
    return {
        "playback": ctx.playback.status(),
        "display": ctx.playback.display_status(),
        "library": {"media": media_count, "ready": ready, "playlists": playlists},
        "integration": {"active": active.key if active else None, "now_playing": now.as_dict() if now else None},
        "uptime": round(time.time() - ctx.started_at, 1),
    }


@router.get("/system/info")
def system_info(ctx: Ctx) -> dict[str, Any]:
    cfg = ctx.cfg
    usage = shutil.disk_usage(cfg.data_dir)
    info: dict[str, Any] = {
        "version": __version__,
        "platform": platform_summary(),
        "display_driver": cfg.effective_display_driver.value,
        "processing_role": cfg.effective_processing_role.value,
        "video_processing": video_allowed(cfg) and ffmpeg_available(cfg.ffmpeg_path),
        "ffmpeg_available": ffmpeg_available(cfg.ffmpeg_path),
        "auth_enabled": bool(cfg.access_password),
        "max_upload_mb": cfg.max_upload_mb,
        "data_dir": str(cfg.data_dir),
        "disk": {"total": usage.total, "free": usage.free},
        "uptime": round(time.time() - ctx.started_at, 1),
        "pid": os.getpid(),
    }
    try:
        import resource  # POSIX only

        info["max_rss_kb"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    except ImportError:
        pass
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as fh:
            info["cpu_temp_c"] = int(fh.read().strip()) / 1000
    except OSError:
        pass
    return info


@router.post("/system/restart-playback", status_code=status.HTTP_202_ACCEPTED)
def restart_playback(ctx: Ctx) -> dict[str, Any]:
    ctx.playback.restart()
    return {"accepted": True}


# ------------------------------------------------------------------ auth
@router.get("/auth/status")
def auth_status(ctx: Ctx, request: Request) -> dict[str, Any]:
    enabled = bool(ctx.cfg.access_password)
    return {"auth_enabled": enabled, "authenticated": (not enabled) or ctx.signer.verify(request_token(request))}


@router.post("/auth/login")
def login(body: LoginRequest, ctx: Ctx, request: Request, response: Response) -> dict[str, Any]:
    if not ctx.cfg.access_password:
        return {"authenticated": True, "token": None}
    if not check_password(ctx.cfg.access_password, body.password):
        time.sleep(0.5)  # slow brute force a little
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect password")
    token = ctx.signer.issue()
    response.set_cookie(
        COOKIE_NAME, token, httponly=True, samesite="strict",
        secure=request.url.scheme == "https", max_age=ctx.cfg.session_hours * 3600,
    )
    return {"authenticated": True, "token": token}


@router.post("/auth/logout")
def logout(response: Response) -> dict[str, Any]:
    response.delete_cookie(COOKIE_NAME)
    return {"authenticated": False}
