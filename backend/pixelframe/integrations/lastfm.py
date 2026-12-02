"""Last.fm integration (API key + username, no OAuth).

Last.fm exposes the track a user is scrobbling *right now* together with
album artwork, which makes it a practical fallback for Apple Music, YouTube
Music, Tidal, Plex and others that scrobble – and for Spotify accounts that
cannot be added to a Development-Mode Spotify app. Progress is not
available from Last.fm, so the vinyl progress ring stays hidden.
"""

from __future__ import annotations

from typing import Any

import httpx

from .base import ConnectResult, IntegrationError, IntegrationProvider, NotConfiguredError, NowPlaying

API = "https://ws.audioscrobbler.com/2.0/"
PLACEHOLDER_IMAGE = "2a96cbd8b46e442fc41c2b86b821562f"  # Last.fm "no artwork" star


class LastFmProvider(IntegrationProvider):
    key = "lastfm"
    name = "Last.fm"
    description = "Works with any player that scrobbles to Last.fm (Apple Music, YouTube Music, Plex…)."
    auth_type = "api_key"
    capabilities = ("now_playing", "artwork")

    def __init__(self, api_key: str | None, http: httpx.AsyncClient | None = None) -> None:
        self.api_key = api_key
        self.username: str | None = None
        self._http = http

    def restore(self, username: str | None) -> None:
        self.username = username

    def configured(self) -> bool:
        return bool(self.api_key)

    def setup_hint(self) -> str:
        return "Create an API account at last.fm/api, set PIXELFRAME_LASTFM_API_KEY and restart."

    def is_connected(self) -> bool:
        return bool(self.username) and self.configured()

    def account_name(self) -> str | None:
        return self.username if self.is_connected() else None

    def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=10.0)
        return self._http

    async def _recent(self, username: str) -> dict[str, Any]:
        try:
            resp = await self._client().get(
                API,
                params={"method": "user.getrecenttracks", "user": username, "api_key": self.api_key,
                        "format": "json", "limit": 1},
            )
        except httpx.HTTPError as exc:
            raise IntegrationError(f"Last.fm unreachable: {exc}") from exc
        data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
        if resp.status_code != 200 or "error" in data:
            raise IntegrationError(f"Last.fm error: {data.get('message') or resp.status_code}")
        return data

    async def connect(self, params: dict[str, Any]) -> ConnectResult:
        if not self.configured():
            raise NotConfiguredError(self.setup_hint())
        username = str(params.get("username") or "").strip()
        if not username:
            raise IntegrationError("Enter your Last.fm username")
        await self._recent(username)  # validates the user exists
        self.username = username
        return ConnectResult(True, account_name=username)

    async def disconnect(self) -> None:
        self.username = None

    async def now_playing(self) -> NowPlaying | None:
        if not self.is_connected():
            return None
        data = await self._recent(self.username or "")
        tracks = (data.get("recenttracks") or {}).get("track") or []
        if isinstance(tracks, dict):
            tracks = [tracks]
        if not tracks:
            return None
        t = tracks[0]
        if (t.get("@attr") or {}).get("nowplaying") != "true":
            return None
        images = [i.get("#text") for i in t.get("image") or [] if i.get("#text")]
        art = images[-1] if images else None
        if art and PLACEHOLDER_IMAGE in art:
            art = None
        return NowPlaying(
            provider=self.key,
            is_playing=True,
            track=t.get("name"),
            artist=(t.get("artist") or {}).get("#text"),
            album=(t.get("album") or {}).get("#text"),
            artwork_url=art,
            track_id=t.get("mbid") or None,
        )
