"""Pydantic request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .media.formats import ProcessingSettings
from .models import DisplayMode, MediaType, TransitionType

ModeLiteral = Literal["album", "vinyl", "clip", "playlist", "off"]
TransitionLiteral = Literal["none", "fade", "slide", "wipe"]


class MediaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    original_filename: str
    source_format: str
    media_type: str
    width: int
    height: int
    fps: float
    frame_count: int
    duration: float
    loop: bool
    created_at: datetime
    updated_at: datetime
    processing_status: str
    processing_error: str | None
    metadata: dict[str, Any] = Field(default_factory=dict)
    thumbnail_url: str | None = None
    preview_url: str | None = None
    source_thumbnail_url: str | None = None
    has_original: bool = True


class MediaUpdate(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=200)
    media_type: Literal["album_art", "image", "animation", "video"] | None = None
    loop: bool | None = None
    artist: str | None = Field(None, max_length=200)
    album: str | None = Field(None, max_length=200)
    tags: list[str] | None = Field(None, max_length=20)


class ProcessRequest(ProcessingSettings):
    pass


class PlaylistItemIn(BaseModel):
    media_id: str
    duration: float | None = Field(None, gt=0, le=3600)


class PlaylistItemOut(BaseModel):
    id: str
    media_id: str
    position: int
    duration: float | None
    media: MediaOut | None = None


class PlaylistCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    loop: bool = True
    shuffle: bool = False
    transition_type: TransitionLiteral | None = None
    transition_duration: float | None = Field(None, ge=0, le=5)
    default_item_duration: float = Field(10.0, gt=0, le=3600)
    items: list[PlaylistItemIn] = Field(default_factory=list)


class PlaylistUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    loop: bool | None = None
    shuffle: bool | None = None
    transition_type: TransitionLiteral | None = None
    transition_duration: float | None = Field(None, ge=0, le=5)
    default_item_duration: float | None = Field(None, gt=0, le=3600)
    items: list[PlaylistItemIn] | None = None  # full ordered replacement


class PlaylistOut(BaseModel):
    id: str
    name: str
    loop: bool
    shuffle: bool
    transition_type: str | None
    transition_duration: float | None
    default_item_duration: float
    created_at: datetime
    updated_at: datetime
    items: list[PlaylistItemOut]
    total_duration: float


class PlayPlaylistRequest(BaseModel):
    start_index: int = Field(0, ge=0)


class PlayRequest(BaseModel):
    media_id: str | None = None
    playlist_id: str | None = None
    mode: ModeLiteral | None = None


class DisplaySettingsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    brightness: int
    default_mode: str
    animation_speed: float
    default_playlist: str | None
    transition_type: str
    transition_duration: float
    rotation: int
    vinyl_rpm: float
    vinyl_show_progress: bool
    auto_album_artwork: bool
    album_media_id: str | None
    vinyl_label_media_id: str | None


class DisplaySettingsUpdate(BaseModel):
    brightness: int | None = Field(None, ge=0, le=100)
    default_mode: Literal["last", "album", "vinyl", "clip", "playlist", "off"] | None = None
    animation_speed: float | None = Field(None, ge=0.1, le=4.0)
    default_playlist: str | None = None
    transition_type: TransitionLiteral | None = None
    transition_duration: float | None = Field(None, ge=0, le=5)
    rotation: Literal[0, 90, 180, 270] | None = None
    vinyl_rpm: float | None = Field(None, ge=5, le=120)
    vinyl_show_progress: bool | None = None
    auto_album_artwork: bool | None = None


class BrightnessRequest(BaseModel):
    brightness: int = Field(..., ge=0, le=100)


class ModeRequest(BaseModel):
    mode: ModeLiteral
    media_id: str | None = None


class LoginRequest(BaseModel):
    password: str = Field(..., max_length=200)


class ConnectRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    return_to: str | None = None
    redirect_url: str | None = None
    username: str | None = None
    track: str | None = None
    artist: str | None = None
    album: str | None = None
    media_id: str | None = None


_ = (DisplayMode, MediaType, TransitionType)
