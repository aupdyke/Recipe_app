"""The render thread – the single owner of the physical display.

API handlers never touch the display. They enqueue :class:`Command` objects;
the render thread drains the queue between frames, so commands can never
race the renderer. Failures in a media item are contained: the item is
skipped (playlists) or replaced with an error frame, and the thread itself
restarts its loop rather than dying.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from enum import Enum
from pathlib import Path
from typing import Any

import numpy as np

from ..display.base import Display
from ..events import FrameTap
from ..media.formats import FRAME_BYTES, Manifest
from .sources import (
    AnimationSource,
    FrameSource,
    SourceError,
    StaticSource,
    VinylSource,
    black_frame,
    error_frame,
    frame_to_array,
    idle_frame,
)
from .transitions import TransitionCompositor

log = logging.getLogger(__name__)

TRANSITION_FPS = 30.0


class PlaybackStatus(str, Enum):
    PLAYING = "playing"
    PAUSED = "paused"
    STOPPED = "stopped"


@dataclass(frozen=True)
class PlayItem:
    media_id: str
    title: str
    bundle_dir: Path
    manifest: Manifest
    duration: float | None = None  # seconds; None => static default / one pass


@dataclass(frozen=True)
class PlaybackPlan:
    mode: str  # album | vinyl | clip | playlist
    items: tuple[PlayItem, ...] = ()
    start_index: int = 0
    loop: bool = True
    playlist_id: str | None = None
    default_duration: float = 10.0
    transition: str | None = None  # None => engine default
    transition_duration: float | None = None
    artwork: bytes | None = None  # album / vinyl label (64×64 RGB)
    artwork_media_id: str | None = None


# ----------------------------- commands -----------------------------------


@dataclass(frozen=True)
class Command:
    pass


@dataclass(frozen=True)
class Play(Command):
    plan: PlaybackPlan


@dataclass(frozen=True)
class Pause(Command):
    pass


@dataclass(frozen=True)
class Resume(Command):
    pass


@dataclass(frozen=True)
class Stop(Command):
    off: bool = False  # also leave the current mode (display "off")


@dataclass(frozen=True)
class Step(Command):
    delta: int  # +1 next, -1 previous


@dataclass(frozen=True)
class SetBrightness(Command):
    value: int


@dataclass(frozen=True)
class SetRotation(Command):
    degrees: int


@dataclass(frozen=True)
class Configure(Command):
    speed: float | None = None
    transition: str | None = None
    transition_duration: float | None = None
    vinyl_rpm: float | None = None
    vinyl_show_progress: bool | None = None


@dataclass(frozen=True)
class UpdateArtwork(Command):
    """New album artwork / now-playing progress for album & vinyl modes."""

    artwork: bytes | None
    progress: float | None = None
    media_id: str | None = None


@dataclass(frozen=True)
class Shutdown(Command):
    pass


@dataclass(frozen=True)
class _Call(Command):
    fn: Callable[[], Any]
    done: threading.Event = field(default_factory=threading.Event)


# ----------------------------- engine -------------------------------------


@dataclass
class EngineState:
    status: PlaybackStatus = PlaybackStatus.STOPPED
    mode: str = "off"
    media_id: str | None = None
    title: str | None = None
    playlist_id: str | None = None
    index: int = 0
    item_count: int = 0
    brightness: int = 60
    speed: float = 1.0
    error: str | None = None
    frames_rendered: int = 0
    fps: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "mode": self.mode,
            "media_id": self.media_id,
            "title": self.title,
            "playlist_id": self.playlist_id,
            "index": self.index,
            "item_count": self.item_count,
            "brightness": self.brightness,
            "speed": self.speed,
            "error": self.error,
            "fps": round(self.fps, 1),
        }


class PlaybackEngine:
    def __init__(
        self,
        display: Display,
        tap: FrameTap | None = None,
        on_state: Callable[[EngineState], None] | None = None,
        on_error: Callable[[str, str | None], None] | None = None,
        *,
        brightness: int = 60,
        speed: float = 1.0,
        transition: str = "fade",
        transition_duration: float = 0.6,
        vinyl_rpm: float = 33.3,
        vinyl_show_progress: bool = True,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.display = display
        self.tap = tap
        self._on_state = on_state or (lambda s: None)
        self._on_error = on_error or (lambda msg, media_id: None)
        self._queue: queue.Queue[Command] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._clock = clock

        self.state = EngineState(brightness=brightness, speed=speed)
        self._transition = transition
        self._transition_duration = transition_duration
        self._vinyl_rpm = vinyl_rpm
        self._vinyl_show_progress = vinyl_show_progress

        self._plan: PlaybackPlan | None = None
        self._source: FrameSource | None = None
        self._item_started = 0.0
        self._last_frame = np.zeros((64, 64, 3), dtype=np.uint8)
        self._compositor = TransitionCompositor()
        self._trans_from: np.ndarray | None = None
        self._trans_start = 0.0
        self._trans_kind = "none"
        self._trans_len = 0.0
        self._bad_items: set[int] = set()
        self._running = False
        self._fps_window: list[float] = []
        self.restarts = 0

    # ---------------- public, thread-safe ----------------
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._running = True
        self.display.set_brightness(self.state.brightness)
        self._thread = threading.Thread(target=self._run, name="pixelframe-render", daemon=True)
        self._thread.start()

    def submit(self, cmd: Command) -> None:
        self._queue.put(cmd)

    def call(self, fn: Callable[[], Any], timeout: float = 2.0) -> bool:
        """Run ``fn`` on the render thread and wait for it (used by tests/restart)."""
        cmd = _Call(fn)
        self._queue.put(cmd)
        return cmd.done.wait(timeout)

    def stop_thread(self, timeout: float = 3.0) -> None:
        if not self._thread:
            return
        self._queue.put(Shutdown())
        self._thread.join(timeout)
        self._thread = None

    @property
    def alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    @property
    def plan(self) -> PlaybackPlan | None:
        return self._plan

    # ---------------- render thread ----------------
    def _run(self) -> None:
        while self._running:
            try:
                self._loop()
            except Exception as exc:  # noqa: BLE001 - keep the renderer alive
                self.restarts += 1
                log.exception("Render loop crashed; recovering")
                self.state.error = f"renderer recovered from: {exc}"
                self._close_source()
                self._show(error_frame())
                self._emit()
                time.sleep(0.5)
        self._close_source()
        try:
            self.display.clear()
        except Exception:  # noqa: BLE001
            log.debug("display clear failed during shutdown", exc_info=True)

    def _loop(self) -> None:
        deadline = self._clock()
        while self._running:
            timeout = max(0.0, deadline - self._clock())
            if self.state.status is not PlaybackStatus.PLAYING or self._source is None:
                timeout = 0.5
            try:
                cmd = self._queue.get(timeout=timeout)
                self._handle(cmd)
                # Drain any further queued commands before rendering.
                while True:
                    try:
                        self._handle(self._queue.get_nowait())
                    except queue.Empty:
                        break
                if self._clock() < deadline and self._trans_from is None:
                    continue  # still inside the current frame's hold time
            except queue.Empty:
                pass

            if not self._running:
                return
            if self.state.status is not PlaybackStatus.PLAYING or self._source is None:
                deadline = self._clock()
                continue

            hold = self._render_one()
            now = self._clock()
            deadline = deadline + hold if deadline + hold > now - 0.25 else now + hold
            if self._trans_from is not None:
                deadline = min(deadline, now + 1.0 / TRANSITION_FPS)

    def _render_one(self) -> float:
        assert self._source is not None
        try:
            frame, hold = self._source.advance(self.state.speed)
        except (SourceError, OSError, ValueError) as exc:
            self._item_failed(str(exc))
            return 0.05
        arr = frame_to_array(frame)
        if self._trans_from is not None:
            p = (self._clock() - self._trans_start) / self._trans_len if self._trans_len > 0 else 1.0
            if p >= 1.0:
                self._trans_from = None
            else:
                arr = self._compositor.compose(self._trans_kind, self._trans_from, arr, p)
        self._show(arr)
        self._tick_fps()
        self._check_item_end()
        return hold

    def _show(self, frame: bytes | bytearray | memoryview | np.ndarray) -> None:
        if isinstance(frame, np.ndarray):
            self._last_frame[:] = frame
        else:
            self._last_frame[:] = frame_to_array(frame)
        data = memoryview(self._last_frame).cast("B")
        self.display.display_frame(data)
        if self.tap is not None and self.tap.active:
            self.tap.push(data)
        self.state.frames_rendered += 1

    def _tick_fps(self) -> None:
        now = self._clock()
        w = self._fps_window
        w.append(now)
        while w and now - w[0] > 2.0:
            w.pop(0)
        if len(w) > 1:
            self.state.fps = (len(w) - 1) / (w[-1] - w[0]) if w[-1] > w[0] else 0.0

    # ---------------- commands ----------------
    def _handle(self, cmd: Command) -> None:
        if isinstance(cmd, Play):
            self._start_plan(cmd.plan)
        elif isinstance(cmd, Pause):
            if self.state.status is PlaybackStatus.PLAYING:
                self.state.status = PlaybackStatus.PAUSED
                self._emit()
        elif isinstance(cmd, Resume):
            if self.state.status is PlaybackStatus.PAUSED:
                self.state.status = PlaybackStatus.PLAYING
                self._emit()
            elif self.state.status is PlaybackStatus.STOPPED and self._plan is not None:
                self._start_plan(self._plan)
        elif isinstance(cmd, Stop):
            self._close_source()
            self.state.status = PlaybackStatus.STOPPED
            if cmd.off:
                self._plan = None
                self.state.mode = "off"
                self.state.media_id = None
                self.state.title = None
                self.state.playlist_id = None
                self.state.item_count = 0
            self._begin_transition()
            self._show(black_frame())
            self._trans_from = None
            self._emit()
        elif isinstance(cmd, Step):
            self._step(cmd.delta)
        elif isinstance(cmd, SetBrightness):
            self.state.brightness = max(0, min(100, cmd.value))
            self.display.set_brightness(self.state.brightness)
            self._emit()
        elif isinstance(cmd, SetRotation):
            self.display.set_rotation(cmd.degrees)
            self.display.display_frame(memoryview(self._last_frame).cast("B"))
        elif isinstance(cmd, Configure):
            if cmd.speed is not None:
                self.state.speed = max(0.1, min(4.0, cmd.speed))
            if cmd.transition is not None:
                self._transition = cmd.transition
            if cmd.transition_duration is not None:
                self._transition_duration = max(0.0, cmd.transition_duration)
            if cmd.vinyl_rpm is not None:
                self._vinyl_rpm = cmd.vinyl_rpm
                if isinstance(self._source, VinylSource):
                    self._source.renderer.rpm = cmd.vinyl_rpm
            if cmd.vinyl_show_progress is not None:
                self._vinyl_show_progress = cmd.vinyl_show_progress
                if isinstance(self._source, VinylSource):
                    self._source.renderer.show_progress = cmd.vinyl_show_progress
            self._emit()
        elif isinstance(cmd, UpdateArtwork):
            self._update_artwork(cmd)
        elif isinstance(cmd, _Call):
            try:
                cmd.fn()
            finally:
                cmd.done.set()
        elif isinstance(cmd, Shutdown):
            self._running = False

    def _start_plan(self, plan: PlaybackPlan) -> None:
        self._plan = plan
        self._bad_items = set()
        self.state.error = None
        self.state.mode = plan.mode
        self.state.playlist_id = plan.playlist_id
        self.state.item_count = len(plan.items)
        self.state.status = PlaybackStatus.PLAYING
        if plan.mode in ("album", "vinyl"):
            self._begin_transition(plan)
            self._close_source()
            self.state.media_id = plan.artwork_media_id
            self.state.title = None
            self.state.index = 0
            if plan.mode == "album":
                self._source = StaticSource(plan.artwork or idle_frame())
            else:
                self._source = VinylSource(plan.artwork, self._vinyl_rpm, self._vinyl_show_progress)
            self._item_started = self._clock()
            self._emit()
            return
        if not plan.items:
            self._close_source()
            self.state.status = PlaybackStatus.STOPPED
            self.state.error = "nothing to play"
            self._show(idle_frame())
            self._emit()
            return
        self._open_item(plan.start_index % len(plan.items), plan)

    def _open_item(self, index: int, plan: PlaybackPlan, transition: bool = True) -> None:
        item = plan.items[index]
        if transition:
            self._begin_transition(plan)
        self._close_source()
        self.state.index = index
        self.state.media_id = item.media_id
        self.state.title = item.title
        multi = len(plan.items) > 1
        try:
            # In a playlist, animations loop until their slot ends; single items honour their loop flag.
            loop = True if multi else None
            self._source = AnimationSource(item.bundle_dir, item.manifest, loop=loop)
        except SourceError as exc:
            self._item_failed(str(exc))
            return
        self._item_started = self._clock()
        self._emit()

    def _item_failed(self, message: str) -> None:
        plan = self._plan
        media_id = self.state.media_id
        log.error("Playback error on %s: %s", media_id, message)
        self._on_error(message, media_id)
        self.state.error = message
        self._close_source()
        if plan and len(plan.items) > 1:
            self._bad_items.add(self.state.index)
            if len(self._bad_items) >= len(plan.items):
                self.state.status = PlaybackStatus.STOPPED
                self._show(error_frame())
                self._emit()
                return
            self._advance(1, transition=False)
            return
        self.state.status = PlaybackStatus.STOPPED
        self._trans_from = None
        self._show(error_frame())
        self._emit()

    def _check_item_end(self) -> None:
        plan = self._plan
        if plan is None or plan.mode in ("album", "vinyl") or self._source is None:
            return
        item = plan.items[self.state.index]
        src = self._source
        elapsed = self._clock() - self._item_started
        multi = len(plan.items) > 1
        is_static = item.manifest.frame_count <= 1
        if multi:
            if is_static:
                done = elapsed >= (item.duration or plan.default_duration)
            elif item.duration:
                done = elapsed >= item.duration  # animation repeats until its slot ends
            else:
                done = src.cycles >= 1
            if done:
                self._advance(1)
        elif src.finished:
            # Single non-looping animation finished: hold the last frame.
            self.state.status = PlaybackStatus.STOPPED
            self._emit()

    def _advance(self, delta: int, transition: bool = True) -> None:
        plan = self._plan
        if plan is None or not plan.items:
            return
        n = len(plan.items)
        idx = self.state.index
        for _ in range(n):
            idx += delta
            if idx >= n or idx < 0:
                if not plan.loop:
                    self.state.status = PlaybackStatus.STOPPED
                    self._emit()
                    return
                idx %= n
            if idx not in self._bad_items:
                self._open_item(idx, plan, transition)
                return

    def _step(self, delta: int) -> None:
        plan = self._plan
        if plan is None or len(plan.items) <= 1:
            return
        if self.state.status is PlaybackStatus.STOPPED:
            self.state.status = PlaybackStatus.PLAYING
        # Manual steps always wrap around.
        self._plan = replace(plan, loop=True)
        self._advance(delta)
        self._plan = plan

    def _update_artwork(self, cmd: UpdateArtwork) -> None:
        plan = self._plan
        if plan is None or plan.mode not in ("album", "vinyl"):
            if plan is not None and cmd.artwork is not None:
                self._plan = replace(plan, artwork=cmd.artwork, artwork_media_id=cmd.media_id)
            return
        if isinstance(self._source, VinylSource):
            if cmd.artwork is not None and cmd.artwork != plan.artwork:
                self._source.set_label(cmd.artwork)
            self._source.renderer.progress = cmd.progress
        elif cmd.artwork is not None and cmd.artwork != plan.artwork:
            self._begin_transition(plan)
            self._close_source()
            self._source = StaticSource(cmd.artwork)
        if cmd.artwork is not None:
            self._plan = replace(plan, artwork=cmd.artwork, artwork_media_id=cmd.media_id)
            self.state.media_id = cmd.media_id
        self._emit()

    # ---------------- helpers ----------------
    def _begin_transition(self, plan: PlaybackPlan | None = None) -> None:
        kind = (plan.transition if plan and plan.transition else None) or self._transition
        length = plan.transition_duration if plan and plan.transition_duration is not None else self._transition_duration
        if kind == "none" or length <= 0 or self.state.frames_rendered == 0:
            self._trans_from = None
            return
        self._trans_from = self._last_frame.copy()
        self._trans_start = self._clock()
        self._trans_kind = kind
        self._trans_len = length

    def _close_source(self) -> None:
        if self._source is not None:
            try:
                self._source.close()
            finally:
                self._source = None

    def _emit(self) -> None:
        try:
            self._on_state(self.state)
        except Exception:  # noqa: BLE001
            log.exception("state callback failed")

    def last_frame_bytes(self) -> bytes:
        return self._last_frame.tobytes()


assert FRAME_BYTES == 64 * 64 * 3
