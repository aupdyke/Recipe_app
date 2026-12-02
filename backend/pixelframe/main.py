"""FastAPI application factory and lifecycle."""

from __future__ import annotations

import asyncio
import logging
import logging.handlers
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .api import display, integrations, media, playback, playlists, system, ws
from .config import Settings, get_settings
from .context import AppContext
from .db import init_engine, run_migrations
from .display.factory import create_display
from .events import EventBus, FrameTap
from .integrations.service import IntegrationService
from .media.service import MediaService
from .playback.manager import PlaybackManager
from .samples import generate_samples
from .security import SecurityMiddleware, SessionSigner, load_secret

log = logging.getLogger("pixelframe")


def configure_logging(cfg: Settings) -> None:
    root = logging.getLogger()
    if any(getattr(h, "_pixelframe", False) for h in root.handlers):
        return
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    console._pixelframe = True  # type: ignore[attr-defined]
    root.addHandler(console)
    try:
        cfg.logs_dir.mkdir(parents=True, exist_ok=True)
        # Small rotating log – SD cards on the Pi should not fill up.
        fh = logging.handlers.RotatingFileHandler(cfg.logs_dir / "pixelframe.log", maxBytes=1_000_000, backupCount=3)
        fh.setFormatter(fmt)
        fh._pixelframe = True  # type: ignore[attr-defined]
        root.addHandler(fh)
    except OSError:
        pass
    root.setLevel(cfg.log_level.upper())


def build_context(cfg: Settings) -> AppContext:
    # The display is created first: on the Pi, rpi-rgb-led-matrix needs root to
    # initialise and then drops to PIXELFRAME_MATRIX_DROP_PRIVILEGES_USER, so all
    # data files below are created by the unprivileged user.
    selection = create_display(cfg)
    cfg.ensure_directories()
    engine = init_engine(cfg.resolved_database_url)
    run_migrations(engine)
    secret = load_secret(cfg)
    bus = EventBus()
    tap = FrameTap()
    media_service = MediaService(cfg, bus)
    playback_manager = PlaybackManager(cfg, bus, tap, selection, media_service)
    media_service.on_processed = playback_manager.on_media_processed
    integration_service = IntegrationService(cfg, bus, playback_manager, secret)
    signer = SessionSigner(secret, cfg.access_password, cfg.session_hours)
    return AppContext(cfg, bus, tap, selection, media_service, playback_manager, integration_service, signer)


def create_app(cfg: Settings | None = None) -> FastAPI:
    cfg = cfg or get_settings()
    configure_logging(cfg)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        ctx: AppContext = app.state.ctx
        loop = asyncio.get_running_loop()
        ctx.bus.bind_loop(loop)
        removed = ctx.media.cleanup_orphans()
        if removed:
            log.info("Removed %d orphaned media files", removed)
        ctx.integrations.load()
        if cfg.generate_samples:
            created = await asyncio.to_thread(generate_samples, cfg, ctx.media)
            for media_id in created:
                await asyncio.to_thread(ctx.media.wait, media_id, 120)
        ctx.playback.start()
        ctx.integrations.start()
        if not cfg.access_password:
            log.warning("No PIXELFRAME_ACCESS_PASSWORD set - dashboard is open to the local network")
        log.info("PIXELFRAME %s ready (display=%s)", __version__, ctx.selection.display.name)
        try:
            yield
        finally:
            log.info("Shutting down")
            await ctx.integrations.stop()
            ctx.playback.shutdown()
            ctx.media.shutdown()

    app = FastAPI(
        title="PIXELFRAME",
        version=__version__,
        description="Programmable 64×64 RGB LED art & music display",
        lifespan=lifespan,
    )
    app.state.ctx = build_context(cfg)

    app.add_middleware(SecurityMiddleware, cfg=cfg, signer=app.state.ctx.signer)
    if cfg.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cfg.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    for module in (system, media, playlists, playback, display, integrations):
        app.include_router(module.router)
    app.include_router(ws.router)

    @app.exception_handler(PermissionError)
    async def _perm(_request: Request, exc: PermissionError) -> JSONResponse:
        return JSONResponse({"detail": "Forbidden path"}, status_code=403)

    _mount_frontend(app, cfg.frontend_dist)
    return app


def _mount_frontend(app: FastAPI, dist: Path) -> None:
    """Serve the compiled React app (production / Raspberry Pi)."""
    index = dist / "index.html"
    if not index.exists():
        @app.get("/", include_in_schema=False)
        def _no_frontend() -> JSONResponse:
            return JSONResponse({
                "name": "PIXELFRAME API",
                "docs": "/docs",
                "hint": "Frontend not built. Run `npm run build` in frontend/ or use the Vite dev server on :5173.",
            })
        return

    if (dist / "assets").exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")
    dist_resolved = dist.resolve()

    @app.get("/{path:path}", include_in_schema=False)
    def _spa(path: str) -> FileResponse:
        if path.startswith(("api/", "ws/")):
            return JSONResponse({"detail": "Not Found"}, status_code=404)  # type: ignore[return-value]
        candidate = (dist / path).resolve()
        if path and candidate.is_file() and dist_resolved in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
