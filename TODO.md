# PIXELFRAME status and open work

Last updated: 2026-12-02. Status labels:

- **Done:** implemented and covered by automated tests or verified in the browser.
- **Untested:** written but not yet run on real hardware.
- **Missing:** not implemented.

## Verified (development machine, Windows 11, Python 3.13, Node 26)

- [x] FastAPI backend with all endpoints from the spec, OpenAPI docs at `/docs`
- [x] SQLite models (Media, Playlist, PlaylistItem, DisplaySettings, Integration) and versioned migrations
- [x] Media processing: JPG/PNG/GIF/MP4/WebM → 64×64. Fill/fit, crop position, zoom, brightness, contrast, saturation, gamma, ordered and Floyd–Steinberg dithering, colour depth, GIF timing kept or resampled, FFmpeg trim and fps, previews
- [x] Raw-frame playback format with streaming playback (constant memory)
- [x] Playback engine: command queue, static, animation, video loop, playlists, transitions, speed, brightness, rotation, pause/resume, error recovery, renderer restart
- [x] Album, vinyl (procedural, 25 fps) and clip modes, plus playlist and off
- [x] Simulator display with live WebSocket mirror and optional Tk window
- [x] WebSocket events: playback state, media changes, processing progress, integration updates, hardware status
- [x] Frontend pages: Now Playing, Library, Editor, Playlists (drag-and-drop), Integrations, Display. Desktop and mobile layouts checked in the browser.
- [x] Integrations: provider interface, Spotify (PKCE, refresh, paste-URL flow), Last.fm, Manual, encrypted token store, offline artwork cache
- [x] Security: optional password with signed sessions, CSRF header, upload validation, path-traversal protection
- [x] Bundle export/import and CLI `process --push` for converting video off-device
- [x] Startup restore of the last mode, playlist and media
- [x] 85 backend tests and 10 frontend component tests passing

## Untested on real hardware

- [ ] **Raspberry Pi deployment:** `deploy/install_pi.sh`, the systemd unit and `RaspberryPiMatrixDisplay` have not been run on a Pi Zero 2 W with a real panel. The driver logic and option mapping are unit-tested with fakes. The binding build step in the installer tries `pip install ./bindings/python` and falls back to `make build-python`; confirm which one the current rpi-rgb-led-matrix revision needs.
- [ ] Privilege drop (`drop_priv_user`) depends on a recent rpi-rgb-led-matrix build. On older builds the library drops to `daemon`, which then can't write `/var/lib/pixelframe`. Check this on the device.
- [ ] Real-world panel tuning (gpio_slowdown, pwm bits, FM6126A init) and measured CPU/RAM on the Zero 2 W.
- [ ] Spotify end to end against the live API. Only mocked HTTP has been tested, because no client ID was available here.
- [ ] Last.fm against the live API (mocked in tests).

## Missing / known limitations

- [ ] On-panel scrolling track text in album mode (track info shows only in the dashboard).
- [ ] Controlling the music player (skip, pause on Spotify). PIXELFRAME uses read-only scopes by design.
- [ ] Per-clip playback speed. Speed is a single global setting (Display → Animation speed).
- [ ] Per-item transitions in playlists. Transitions are per playlist, or the display default.
- [ ] The editor's live preview renders only the first 36 frames of an animation (the saved output uses every frame).
- [ ] Re-processing an imported bundle isn't possible on the Pi, because the original isn't transferred. Re-process on the source computer.
- [ ] No HTTPS. Intended for a trusted LAN. A reverse proxy with TLS would enable a Spotify redirect without the paste step.
- [ ] Login has only a fixed 0.5 s delay on failure; there's no lockout or rate limiting.
- [ ] WebP, HEIC and APNG uploads aren't accepted (not in the spec; Pillow could support them).
- [ ] No automated browser end-to-end tests. The UI was verified manually in the browser.
- [ ] When automatic artwork is on, live now-playing artwork overrides manually chosen local album art whenever the track changes.
