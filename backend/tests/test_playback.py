from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from pixelframe.config import DisplayDriver, Settings
from pixelframe.display.factory import create_display
from pixelframe.display.rpi_matrix import build_options
from pixelframe.display.simulator import SimulatorDisplay
from pixelframe.events import FrameTap
from pixelframe.media.formats import FRAME_BYTES, Manifest, ProcessingSettings
from pixelframe.media.processor import process_original
from pixelframe.playback.engine import (
    Configure,
    Pause,
    Play,
    PlaybackEngine,
    PlaybackPlan,
    PlayItem,
    Resume,
    SetBrightness,
    Step,
    UpdateArtwork,
)
from pixelframe.playback.sources import AnimationSource
from pixelframe.playback.transitions import TransitionCompositor
from pixelframe.playback.vinyl import VinylRenderer

from .conftest import gif_bytes, png_bytes, wait_for


def make_item(cfg: Settings, tmp: Path, name: str, data: bytes, fmt: str, media_id: str, loop: bool = True) -> PlayItem:
    src = tmp / name
    src.write_bytes(data)
    out = tmp / f"bundle_{media_id}"
    m = process_original(media_id=media_id, original=src, original_filename=name, source_format=fmt,
                         media_type="animation" if fmt == "gif" else "image", ps=ProcessingSettings(loop=loop),
                         out_dir=out, cfg=cfg)
    return PlayItem(media_id, name, out, m)


@pytest.fixture
def engine():
    display = SimulatorDisplay()
    display.initialize()
    states = []
    eng = PlaybackEngine(display, FrameTap(), on_state=lambda s: states.append(s.as_dict()), transition="none")
    eng.states = states  # type: ignore[attr-defined]
    eng.start()
    yield eng
    eng.stop_thread()


# --------------------------------------------------------------- sources
def test_gif_playback_loops(cfg, tmp_path):
    item = make_item(cfg, tmp_path, "a.gif", gif_bytes(4, 10), "gif", "g")
    src = AnimationSource(item.bundle_dir, item.manifest)
    seen = []
    for _ in range(10):
        frame, hold = src.advance()
        seen.append(bytes(frame)[:3])
        assert hold == pytest.approx(0.1)  # 10ms GIF delay is treated as 100ms like browsers
    assert src.cycles == 2
    assert seen[0] == seen[4] == seen[8]  # wrapped around
    assert seen[0] != seen[1]
    assert not src.finished
    src.close()


def test_non_looping_animation_finishes(cfg, tmp_path):
    item = make_item(cfg, tmp_path, "a.gif", gif_bytes(3), "gif", "g", loop=False)
    src = AnimationSource(item.bundle_dir, item.manifest)
    for _ in range(3):
        src.advance()
    assert src.finished and src.cycles == 1
    frame, _ = src.advance()  # holds the last frame
    assert len(frame) == FRAME_BYTES
    src.close()


def test_speed_scales_hold_time(cfg, tmp_path):
    item = make_item(cfg, tmp_path, "a.gif", gif_bytes(3, 100), "gif", "g")
    src = AnimationSource(item.bundle_dir, item.manifest)
    assert src.advance(2.0)[1] == pytest.approx(0.05)
    src.close()


def test_vinyl_rotates_and_loops_smoothly():
    v = VinylRenderer(label=bytes(range(256)) * 48, rpm=60, show_progress=True)
    v.progress = 0.5
    f0 = v.render_bytes(0.0)
    f_quarter = v.render_bytes(0.25)
    f_full = v.render_bytes(1.0)  # 60 rpm => one revolution per second
    assert len(f0) == FRAME_BYTES
    assert f0 != f_quarter
    diff = np.abs(np.frombuffer(f0, np.uint8).astype(int) - np.frombuffer(f_full, np.uint8).astype(int))
    assert diff.mean() < 3  # back to (nearly) the same image after a full turn
    corners = np.frombuffer(f0, np.uint8).reshape(64, 64, 3)
    assert corners[0, 0].sum() == 0  # outside the record stays black


def test_transitions_blend():
    comp = TransitionCompositor()
    a = np.zeros((64, 64, 3), np.uint8)
    b = np.full((64, 64, 3), 200, np.uint8)
    mid = comp.compose("fade", a, b, 0.5)
    assert 90 <= mid.mean() <= 110
    wipe = comp.compose("wipe", a, b, 0.5).copy()
    assert wipe[:, 0].mean() == 200 and wipe[:, 63].mean() == 0
    assert comp.compose("slide", a, b, 1.0).mean() == 200


# --------------------------------------------------------------- engine
def test_engine_plays_and_mirrors_frames(engine, cfg, tmp_path):
    item = make_item(cfg, tmp_path, "a.gif", gif_bytes(4, 50), "gif", "g")
    engine.tap.listeners = 1
    engine.submit(Play(PlaybackPlan(mode="clip", items=(item,))))
    wait_for(lambda: engine.state.frames_rendered > 8)
    assert engine.state.status.value == "playing" and engine.state.media_id == "g"
    assert engine.tap.latest is not None and len(engine.tap.latest) == FRAME_BYTES
    assert engine.display.snapshot(apply_brightness=False) == engine.last_frame_bytes()


def test_pause_freezes_and_resume_continues(engine, cfg, tmp_path):
    item = make_item(cfg, tmp_path, "a.gif", gif_bytes(4, 50), "gif", "g")
    engine.submit(Play(PlaybackPlan(mode="clip", items=(item,))))
    wait_for(lambda: engine.state.frames_rendered > 3)
    engine.submit(Pause())
    wait_for(lambda: engine.state.status.value == "paused")
    n = engine.state.frames_rendered
    time.sleep(0.3)
    assert engine.state.frames_rendered == n
    engine.submit(Resume())
    wait_for(lambda: engine.state.frames_rendered > n + 2)


def test_playlist_advances_by_duration_and_steps(engine, cfg, tmp_path):
    items = tuple(
        PlayItem(i.media_id, i.title, i.bundle_dir, i.manifest, 0.2)
        for i in (make_item(cfg, tmp_path, f"{c}.png", png_bytes(color=c), "png", c) for c in ("red", "lime", "blue"))
    )
    engine.submit(Play(PlaybackPlan(mode="playlist", items=items, loop=True, playlist_id="pl")))
    wait_for(lambda: engine.state.media_id == "lime", timeout=3)
    wait_for(lambda: engine.state.media_id == "blue", timeout=3)
    wait_for(lambda: engine.state.media_id == "red", timeout=3)  # looped
    engine.submit(Step(-1))
    wait_for(lambda: engine.state.media_id == "blue", timeout=1)


def test_non_looping_playlist_stops_at_end(engine, cfg, tmp_path):
    items = tuple(
        PlayItem(i.media_id, i.title, i.bundle_dir, i.manifest, 0.1)
        for i in (make_item(cfg, tmp_path, f"{c}.png", png_bytes(color=c), "png", c) for c in ("red", "blue"))
    )
    engine.submit(Play(PlaybackPlan(mode="playlist", items=items, loop=False)))
    wait_for(lambda: engine.state.media_id == "red")
    wait_for(lambda: engine.state.status.value == "stopped", timeout=3)
    assert engine.state.media_id == "blue"


def test_corrupt_media_is_skipped_in_playlist(engine, cfg, tmp_path):
    good = make_item(cfg, tmp_path, "g.png", png_bytes(), "png", "good")
    bad = make_item(cfg, tmp_path, "b.gif", gif_bytes(3), "gif", "bad")
    (bad.bundle_dir / "frames.rgb").write_bytes(b"\x00" * 100)  # corrupt it after manifest load
    errors = []
    engine._on_error = lambda msg, mid: errors.append(mid)  # noqa: SLF001
    plan = PlaybackPlan(mode="playlist", items=(bad, PlayItem("good", "g", good.bundle_dir, good.manifest, 5)))
    engine.submit(Play(plan))
    wait_for(lambda: engine.state.media_id == "good", timeout=3)
    assert "bad" in errors
    assert engine.alive and engine.state.status.value == "playing"


def test_single_corrupt_media_shows_error_but_engine_survives(engine, tmp_path):
    bogus = Manifest(id="x", type="animation", fps=10, frame_count=5, duration=0.5, original_filename="x.gif")
    engine.submit(Play(PlaybackPlan(mode="clip", items=(PlayItem("x", "x", tmp_path / "missing", bogus),))))
    wait_for(lambda: engine.state.error is not None)
    assert engine.alive and engine.state.status.value == "stopped"


def test_brightness_reaches_display(engine):
    engine.submit(SetBrightness(17))
    wait_for(lambda: engine.display.brightness == 17)
    engine.submit(Configure(speed=1.5))
    wait_for(lambda: engine.state.speed == 1.5)


def test_album_artwork_update_without_interrupting(engine):
    art1 = bytes([200, 0, 0]) * 4096
    art2 = bytes([0, 0, 200]) * 4096
    engine.submit(Play(PlaybackPlan(mode="album", artwork=art1)))
    wait_for(lambda: engine.last_frame_bytes()[:3] == bytes([200, 0, 0]))
    engine.submit(UpdateArtwork(art2))
    wait_for(lambda: engine.last_frame_bytes()[:3] == bytes([0, 0, 200]))


def test_vinyl_mode_renders_at_target_rate(engine):
    engine.submit(Play(PlaybackPlan(mode="vinyl", artwork=None)))
    time.sleep(1.2)
    assert engine.state.mode == "vinyl"
    assert 18 <= engine.state.fps <= 30


def test_transition_runs_between_items(cfg, tmp_path):
    display = SimulatorDisplay()
    display.initialize()
    eng = PlaybackEngine(display, transition="fade", transition_duration=0.4)
    eng.start()
    try:
        red = make_item(cfg, tmp_path, "r.png", png_bytes(color="red"), "png", "r")
        blue = make_item(cfg, tmp_path, "b.png", png_bytes(color="blue"), "png", "b")
        eng.submit(Play(PlaybackPlan(mode="clip", items=(red,))))
        wait_for(lambda: eng.state.frames_rendered > 0)
        n = eng.state.frames_rendered
        eng.submit(Play(PlaybackPlan(mode="clip", items=(blue,))))
        time.sleep(0.5)
        assert eng.state.frames_rendered - n >= 6  # rendered intermediate fade frames
    finally:
        eng.stop_thread()


# --------------------------------------------------------------- hardware abstraction
def test_simulator_works_without_gpio(cfg):
    assert "rgbmatrix" not in sys.modules
    sel = create_display(cfg)
    assert sel.display.name == "simulator" and sel.display.connected
    sel.display.display_image(Image.new("RGB", (128, 128), "white"))
    assert sel.display.snapshot(apply_brightness=False) == b"\xff" * FRAME_BYTES


def test_matrix_mode_falls_back_when_library_missing(tmp_path):
    cfg = Settings(data_dir=tmp_path, display_driver=DisplayDriver.MATRIX, generate_samples=False)
    sel = create_display(cfg)
    assert sel.hardware_mode and not sel.hardware_connected
    assert "rgbmatrix" in (sel.hardware_error or "")
    assert sel.display.name == "simulator"


def test_matrix_options_use_bonnet_mapping(tmp_path):
    class FakeOptions:
        pass

    cfg = Settings(data_dir=tmp_path, matrix_gpio_slowdown=3, matrix_drop_privileges_user="pixelframe")
    o = build_options(cfg, FakeOptions)
    assert (o.rows, o.cols) == (64, 64)
    assert o.hardware_mapping == "adafruit-hat"
    assert o.gpio_slowdown == 3
    assert o.drop_privileges is True


def test_simulator_rotation():
    d = SimulatorDisplay()
    d.initialize()
    frame = bytearray(FRAME_BYTES)
    frame[0:3] = b"\xff\x00\x00"  # top-left red
    d.set_rotation(90)
    d.display_frame(bytes(frame))
    arr = np.frombuffer(d.snapshot(apply_brightness=False), np.uint8).reshape(64, 64, 3)
    assert tuple(arr[0, 63]) == (255, 0, 0)  # rotated clockwise to top-right
