"""Application container wiring the long-lived services together."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from .config import Settings
from .display.factory import DisplaySelection
from .events import EventBus, FrameTap
from .integrations.service import IntegrationService
from .media.service import MediaService
from .playback.manager import PlaybackManager
from .security import SessionSigner


@dataclass
class AppContext:
    cfg: Settings
    bus: EventBus
    tap: FrameTap
    selection: DisplaySelection
    media: MediaService
    playback: PlaybackManager
    integrations: IntegrationService
    signer: SessionSigner
    started_at: float = field(default_factory=time.time)
