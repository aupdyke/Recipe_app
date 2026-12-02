"""Manual "now playing": metadata typed in the dashboard + local artwork.

Fully offline – useful for record players or when no service is connected.
"""

from __future__ import annotations

from typing import Any

from .base import ConnectResult, IntegrationError, IntegrationProvider, NowPlaying


class ManualProvider(IntegrationProvider):
    key = "manual"
    name = "Manual"
    description = "Type what's on the turntable and pick artwork from your library. Works offline."
    auth_type = "manual"

    def __init__(self) -> None:
        self.data: dict[str, Any] | None = None

    def restore(self, data: dict[str, Any] | None) -> None:
        self.data = data or None

    def configured(self) -> bool:
        return True

    def is_connected(self) -> bool:
        return self.data is not None

    def account_name(self) -> str | None:
        return "Local" if self.data else None

    async def connect(self, params: dict[str, Any]) -> ConnectResult:
        clean = {k: (str(params[k]).strip()[:200] if params.get(k) else None) for k in ("track", "artist", "album")}
        clean["media_id"] = params.get("media_id") or None
        if not any(clean.values()):
            raise IntegrationError("Enter a track, artist, album or choose artwork")
        self.data = clean
        return ConnectResult(True, account_name="Local")

    async def disconnect(self) -> None:
        self.data = None

    async def now_playing(self) -> NowPlaying | None:
        if not self.data:
            return None
        return NowPlaying(
            provider=self.key,
            is_playing=True,
            track=self.data.get("track"),
            artist=self.data.get("artist"),
            album=self.data.get("album"),
            artwork_media_id=self.data.get("media_id"),
        )
