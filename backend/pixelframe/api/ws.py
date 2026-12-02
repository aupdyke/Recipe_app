"""WebSocket endpoints.

``/ws/events``  – JSON events: playback state, media changes, integration
                  updates, hardware status and processing progress.
``/ws/display`` – binary live mirror of the matrix (12 288-byte RGB frames),
                  throttled to ``PIXELFRAME_MIRROR_FPS``.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..context import AppContext
from ..security import COOKIE_NAME

log = logging.getLogger(__name__)
router = APIRouter()


def _authorised(ws: WebSocket, ctx: AppContext) -> bool:
    if not ctx.cfg.access_password:
        return True
    token = ws.cookies.get(COOKIE_NAME) or ws.query_params.get("token")
    return ctx.signer.verify(token)


@router.websocket("/ws/events")
async def events_ws(ws: WebSocket) -> None:
    ctx: AppContext = ws.app.state.ctx
    if not _authorised(ws, ctx):
        await ws.close(code=4401)
        return
    await ws.accept()
    queue = ctx.bus.subscribe()
    try:
        await ws.send_json({"type": "hello", "data": {"playback": ctx.playback.status()}})
        receiver = asyncio.create_task(_drain(ws))
        while not receiver.done():
            getter = asyncio.create_task(queue.get())
            done, _ = await asyncio.wait({getter, receiver}, timeout=25, return_when=asyncio.FIRST_COMPLETED)
            if getter in done:
                await ws.send_json(getter.result().as_dict())
            else:
                getter.cancel()
                if not done:
                    await ws.send_json({"type": "ping", "data": {}})
        receiver.cancel()
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        ctx.bus.unsubscribe(queue)


async def _drain(ws: WebSocket) -> None:
    """Consume (and ignore) client messages; returns when the client disconnects."""
    with contextlib.suppress(WebSocketDisconnect, RuntimeError):
        while True:
            await ws.receive_text()


@router.websocket("/ws/display")
async def display_ws(ws: WebSocket) -> None:
    ctx: AppContext = ws.app.state.ctx
    if not _authorised(ws, ctx):
        await ws.close(code=4401)
        return
    await ws.accept()
    tap = ctx.tap
    tap.listeners += 1
    interval = 1.0 / max(1.0, ctx.cfg.mirror_fps)
    receiver = asyncio.create_task(_drain(ws))
    try:
        # Send the current frame immediately so the preview is never blank.
        await ws.send_bytes(ctx.playback.engine.last_frame_bytes())
        seq = tap.seq
        while not receiver.done():
            seq, frame = await tap.wait_next(seq, interval, timeout=2.0)
            if receiver.done():
                break
            if frame is not None:
                await ws.send_bytes(frame)
            await asyncio.sleep(interval)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        receiver.cancel()
        tap.listeners = max(0, tap.listeners - 1)
