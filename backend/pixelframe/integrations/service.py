"""Integration service: provider registry, persistence and the now-playing poller.

The poller runs as an asyncio task. Any provider failure is logged and
reported over the WebSocket but never reaches the playback engine, so local
playback continues when the internet (or a provider) is down.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any

import httpx

from ..config import Settings
from ..db import session_scope
from ..events import EventBus
from ..models import Integration, Media
from ..playback.manager import PlaybackManager, get_display_settings
from .artwork import ArtworkCache
from .base import AuthExpiredError, ConnectResult, IntegrationError, IntegrationProvider, NowPlaying
from .lastfm import LastFmProvider
from .manual import ManualProvider
from .spotify import SpotifyProvider
from .tokens import TokenStore

log = logging.getLogger(__name__)

PRIORITY = ("spotify", "lastfm", "manual")


class UnknownProviderError(KeyError):
    pass


class IntegrationService:
    def __init__(
        self,
        cfg: Settings,
        bus: EventBus,
        playback: PlaybackManager,
        secret: str,
        http: httpx.AsyncClient | None = None,
    ) -> None:
        self.cfg = cfg
        self.bus = bus
        self.playback = playback
        self.tokens = TokenStore(cfg.secrets_dir / "tokens.json", secret)
        self.artwork = ArtworkCache(cfg.cache_dir / "artwork", http)
        self.providers: dict[str, IntegrationProvider] = {
            "spotify": SpotifyProvider(cfg.spotify_client_id, cfg.spotify_redirect_uri, self.tokens, http),
            "lastfm": LastFmProvider(cfg.lastfm_api_key, http),
            "manual": ManualProvider(),
        }
        self.now: NowPlaying | None = None
        self.now_artwork: bytes | None = None
        self._last_key: str | None = None
        self._task: asyncio.Task[None] | None = None
        self._errors: dict[str, str | None] = {}
        self._now_file = cfg.cache_dir / "now_playing.json"
        self._wake = asyncio.Event()

    # ------------------------------------------------------------ persistence
    def load(self) -> None:
        with session_scope() as s:
            for key, provider in self.providers.items():
                rec = s.query(Integration).filter_by(provider=key).one_or_none()
                if rec is None:
                    s.add(Integration(provider=key, connected=False, metadata_json="{}"))
                    continue
                self._restore(provider, rec)
                self._errors[key] = rec.last_error
        self._load_cached_now_playing()

    def _restore(self, provider: IntegrationProvider, rec: Integration) -> None:
        if isinstance(provider, SpotifyProvider):
            provider.restore(rec.token_reference if rec.connected else None, rec.account_name)
        elif isinstance(provider, LastFmProvider):
            provider.restore(rec.meta.get("username") if rec.connected else None)
        elif isinstance(provider, ManualProvider):
            provider.restore(rec.meta.get("now_playing") if rec.connected else None)

    def _save(self, key: str, error: str | None = None, synced: bool = False) -> None:
        provider = self.providers[key]
        with session_scope() as s:
            rec = s.query(Integration).filter_by(provider=key).one_or_none()
            if rec is None:
                rec = Integration(provider=key, metadata_json="{}")
                s.add(rec)
            rec.connected = provider.is_connected()
            rec.account_name = provider.account_name()
            rec.last_error = error
            if synced:
                rec.last_sync = datetime.now(timezone.utc)
            meta = rec.meta
            if isinstance(provider, SpotifyProvider):
                rec.token_reference = provider.token_ref
            elif isinstance(provider, LastFmProvider):
                meta["username"] = provider.username
            elif isinstance(provider, ManualProvider):
                meta["now_playing"] = provider.data
            rec.meta = meta
        self._errors[key] = error

    def _load_cached_now_playing(self) -> None:
        """Restore last-known track + artwork so album mode works offline after reboot."""
        try:
            data = json.loads(self._now_file.read_text())
        except (OSError, json.JSONDecodeError):
            return
        try:
            self.now = NowPlaying(**{k: v for k, v in data.items() if k in NowPlaying.__dataclass_fields__})
            self.now.is_playing = False
        except TypeError:
            return
        if self.now.artwork_url:
            self.now_artwork = self.artwork.cached_frame(self.now.artwork_url)
        if self.now_artwork is not None:
            self.playback.live_artwork = self.now_artwork

    # ------------------------------------------------------------------- API
    def get(self, key: str) -> IntegrationProvider:
        try:
            return self.providers[key]
        except KeyError as exc:
            raise UnknownProviderError(key) from exc

    def list(self) -> list[dict[str, Any]]:
        return [self.status(k) for k in self.providers]

    def status(self, key: str) -> dict[str, Any]:
        provider = self.get(key)
        info = provider.info()
        with session_scope() as s:
            rec = s.query(Integration).filter_by(provider=key).one_or_none()
            info["last_sync"] = rec.last_sync.isoformat() if rec and rec.last_sync else None
        info["last_error"] = self._errors.get(key)
        info["active"] = self.active_provider() is provider
        if info["active"] and self.now:
            info["now_playing"] = self.now.as_dict()
        return info

    def active_provider(self) -> IntegrationProvider | None:
        for key in PRIORITY:
            p = self.providers[key]
            if p.is_connected():
                return p
        return None

    async def connect(self, key: str, params: dict[str, Any]) -> ConnectResult:
        provider = self.get(key)
        result = await provider.connect(params)
        if result.connected:
            self._save(key)
            self._last_key = None
            self._wake.set()
            self.bus.publish("integration.updated", self.status(key))
        return result

    async def complete_spotify(self, code: str, state: str) -> str | None:
        provider = self.providers["spotify"]
        assert isinstance(provider, SpotifyProvider)
        return_to = await provider.complete(code, state)
        self._save("spotify")
        self._last_key = None
        self._wake.set()
        self.bus.publish("integration.updated", self.status("spotify"))
        return return_to

    async def disconnect(self, key: str) -> None:
        provider = self.get(key)
        await provider.disconnect()
        self._save(key)
        if self.now and self.now.provider == key:
            self.now = None
            self._last_key = None
        self.bus.publish("integration.updated", self.status(key))

    # ----------------------------------------------------------------- poller
    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._poll_loop(), name="integration-poller")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._task = None

    async def _poll_loop(self) -> None:
        while True:
            interval = self.cfg.integration_poll_seconds
            try:
                await self.poll_once()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - never let the poller die
                log.exception("Integration poll failed")
            mode = self.playback.engine.state.mode
            if mode not in ("album", "vinyl"):
                interval *= 3  # poll less when the result is not on screen
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=interval)
            except asyncio.TimeoutError:
                pass

    async def poll_once(self) -> NowPlaying | None:
        provider = self.active_provider()
        if provider is None:
            return None
        key = provider.key
        try:
            np_ = await provider.now_playing()
        except AuthExpiredError as exc:
            self._save(key, error=str(exc))
            self.bus.publish("integration.updated", self.status(key))
            return None
        except IntegrationError as exc:
            if self._errors.get(key) != str(exc):
                self._save(key, error=str(exc))
                self.bus.publish("integration.updated", self.status(key))
            return None
        if self._errors.get(key):
            self._save(key, error=None, synced=True)
        await self._apply(np_)
        return np_

    async def _apply(self, np_: NowPlaying | None) -> None:
        if np_ is None:
            if self.now and self.now.is_playing:
                self.now.is_playing = False
                self.bus.publish("integration.now_playing", {"now_playing": self.now.as_dict()})
            return
        changed = np_.key != self._last_key
        self.now = np_
        if changed:
            self._last_key = np_.key
            artwork = await self._resolve_artwork(np_)
            if artwork is not None:
                self.now_artwork = artwork
            self._save(np_.provider, synced=True)
            try:
                self._now_file.write_text(json.dumps(np_.as_dict()))
            except OSError:
                pass
            with session_scope() as s:
                auto = get_display_settings(s).auto_album_artwork
            if auto:
                self.playback.update_live_artwork(self.now_artwork, np_.progress_fraction())
            self.bus.publish("integration.now_playing", {"now_playing": np_.as_dict()})
        else:
            # Progress update only (vinyl ring)
            with session_scope() as s:
                auto = get_display_settings(s).auto_album_artwork
            if auto:
                self.playback.update_live_artwork(self.now_artwork, np_.progress_fraction())
            self.bus.publish("integration.now_playing", {"now_playing": np_.as_dict()})

    async def _resolve_artwork(self, np_: NowPlaying) -> bytes | None:
        if np_.artwork_media_id:
            with session_scope() as s:
                m = s.get(Media, np_.artwork_media_id)
                return self.playback.media.first_frame(m) if m else None
        if np_.artwork_url:
            return await self.artwork.get_frame(np_.artwork_url)
        return None
