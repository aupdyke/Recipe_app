"""PlaybackManager – translates API intents into engine commands.

The manager resolves database rows into immutable :class:`PlaybackPlan`
objects (paths + manifests) so the render thread never touches the
database, and persists the last state so playback resumes after a reboot.
"""

from __future__ import annotations

import json
import logging
import random
import threading
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Settings
from ..db import session_scope
from ..display.factory import DisplaySelection
from ..events import EventBus, FrameTap
from ..media.formats import InvalidBundleError
from ..media.service import MediaService
from ..models import DisplayMode, DisplaySettings, Media, MediaType, Playlist, ProcessingStatus
from .engine import (
    Configure,
    EngineState,
    Pause,
    Play,
    PlaybackEngine,
    PlaybackPlan,
    PlayItem,
    Resume,
    SetBrightness,
    SetRotation,
    Step,
    Stop,
    UpdateArtwork,
)

log = logging.getLogger(__name__)


class PlaybackError(ValueError):
    pass


def get_display_settings(s: Session) -> DisplaySettings:
    ds = s.get(DisplaySettings, 1)
    if ds is None:
        ds = DisplaySettings(id=1)
        s.add(ds)
        s.flush()
    return ds


class PlaybackManager:
    def __init__(self, cfg: Settings, bus: EventBus, tap: FrameTap, selection: DisplaySelection, media: MediaService) -> None:
        self.cfg = cfg
        self.bus = bus
        self.tap = tap
        self.selection = selection
        self.media = media
        self._persist_key: tuple[Any, ...] | None = None
        self._lock = threading.Lock()
        # Artwork supplied by the active music integration (album / vinyl modes)
        self.live_artwork: bytes | None = None
        self.live_progress: float | None = None

        with session_scope() as s:
            ds = get_display_settings(s)
            brightness, speed = ds.brightness, ds.animation_speed
            transition, tdur = ds.transition_type, ds.transition_duration
            rpm, progress, rotation = ds.vinyl_rpm, ds.vinyl_show_progress, ds.rotation
        self.engine = PlaybackEngine(
            selection.display, tap, self._on_state, self._on_error,
            brightness=brightness, speed=speed, transition=transition, transition_duration=tdur,
            vinyl_rpm=rpm, vinyl_show_progress=progress,
        )
        try:
            selection.display.set_rotation(rotation)
        except ValueError:
            pass

    # ------------------------------------------------------------ lifecycle
    def start(self) -> None:
        self.engine.start()
        self.restore()

    def shutdown(self) -> None:
        self.engine.stop_thread()
        try:
            self.selection.display.shutdown()
        except Exception:  # noqa: BLE001
            log.exception("display shutdown failed")

    def restart(self) -> None:
        """Restart the render thread (Display Settings → Restart playback)."""
        plan = self.engine.plan
        status = self.engine.state.status.value
        self.engine.stop_thread()
        self.engine.start()
        if plan is not None and status != "stopped":
            self.engine.submit(Play(plan))
        self.bus.publish("system.playback_restarted", {})

    def restore(self) -> None:
        with session_scope() as s:
            ds = get_display_settings(s)
            default_mode = ds.default_mode
            default_playlist = ds.default_playlist
            last = json.loads(ds.last_state_json or "{}")
        try:
            if default_mode == "last" and last.get("mode"):
                mode = last["mode"]
                if mode == "playlist" and last.get("playlist_id"):
                    self.play_playlist(last["playlist_id"], last.get("index", 0))
                elif mode == "clip" and last.get("media_id"):
                    self.play_media(last["media_id"])
                elif mode in ("album", "vinyl"):
                    self.set_mode(mode, last.get("artwork_media_id"))
                elif mode == "off":
                    self.set_mode("off")
                else:
                    self._start_default()
            elif default_mode == "playlist" and default_playlist:
                self.play_playlist(default_playlist)
            elif default_mode in ("album", "vinyl", "clip", "off"):
                self.set_mode(default_mode)
            else:
                self._start_default()
        except PlaybackError as exc:
            log.warning("Could not restore playback (%s); starting default", exc)
            self._start_default()

    def _start_default(self) -> None:
        try:
            self.set_mode("album")
        except PlaybackError:
            pass

    # --------------------------------------------------------------- engine cb
    def _on_state(self, state: EngineState) -> None:
        payload = self.status()
        self.bus.publish("playback.state", payload)
        plan = self.engine.plan
        key = (state.mode, state.media_id, state.playlist_id, state.index, state.status.value)
        if key != self._persist_key:
            if key[:2] != (self._persist_key or (None, None))[:2]:
                self.bus.publish("playback.media_changed", {"media_id": state.media_id, "mode": state.mode, "title": state.title})
            self._persist_key = key
            self._persist(state, plan)

    def _persist(self, state: EngineState, plan: PlaybackPlan | None) -> None:
        data = {
            "mode": state.mode,
            "media_id": state.media_id,
            "playlist_id": state.playlist_id,
            "index": state.index,
            "artwork_media_id": plan.artwork_media_id if plan else None,
        }
        try:
            with session_scope() as s:
                get_display_settings(s).last_state_json = json.dumps(data)
        except Exception:  # noqa: BLE001 - persistence must never break playback
            log.exception("Failed to persist playback state")

    def _on_error(self, message: str, media_id: str | None) -> None:
        self.bus.publish("playback.error", {"message": message, "media_id": media_id})

    # ---------------------------------------------------------------- helpers
    def _item(self, m: Media, duration: float | None = None) -> PlayItem:
        if m.processing_status != ProcessingStatus.READY.value:
            raise PlaybackError(f"'{m.title}' is not ready (status: {m.processing_status})")
        try:
            bundle, manifest = self.media.load_manifest(m)
        except (InvalidBundleError, PermissionError) as exc:
            raise PlaybackError(f"'{m.title}' cannot be played: {exc}") from exc
        return PlayItem(m.id, m.title, bundle, manifest, duration)

    def _ready_media(self, s: Session, types: set[str] | None = None) -> list[Media]:
        q = select(Media).where(Media.processing_status == ProcessingStatus.READY.value).order_by(Media.created_at)
        items = list(s.scalars(q))
        return [m for m in items if types is None or m.media_type in types]

    def _artwork_for(self, s: Session, media_id: str | None, fallback_attr: str) -> tuple[bytes | None, str | None]:
        if media_id is None and self.live_artwork is not None:
            return self.live_artwork, None
        ds = get_display_settings(s)
        candidates = [media_id, getattr(ds, fallback_attr)]
        for mid in candidates:
            if mid:
                m = s.get(Media, mid)
                if m is not None:
                    frame = self.media.first_frame(m)
                    if frame is not None:
                        return frame, m.id
        if self.live_artwork is not None:
            return self.live_artwork, None
        for m in self._ready_media(s, {MediaType.ALBUM_ART.value}):
            frame = self.media.first_frame(m)
            if frame is not None:
                return frame, m.id
        return None, None

    # ---------------------------------------------------------------- intents
    def play_media(self, media_id: str) -> None:
        with session_scope() as s:
            m = s.get(Media, media_id)
            if m is None:
                raise KeyError(media_id)
            item = self._item(m)
        self.engine.submit(Play(PlaybackPlan(mode="clip", items=(item,), loop=True)))

    def play_playlist(self, playlist_id: str, start_index: int = 0) -> None:
        with session_scope() as s:
            pl = s.get(Playlist, playlist_id)
            if pl is None:
                raise KeyError(playlist_id)
            items: list[PlayItem] = []
            skipped = 0
            for it in pl.items:
                try:
                    items.append(self._item(it.media, it.duration))
                except PlaybackError:
                    skipped += 1
            if not items:
                raise PlaybackError("Playlist has no playable media")
            if pl.shuffle:
                # Keep the requested start item first, shuffle the rest.
                first = items.pop(min(start_index, len(items) - 1))
                random.shuffle(items)
                items.insert(0, first)
                start_index = 0
            plan = PlaybackPlan(
                mode="playlist", items=tuple(items), start_index=min(start_index, len(items) - 1),
                loop=pl.loop, playlist_id=pl.id, default_duration=pl.default_item_duration,
                transition=pl.transition_type, transition_duration=pl.transition_duration,
            )
        if skipped:
            self.bus.publish("playback.error", {"message": f"{skipped} item(s) skipped (not ready or missing)", "media_id": None})
        self.engine.submit(Play(plan))

    def set_mode(self, mode: str, media_id: str | None = None) -> None:
        try:
            DisplayMode(mode)
        except ValueError as exc:
            raise PlaybackError(f"Unknown mode '{mode}'") from exc
        if mode == "off":
            self.engine.submit(Stop(off=True))
            return
        if mode == "clip":
            with session_scope() as s:
                target = media_id
                if target is None:
                    last = json.loads(get_display_settings(s).last_state_json or "{}")
                    target = last.get("media_id") if last.get("mode") == "clip" else None
                if target is None:
                    ready = self._ready_media(s, {MediaType.ANIMATION.value, MediaType.VIDEO.value}) or self._ready_media(s)
                    if not ready:
                        raise PlaybackError("The library has no playable media yet")
                    target = ready[0].id
            self.play_media(target)
            return
        if mode == "playlist":
            with session_scope() as s:
                ds = get_display_settings(s)
                pid = media_id or ds.default_playlist or json.loads(ds.last_state_json or "{}").get("playlist_id")
                if pid is None:
                    first = s.scalars(select(Playlist).order_by(Playlist.created_at)).first()
                    pid = first.id if first else None
            if pid is None:
                raise PlaybackError("Create a playlist first")
            self.play_playlist(pid)
            return
        with session_scope() as s:
            attr = "album_media_id" if mode == "album" else "vinyl_label_media_id"
            if media_id:
                if s.get(Media, media_id) is None:
                    raise KeyError(media_id)
                setattr(get_display_settings(s), attr, media_id)
            artwork, art_id = self._artwork_for(s, media_id, attr)
        self.engine.submit(Play(PlaybackPlan(mode=mode, artwork=artwork, artwork_media_id=art_id)))

    def pause(self) -> None:
        self.engine.submit(Pause())

    def resume(self) -> None:
        self.engine.submit(Resume())

    def stop(self) -> None:
        self.engine.submit(Stop())

    def step(self, delta: int) -> None:
        plan = self.engine.plan
        if plan is None:
            raise PlaybackError("Nothing is playing")
        if len(plan.items) > 1:
            self.engine.submit(Step(delta))
            return
        with session_scope() as s:
            if plan.mode == "clip":
                pool = self._ready_media(s)
                current = plan.items[0].media_id if plan.items else None
            else:
                pool = self._ready_media(s, {MediaType.ALBUM_ART.value, MediaType.IMAGE.value})
                current = plan.artwork_media_id
            if not pool:
                raise PlaybackError("No other media to switch to")
            ids = [m.id for m in pool]
            idx = ids.index(current) if current in ids else -delta
            target = ids[(idx + delta) % len(ids)]
        if plan.mode == "clip":
            self.play_media(target)
        else:
            self.set_mode(plan.mode, target)

    def set_brightness(self, value: int) -> int:
        value = max(0, min(100, int(value)))
        with session_scope() as s:
            get_display_settings(s).brightness = value
        self.engine.submit(SetBrightness(value))
        return value

    def apply_settings(self, ds: DisplaySettings) -> None:
        self.engine.submit(SetBrightness(ds.brightness))
        self.engine.submit(SetRotation(ds.rotation))
        self.engine.submit(Configure(
            speed=ds.animation_speed, transition=ds.transition_type, transition_duration=ds.transition_duration,
            vinyl_rpm=ds.vinyl_rpm, vinyl_show_progress=ds.vinyl_show_progress,
        ))

    def update_live_artwork(self, artwork: bytes | None, progress: float | None) -> None:
        """Called by the integration service when the track (or progress) changes."""
        self.live_artwork = artwork
        self.live_progress = progress
        plan = self.engine.plan
        if plan is not None and plan.mode in ("album", "vinyl"):
            self.engine.submit(UpdateArtwork(artwork, progress, None))

    # -------------------------------------------------------------- reactions
    def on_media_processed(self, media_id: str) -> None:
        plan = self.engine.plan
        if plan and any(i.media_id == media_id for i in plan.items) and self.engine.state.status.value != "stopped":
            try:
                if plan.mode == "playlist" and plan.playlist_id:
                    self.play_playlist(plan.playlist_id, self.engine.state.index)
                else:
                    self.play_media(media_id)
            except (PlaybackError, KeyError):
                log.exception("reload after processing failed")

    def on_media_deleted(self, media_id: str) -> None:
        plan = self.engine.plan
        if plan is None:
            return
        if any(i.media_id == media_id for i in plan.items):
            if plan.mode == "playlist" and plan.playlist_id and len(plan.items) > 1:
                try:
                    self.play_playlist(plan.playlist_id)
                    return
                except (PlaybackError, KeyError):
                    pass
            self.engine.submit(Stop())
        elif plan.artwork_media_id == media_id:
            self.set_mode(plan.mode)

    # ------------------------------------------------------------------ status
    def status(self) -> dict[str, Any]:
        st = self.engine.state.as_dict()
        plan = self.engine.plan
        st["artwork_media_id"] = plan.artwork_media_id if plan else None
        st["live_artwork"] = bool(plan and plan.mode in ("album", "vinyl") and plan.artwork_media_id is None and self.live_artwork)
        st["display"] = self.display_status()
        return st

    def display_status(self) -> dict[str, Any]:
        sel = self.selection
        info = sel.display.info()
        info.update({
            "hardware_mode": sel.hardware_mode,
            "hardware_connected": sel.hardware_connected,
            "hardware_error": sel.hardware_error,
            "renderer_alive": self.engine.alive,
            "renderer_restarts": self.engine.restarts,
        })
        return info
