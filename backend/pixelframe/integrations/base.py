"""Provider-independent music integration interface.

The playback engine never imports a provider. Providers only produce
:class:`NowPlaying` snapshots; :mod:`pixelframe.integrations.service` turns
them into artwork frames for album / vinyl modes. Adding a service means
implementing :class:`IntegrationProvider` and registering it.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import Any, Literal


class IntegrationError(RuntimeError):
    """Recoverable provider failure (network, expired auth, rate limits)."""


class NotConfiguredError(IntegrationError):
    pass


class AuthExpiredError(IntegrationError):
    pass


@dataclass
class NowPlaying:
    provider: str
    is_playing: bool
    track: str | None = None
    artist: str | None = None
    album: str | None = None
    artwork_url: str | None = None
    artwork_media_id: str | None = None  # local artwork (manual provider)
    track_id: str | None = None
    progress_ms: int | None = None
    duration_ms: int | None = None
    fetched_at: float = field(default_factory=time.time)

    @property
    def key(self) -> str:
        return self.track_id or f"{self.track}|{self.artist}|{self.album}|{self.artwork_url}|{self.artwork_media_id}"

    def progress_fraction(self, now: float | None = None) -> float | None:
        if not self.duration_ms or self.progress_ms is None:
            return None
        elapsed = ((now or time.time()) - self.fetched_at) * 1000 if self.is_playing else 0
        return max(0.0, min(1.0, (self.progress_ms + elapsed) / self.duration_ms))

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["progress"] = self.progress_fraction()
        return d


@dataclass
class ConnectResult:
    connected: bool
    authorize_url: str | None = None
    account_name: str | None = None
    message: str | None = None


class IntegrationProvider(ABC):
    key: str
    name: str
    description: str
    auth_type: Literal["oauth", "api_key", "manual"]
    capabilities: tuple[str, ...] = ("now_playing", "artwork")

    @abstractmethod
    def configured(self) -> bool:
        """Whether the server has the credentials needed to offer this provider."""

    def setup_hint(self) -> str | None:
        return None

    @abstractmethod
    async def connect(self, params: dict[str, Any]) -> ConnectResult:
        """Start or complete connecting an account."""

    @abstractmethod
    async def disconnect(self) -> None: ...

    @abstractmethod
    async def now_playing(self) -> NowPlaying | None:
        """Current track, or None when nothing is playing."""

    @abstractmethod
    def is_connected(self) -> bool: ...

    def account_name(self) -> str | None:
        return None

    def info(self) -> dict[str, Any]:
        return {
            "provider": self.key,
            "name": self.name,
            "description": self.description,
            "auth_type": self.auth_type,
            "capabilities": list(self.capabilities),
            "configured": self.configured(),
            "connected": self.is_connected(),
            "account_name": self.account_name(),
            "setup_hint": None if self.configured() else self.setup_hint(),
        }
