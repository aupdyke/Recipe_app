"""Music integration routes."""

from __future__ import annotations

from typing import Annotated, Any
from urllib.parse import urlencode, urlparse

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse

from ..context import AppContext
from ..integrations.base import IntegrationError, NotConfiguredError
from ..integrations.service import UnknownProviderError
from ..schemas import ConnectRequest
from .deps import get_ctx

router = APIRouter(prefix="/api/integrations", tags=["integrations"])
Ctx = Annotated[AppContext, Depends(get_ctx)]


def _provider_or_404(ctx: AppContext, provider: str) -> None:
    if provider not in ctx.integrations.providers:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown integration '{provider}'")


@router.get("")
def list_integrations(ctx: Ctx) -> dict[str, Any]:
    now = ctx.integrations.now
    return {
        "integrations": ctx.integrations.list(),
        "now_playing": now.as_dict() if now else None,
        "redirect_uri": ctx.cfg.spotify_redirect_uri,
    }


@router.get("/{provider}/status")
def integration_status(provider: str, ctx: Ctx) -> dict[str, Any]:
    _provider_or_404(ctx, provider)
    return ctx.integrations.status(provider)


@router.post("/{provider}/connect")
async def connect(provider: str, body: ConnectRequest, ctx: Ctx, request: Request) -> dict[str, Any]:
    _provider_or_404(ctx, provider)
    params = body.model_dump(exclude_none=True)
    try:
        result = await ctx.integrations.connect(provider, params)
    except NotConfiguredError as exc:
        raise HTTPException(status.HTTP_412_PRECONDITION_FAILED, str(exc)) from exc
    except (IntegrationError, UnknownProviderError) as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    return {
        "connected": result.connected,
        "authorize_url": result.authorize_url,
        "account_name": result.account_name,
        "status": ctx.integrations.status(provider),
    }


@router.post("/{provider}/disconnect")
async def disconnect(provider: str, ctx: Ctx) -> dict[str, Any]:
    _provider_or_404(ctx, provider)
    await ctx.integrations.disconnect(provider)
    return ctx.integrations.status(provider)


@router.post("/refresh")
async def refresh(ctx: Ctx) -> dict[str, Any]:
    np_ = await ctx.integrations.poll_once()
    return {"now_playing": np_.as_dict() if np_ else None}


def _safe_return(ctx: AppContext, request: Request, return_to: str | None) -> str:
    """Only redirect back to our own dashboard (no open redirects)."""
    if not return_to:
        return "/integrations"
    parsed = urlparse(return_to)
    if not parsed.netloc:
        return return_to if return_to.startswith("/") else "/integrations"
    origin = f"{parsed.scheme}://{parsed.netloc}"
    allowed = set(ctx.cfg.cors_origins) | {f"{request.url.scheme}://{request.url.netloc}"}
    return return_to if origin in allowed else "/integrations"


@router.get("/spotify/callback", include_in_schema=False)
async def spotify_callback(ctx: Ctx, request: Request, code: str | None = None, state: str | None = None, error: str | None = None):  # type: ignore[no-untyped-def]
    if error or not code or not state:
        return HTMLResponse(_page("Spotify was not connected", error or "Missing authorisation code."), status_code=400)
    try:
        return_to = await ctx.integrations.complete_spotify(code, state)
    except IntegrationError as exc:
        return HTMLResponse(_page("Spotify was not connected", str(exc)), status_code=400)
    target = _safe_return(ctx, request, return_to)
    sep = "&" if "?" in target else "?"
    return RedirectResponse(f"{target}{sep}{urlencode({'connected': 'spotify'})}", status_code=303)


def _page(title: str, message: str) -> str:
    from html import escape

    return (
        "<!doctype html><meta name=viewport content='width=device-width'>"
        "<body style='background:#0b0b0c;color:#e7e7e7;font:16px system-ui;padding:40px'>"
        f"<h2 style='font-weight:500'>{escape(title)}</h2><p style='color:#9a9a9a'>{escape(message)}</p>"
        "<p><a style='color:#e7e7e7' href='/integrations'>Back to PIXELFRAME</a></p></body>"
    )
