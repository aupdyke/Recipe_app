"""SQLAlchemy ORM models."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class MediaType(str, Enum):
    ALBUM_ART = "album_art"
    IMAGE = "image"
    ANIMATION = "animation"
    VIDEO = "video"


class ProcessingStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    READY = "ready"
    ERROR = "error"


class DisplayMode(str, Enum):
    ALBUM = "album"
    VINYL = "vinyl"
    CLIP = "clip"
    PLAYLIST = "playlist"
    OFF = "off"


class TransitionType(str, Enum):
    NONE = "none"
    FADE = "fade"
    SLIDE = "slide"
    WIPE = "wipe"


class JsonMixin:
    metadata_json: Mapped[str]

    @property
    def meta(self) -> dict[str, Any]:
        try:
            return json.loads(self.metadata_json or "{}")
        except json.JSONDecodeError:
            return {}

    @meta.setter
    def meta(self, value: dict[str, Any]) -> None:
        self.metadata_json = json.dumps(value)


class Media(JsonMixin, Base):
    __tablename__ = "media"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("media"))
    title: Mapped[str] = mapped_column(String(200))
    original_filename: Mapped[str] = mapped_column(String(255))
    original_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    source_format: Mapped[str] = mapped_column(String(16))
    media_type: Mapped[str] = mapped_column(String(16), index=True)
    processed_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    thumbnail_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    width: Mapped[int] = mapped_column(Integer, default=64)
    height: Mapped[int] = mapped_column(Integer, default=64)
    fps: Mapped[float] = mapped_column(Float, default=0.0)
    frame_count: Mapped[int] = mapped_column(Integer, default=0)
    duration: Mapped[float] = mapped_column(Float, default=0.0)
    loop: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    processing_status: Mapped[str] = mapped_column(String(16), default=ProcessingStatus.PENDING.value)
    processing_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")


class Playlist(Base):
    __tablename__ = "playlists"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("pl"))
    name: Mapped[str] = mapped_column(String(120))
    loop: Mapped[bool] = mapped_column(Boolean, default=True)
    shuffle: Mapped[bool] = mapped_column(Boolean, default=False)
    transition_type: Mapped[str | None] = mapped_column(String(16), nullable=True)  # None => display default
    transition_duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    default_item_duration: Mapped[float] = mapped_column(Float, default=10.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    items: Mapped[list[PlaylistItem]] = relationship(
        back_populates="playlist",
        cascade="all, delete-orphan",
        order_by="PlaylistItem.position",
    )


class PlaylistItem(Base):
    __tablename__ = "playlist_items"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("pli"))
    playlist_id: Mapped[str] = mapped_column(ForeignKey("playlists.id", ondelete="CASCADE"), index=True)
    media_id: Mapped[str] = mapped_column(ForeignKey("media.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    # Seconds to show a static image, or the minimum time for an animation
    # (animations repeat until the duration elapses). None => playlist default.
    duration: Mapped[float | None] = mapped_column(Float, nullable=True)

    playlist: Mapped[Playlist] = relationship(back_populates="items")
    media: Mapped[Media] = relationship()


class DisplaySettings(Base):
    """Singleton row (id=1) holding display configuration."""

    __tablename__ = "display_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    brightness: Mapped[int] = mapped_column(Integer, default=60)
    default_mode: Mapped[str] = mapped_column(String(16), default="last")
    animation_speed: Mapped[float] = mapped_column(Float, default=1.0)
    default_playlist: Mapped[str | None] = mapped_column(String(32), nullable=True)
    transition_type: Mapped[str] = mapped_column(String(16), default=TransitionType.FADE.value)
    transition_duration: Mapped[float] = mapped_column(Float, default=0.6)
    rotation: Mapped[int] = mapped_column(Integer, default=0)
    vinyl_rpm: Mapped[float] = mapped_column(Float, default=33.3)
    vinyl_show_progress: Mapped[bool] = mapped_column(Boolean, default=True)
    auto_album_artwork: Mapped[bool] = mapped_column(Boolean, default=True)
    album_media_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    vinyl_label_media_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_state_json: Mapped[str] = mapped_column(Text, default="{}")


class Integration(JsonMixin, Base):
    __tablename__ = "integrations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("int"))
    provider: Mapped[str] = mapped_column(String(32), unique=True)
    connected: Mapped[bool] = mapped_column(Boolean, default=False)
    # Opaque key into the encrypted token store – never the token itself.
    token_reference: Mapped[str | None] = mapped_column(String(64), nullable=True)
    account_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    last_sync: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
