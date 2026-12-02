"""Spotify integration (Authorization Code + PKCE, read-only).

Verified against Spotify's developer documentation (December 2026):

* ``GET /v1/me/player/currently-playing`` is still available to
  Development-Mode apps after the February 2026 changes. Track objects still
  carry name, artists and album images.
* Development-Mode apps require the *app owner* to have Spotify Premium and
  allow at most 5 users per app.
* Redirect URIs must be HTTPS, except loopback IP literals
  (``http://127.0.0.1:PORT/...``); ``localhost`` is rejected.
* PKCE needs no client secret, so only ``PIXELFRAME_SPOTIFY_CLIENT_ID`` is
  configured — nothing secret ships in the frontend.

Because a phone cannot reach the Pi via 127.0.0.1, the dashboard also
accepts the full redirected URL pasted back by the user (see README).
PIXELFRAME never streams audio; it only reads track metadata and artwork.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
import time
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from .base import (
    AuthExpiredError,
    ConnectResult,
    IntegrationError,
    IntegrationProvider,
    NotConfiguredError,
    NowPlaying,
)
from .tokens import TokenStore

log = logging.getLogger(__name__)

AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
API = "https://api.spotify.com/v1"
SCOPES = "user-read-currently-playing user-read-playback-state"
PENDING_TTL = 600


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


class SpotifyProvider(IntegrationProvider):
    key = "spotify"
    name = "Spotify"
    description = "Shows the artwork of whatever is playing on your Spotify account."
    auth_type = "oauth"

    def __init__(
        self,
        client_id: str | None,
        redirect_uri: str,
        tokens: TokenStore,
        http: httpx.AsyncClient | None = None,
    ) -> None:
        self.client_id = client_id
        self.redirect_uri = redirect_uri
        self.tokens = tokens
        self._http = http
        self.token_ref: str | None = None
        self._account: str | None = None
        self._pending: dict[str, tuple[str, float, str | None]] = {}  # state -> (verifier, created, return_to)
        self._retry_after = 0.0

    # ---- persistence hooks (used by IntegrationService) ----
    def restore(self, token_ref: str | None, account_name: str | None) -> None:
        self.token_ref = token_ref if self.tokens.get(token_ref) else None
        self._account = account_name

    def configured(self) -> bool:
        return bool(self.client_id)

    def setup_hint(self) -> str:
        return (
            "Create an app at developer.spotify.com, add the redirect URI "
            f"{self.redirect_uri}, then set PIXELFRAME_SPOTIFY_CLIENT_ID and restart."
        )

    def is_connected(self) -> bool:
        return self.token_ref is not None

    def account_name(self) -> str | None:
        return self._account if self.is_connected() else None

    def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=10.0)
        return self._http

    # ---- OAuth ----
    def authorize_url(self, return_to: str | None = None) -> str:
        if not self.client_id:
            raise NotConfiguredError(self.setup_hint())
        now = time.time()
        self._pending = {s: v for s, v in self._pending.items() if now - v[1] < PENDING_TTL}
        verifier, challenge = pkce_pair()
        state = secrets.token_urlsafe(24)
        self._pending[state] = (verifier, now, return_to)
        query = {
            "client_id": self.client_id,
            "response_type": "code",
            "redirect_uri": self.redirect_uri,
            "code_challenge_method": "S256",
            "code_challenge": challenge,
            "scope": SCOPES,
            "state": state,
        }
        return f"{AUTH_URL}?{urlencode(query)}"

    async def connect(self, params: dict[str, Any]) -> ConnectResult:
        if not self.client_id:
            raise NotConfiguredError(self.setup_hint())
        redirect_url = params.get("redirect_url")
        if redirect_url:
            q = parse_qs(urlparse(str(redirect_url)).query)
            if "error" in q:
                raise IntegrationError(f"Spotify authorisation was declined: {q['error'][0]}")
            code, state = q.get("code", [None])[0], q.get("state", [None])[0]
            if not code or not state:
                raise IntegrationError("The pasted URL does not contain an authorisation code")
            await self.complete(code, state)
            return ConnectResult(True, account_name=self._account)
        return ConnectResult(False, authorize_url=self.authorize_url(params.get("return_to")))

    async def complete(self, code: str, state: str) -> str | None:
        pending = self._pending.pop(state, None)
        if pending is None or time.time() - pending[1] > PENDING_TTL:
            raise IntegrationError("Authorisation request expired or unknown – please connect again")
        verifier, _, return_to = pending
        resp = await self._client().post(
            TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.redirect_uri,
                "client_id": self.client_id,
                "code_verifier": verifier,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        if resp.status_code != 200:
            raise IntegrationError(f"Spotify token exchange failed ({resp.status_code}): {resp.text[:200]}")
        self._store_tokens(resp.json())
        try:
            me = await self._api_get("/me")
            if me is not None:
                self._account = me.get("display_name") or me.get("id")
        except IntegrationError:
            log.info("Could not read Spotify profile name", exc_info=True)
        return return_to

    def _store_tokens(self, data: dict[str, Any], previous: dict[str, Any] | None = None) -> None:
        payload = {
            "access_token": data["access_token"],
            "refresh_token": data.get("refresh_token") or (previous or {}).get("refresh_token"),
            "expires_at": time.time() + int(data.get("expires_in", 3600)) - 60,
            "scope": data.get("scope"),
        }
        self.token_ref = self.tokens.put(payload, self.token_ref)

    async def _access_token(self) -> str:
        tok = self.tokens.get(self.token_ref)
        if not tok:
            self.token_ref = None
            raise AuthExpiredError("Spotify is not connected")
        if time.time() < tok.get("expires_at", 0):
            return tok["access_token"]
        return await self._refresh(tok)

    async def _refresh(self, tok: dict[str, Any]) -> str:
        if not tok.get("refresh_token"):
            raise AuthExpiredError("Spotify session expired – reconnect")
        resp = await self._client().post(
            TOKEN_URL,
            data={"grant_type": "refresh_token", "refresh_token": tok["refresh_token"], "client_id": self.client_id},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        if resp.status_code in (400, 401):
            self.tokens.delete(self.token_ref)
            self.token_ref = None
            raise AuthExpiredError("Spotify refresh token was revoked – reconnect")
        if resp.status_code != 200:
            raise IntegrationError(f"Spotify token refresh failed ({resp.status_code})")
        self._store_tokens(resp.json(), previous=tok)
        return resp.json()["access_token"]

    async def _api_get(self, path: str, retry: bool = True) -> dict[str, Any] | None:
        if time.time() < self._retry_after:
            raise IntegrationError("Rate limited by Spotify; waiting")
        token = await self._access_token()
        try:
            resp = await self._client().get(f"{API}{path}", headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError as exc:
            raise IntegrationError(f"Spotify unreachable: {exc}") from exc
        if resp.status_code == 204:
            return None
        if resp.status_code == 401 and retry:
            tok = self.tokens.get(self.token_ref) or {}
            tok["expires_at"] = 0
            await self._refresh(tok)
            return await self._api_get(path, retry=False)
        if resp.status_code == 429:
            self._retry_after = time.time() + float(resp.headers.get("Retry-After", "30"))
            raise IntegrationError("Rate limited by Spotify")
        if resp.status_code == 403:
            raise IntegrationError(
                "Spotify refused the request (403). Development-mode apps need the owner to have "
                "Premium and the user to be added under 'User Management'."
            )
        if resp.status_code >= 400:
            raise IntegrationError(f"Spotify API error {resp.status_code}")
        return resp.json()

    async def now_playing(self) -> NowPlaying | None:
        data = await self._api_get("/me/player/currently-playing?additional_types=episode")
        if not data or not data.get("item"):
            return None
        item = data["item"]
        if item.get("type") == "episode":
            images = item.get("images") or (item.get("show") or {}).get("images") or []
            artist = (item.get("show") or {}).get("name")
            album = artist
        else:
            album_obj = item.get("album") or {}
            images = album_obj.get("images") or []
            artist = ", ".join(a.get("name", "") for a in item.get("artists") or []) or None
            album = album_obj.get("name")
        # Prefer the ~300px image: plenty for 64×64, cheaper than 640px.
        images = sorted(images, key=lambda i: abs((i.get("width") or 300) - 300))
        return NowPlaying(
            provider=self.key,
            is_playing=bool(data.get("is_playing")),
            track=item.get("name"),
            artist=artist,
            album=album,
            artwork_url=images[0]["url"] if images else None,
            track_id=item.get("id"),
            progress_ms=data.get("progress_ms"),
            duration_ms=item.get("duration_ms"),
        )

    async def disconnect(self) -> None:
        self.tokens.delete(self.token_ref)
        self.token_ref = None
        self._account = None
