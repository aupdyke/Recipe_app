# PIXELFRAME architecture

```
 phone / laptop browser
        │  HTTP (REST)  +  WebSocket /ws/events (JSON)  +  /ws/display (binary frames)
        ▼
┌──────────────────────── single Python process ────────────────────────┐
│ FastAPI app (pixelframe.main)                                          │
│   api/ system · media · playlists · playback · display · integrations │
│   SecurityMiddleware (password session + CSRF header)                  │
│                                                                        │
│   MediaService ──► 1 worker thread ──► media.processor (Pillow/FFmpeg) │
│   PlaybackManager ──Command queue──► PlaybackEngine (render thread)    │
│   IntegrationService (asyncio poller) ──► artwork cache ──► manager    │
│   EventBus ──► WebSocket clients          FrameTap ──► /ws/display     │
└──────────────────────────────────────┬─────────────────────────────────┘
                                       ▼
                     Display interface (display/base.py)
              SimulatorDisplay  |  RaspberryPiMatrixDisplay (rgbmatrix)
```

## Key decisions

| Decision | Why |
| --- | --- |
| **One process, one render thread owns the display** | Only one process may drive the HUB75 panel. API handlers enqueue immutable `Command`s; the render thread drains the queue between frames, so requests can never race the renderer. One process also keeps RAM low on the Pi Zero 2 W (512 MB). |
| **Plans are resolved before they reach the engine** | `PlaybackManager` turns DB rows into immutable `PlaybackPlan`s (paths plus manifests), so the render thread never touches SQLite. |
| **Raw RGB24 frame files** (`frames.rgb`) | Each frame is 12,288 bytes. Playback does `readinto()` into one pre-allocated buffer: no decoding, no per-frame allocation, and never more than one frame in RAM, however long the clip. |
| **One conversion function for everything** | `media.image.render_frame` is used by uploads, GIFs, video frames and the editor's live preview, so the preview is exactly what the panel shows. |
| **FFmpeg pre-scales, Pillow finishes** | FFmpeg does fps reduction and a cheap downscale to ≤320 px and pipes raw frames. Pillow does the crop and colour work. |
| **Processing role** (`full` / `light`) | The Pi defaults to `light`: images and GIFs only. Video is converted on a computer (dashboard or `pixelframe.cli process --push`) and imported as a bundle (`POST /api/media/import`). |
| **Atomic, versioned bundles** | Each re-process writes `processed/<id>/<revision>/` and swaps the DB pointer, so a clip that's playing is never half-written. Orphaned revisions are cleaned at startup. |
| **Provider-independent integrations** | Providers only return `NowPlaying` snapshots. The service fetches and caches artwork and calls `PlaybackManager.update_live_artwork`. Provider failures are caught in the poller and never reach the engine. |
| **Tokens outside the DB** | OAuth tokens are Fernet-encrypted in `data/secrets/tokens.json` (0600). The DB only keeps an opaque `token_reference`. |
| **Simulator fallback in hardware mode** | If the matrix fails to initialise on the Pi, the app runs the simulator and reports `hardware_error` instead of crash-looping. |
| **Migrations via `PRAGMA user_version`** | An ordered list of migration functions (`db.py`) upgrades devices in place without Alembic. |

## Render loop

`PlaybackEngine._loop` waits on the command queue until the current frame's
deadline, renders the next frame from the active `FrameSource`, and schedules
the next deadline (drift-corrected). Sources:

* `StaticSource`: one frame, yields every 0.5 s so playlist timing stays responsive.
* `AnimationSource`: streams `frames.rgb` with per-frame durations (GIF timing) and a speed multiplier.
* `VinylSource`: the procedural record (`playback/vinyl.py`) at 25 fps.

Transitions (fade, slide, wipe) blend the last shown frame with the new source
for `transition_duration` at about 30 fps. A failing item is skipped in
playlists; a single failing item shows an error frame. An exception in the loop
itself is logged, counted (`renderer_restarts`) and the loop restarts.

## Storage layout

```
data/
  database/pixelframe.db
  media/originals/<media_id>.<ext>
  media/processed/<media_id>/<revision>/{manifest.json, frames.rgb, thumb.png, preview.png, source_thumb.jpg}
  cache/artwork/<sha1(url)>.{jpg,rgb}     cache/now_playing.json
  secrets/{secret.key, tokens.json}
  logs/pixelframe.log (rotating, 3 × 1 MB)
```

## Display modes

* **album**: static artwork. The live integration artwork (when automatic artwork is on) takes precedence over the chosen local album art, then any album-art item, then an idle frame.
* **vinyl**: procedural spinning record with the artwork as its label, plus an optional progress ring (Spotify supplies progress).
* **clip**: one media item (any type), looping per its setting.
* **playlist**: ordered items with per-item durations and transitions. Animations repeat until their slot ends; with no duration set they play one pass.
* **off**: blank panel.
