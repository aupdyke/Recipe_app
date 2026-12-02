# PIXELFRAME

A programmable 64×64 RGB LED art and music display. A Raspberry Pi Zero 2 W
drives a HUB75 panel through an Adafruit RGB Matrix Bonnet. You control it from
a web dashboard on your phone or computer: album artwork for what's playing, a
procedurally spinning vinyl record, short looping clips, and your own images
and GIFs.

PIXELFRAME displays artwork and metadata only. It never streams audio.

- **Backend:** Python 3.11+, FastAPI, SQLAlchemy/SQLite, Pillow, NumPy, FFmpeg
- **Frontend:** React 19, TypeScript, Vite, Tailwind CSS 4, TanStack Query, React Router, Lucide, dnd-kit
- **Hardware:** rpi-rgb-led-matrix (only on the Pi; development never needs it)

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the design and [TODO.md](TODO.md) for honest status.

---

## Quick start (development, no hardware)

Requirements: Python 3.11+ and Node 20.19+. FFmpeg is optional: if it isn't
on `PATH`, the `imageio-ffmpeg` dev dependency supplies a binary.

**Windows (PowerShell)**

```powershell
.\scripts\dev.ps1
```

**Linux / macOS**

```bash
./scripts/dev.sh
```

The script creates `backend/.venv`, installs dependencies, and starts:

| URL | What |
| --- | --- |
| http://localhost:5173 | Dashboard (Vite dev server, proxies `/api` and `/ws`) |
| http://localhost:8000/docs | Interactive API docs (OpenAPI) |

On first run PIXELFRAME generates sample media: three album covers, two GIF
animations and an MP4 clip, all procedurally drawn and run through the normal
processing pipeline. Data lives in `./data/` (git-ignored).

The **simulator display** mirrors the virtual matrix to the dashboard's live
preview. Add `-Window` (PowerShell) or `--window` (bash) to also open a desktop
Tk window showing the panel.

### Manual setup

```bash
cd backend
python -m venv .venv
.venv/Scripts/activate        # Windows; use: source .venv/bin/activate on Linux/macOS
pip install -r requirements-dev.txt
python -m pixelframe          # API + simulator on :8000

cd ../frontend
npm install
npm run dev                   # dashboard on :5173
```

To serve the production build from the API (as on the Pi), run `npm run build`
in `frontend/`. FastAPI then serves `frontend/dist` at http://localhost:8000.

### Tests

```bash
./scripts/test.sh                       # everything
cd backend && .venv/Scripts/python -m pytest -q   # 85 backend tests
cd frontend && npx tsc -b && npx vitest run       # typecheck + component tests
```

The backend tests cover image, GIF and FFmpeg video conversion, upload
validation, path traversal, the API → playback-manager path, playlist ordering,
brightness, transitions, vinyl rendering, simulator mode without GPIO, the
hardware fallback, Spotify PKCE and refresh (mocked HTTP), Last.fm, the offline
artwork cache, and integration failures not interrupting playback.

---

## Using it

- **Now Playing:** live LED preview, brightness, transport controls, and mode switching (Album / Vinyl / Clip / Playlist / Off).
- **Library:** drag and drop JPG, PNG, GIF, MP4 or WebM (or processed `.pixelframe.zip` bundles). Search and filter, edit metadata, display immediately, delete (with confirmation).
- **Editor:** an accurate 64×64 preview rendered by the same code that processes the file. Fill/fit, drag-to-crop, zoom, brightness, contrast, saturation, gamma, ordered or error-diffusion dithering with colour depth, resampling, frame rate, video trim, and looping. Save re-processes in the background.
- **Playlists:** create, add media, drag to reorder (touch supported), per-item durations, looping, and transitions.
- **Integrations:** Spotify, Last.fm and Manual (offline) now-playing, with automatic artwork updates.
- **Display:** brightness, speed, orientation, transitions, startup behaviour, vinyl RPM and progress ring, hardware status, and a playback-service restart.

---

## Music integrations

| Provider | Auth | What you get |
| --- | --- | --- |
| **Spotify** | OAuth (Authorization Code + PKCE, no client secret) | Track, artist, album, artwork, progress (vinyl ring) |
| **Last.fm** | API key (server) + username | Track, artist, album, artwork from any player that scrobbles |
| **Manual** | none | Type the track and pick local artwork. Works fully offline. |

### Spotify: current restrictions (verified December 2026)

- `GET /v1/me/player/currently-playing` is still available to Development-Mode apps after the February 2026 changes.
- Development-Mode apps require the **app owner to have Spotify Premium** and allow **at most 5 users**, who must be added under *User Management* in the developer dashboard.
- **Redirect URIs must be HTTPS**, except loopback IP literals. `localhost` is rejected, so use `http://127.0.0.1:PORT/...`.

**Setup**

1. Create an app at <https://developer.spotify.com/dashboard>.
2. Add the redirect URI `http://127.0.0.1:8000/api/integrations/spotify/callback`.
3. Set `PIXELFRAME_SPOTIFY_CLIENT_ID=<client id>` and restart.
4. In **Integrations → Spotify → Connect**, sign in.

**Connecting from a phone:** Spotify redirects to `127.0.0.1`, which on a
phone is the phone itself, so the final page won't load. That's expected. Copy
the full URL from the address bar, paste it into the dialog, and press **Finish
connecting**. The code is single-use and protected by PKCE and `state`.
Alternatively, put the Pi behind HTTPS and set `PIXELFRAME_SPOTIFY_REDIRECT_URI`
to that URL.

If Spotify's limits don't fit, use **Last.fm**: Spotify, Apple Music, YouTube
Music, Plex and others can scrobble to it. Set `PIXELFRAME_LASTFM_API_KEY`
(from <https://www.last.fm/api/account/create>) and connect with your username.

Tokens are encrypted at rest (`data/secrets/tokens.json`) and never sent to the
browser. Artwork is cached in `data/cache/artwork/`, and the last track is
restored after a reboot, so album mode keeps working offline.

---

## Raspberry Pi deployment

### Hardware

- Raspberry Pi Zero 2 W running Raspberry Pi OS Lite (64-bit, Bookworm or newer)
- Adafruit RGB Matrix Bonnet (or HAT)
- 64×64 HUB75 panel (1:32 scan) and a 5 V power supply sized for the panel (4 A or more recommended)

**Important Bonnet notes**

1. **E address line:** 64×64 panels need it. Solder the Bonnet's **E jumper** to **pin 8** (most panels) or **pin 16**, matching your panel's HUB75 E pin.
2. **GPIO mapping:** the Bonnet is *not* the library's default mapping. PIXELFRAME uses `hardware_mapping=adafruit-hat`. If you solder the GPIO4↔GPIO18 jumper for hardware PWM, set `PIXELFRAME_MATRIX_HARDWARE_MAPPING=adafruit-hat-pwm` for less flicker.
3. **Sound must be off:** the on-board audio conflicts with the PWM. The installer sets `dtparam=audio=off`. If you can't disable it, set `PIXELFRAME_MATRIX_DISABLE_HARDWARE_PULSING=true`.
4. `gpio_slowdown=2` suits the Zero 2 W. Raise it if you see garbage pixels.
5. Some panels use FM6126A or other driver chips: set `PIXELFRAME_MATRIX_PANEL_TYPE=FM6126A`. Unusual multiplexing may need `PIXELFRAME_MATRIX_ROW_ADDRESS_TYPE` or `PIXELFRAME_MATRIX_MULTIPLEXING`.

### Install

Build the frontend on your computer (don't run Node on the Pi Zero):

```bash
cd frontend && npm ci && npm run build
```

Copy the repository, including `frontend/dist`, to the Pi:

```bash
rsync -a --exclude node_modules --exclude backend/.venv --exclude data ./ pi@pixelframe.local:~/pixelframe/
```

Then on the Pi:

```bash
cd ~/pixelframe
sudo ./deploy/install_pi.sh
sudo reboot     # if the installer changed boot config
```

The installer:

- installs system packages
- creates a `pixelframe` service user
- copies the app to `/opt/pixelframe` and creates a virtualenv
- builds the `rgbmatrix` Python binding from source
- writes `/etc/pixelframe/pixelframe.env` (asks for a dashboard password)
- disables on-board audio and isolates CPU 3 for the panel refresh thread
- enables the `pixelframe` systemd service, which starts at boot

Open `http://pixelframe.local:8000`.

```bash
journalctl -u pixelframe -f             # logs
sudo systemctl restart pixelframe       # restart
sudoedit /etc/pixelframe/pixelframe.env # configuration (see deploy/pixelframe.env.example)
```

The service starts as root so the matrix library can access the hardware. The
library then drops to the `pixelframe` user before any data files are created.
There is only ever one uvicorn worker, so only one process owns the matrix.

### Processing video for the Pi

The Pi defaults to `PIXELFRAME_PROCESSING_ROLE=light`: images and GIFs are
converted on the Pi, but video conversion is refused so the Pi Zero isn't tied
up in FFmpeg. Convert clips on your computer and send the processed bundle.
There are two ways:

- **From the desktop dashboard:** upload and edit the clip, then *Library → item → Download processed bundle*. Drop the `.pixelframe.zip` onto the Pi's Library page.
- **From the command line:**

  ```bash
  cd backend
  .venv/Scripts/python -m pixelframe.cli process clip.mp4 --fps 12 --fit fill \
      --start 2 --end 8 --push http://pixelframe.local:8000
  ```

Bundles hold the raw 64×64 frames (about 12 KB each, so a 10 s clip at 12 fps
is about 1.4 MB). They're validated on import: whitelisted file names, size
checks and frame-count consistency.

---

## Security

PIXELFRAME is designed for a trusted home network and binds to the LAN. It is
not meant to be exposed to the internet.

- **Access password:** set `PIXELFRAME_ACCESS_PASSWORD`. The dashboard and API then require a signed, HttpOnly session cookie (or a Bearer token for the CLI).
- **CSRF guard:** all state-changing requests must send the `X-PixelFrame-Client` header, which cross-site pages can't add without a CORS pre-flight that isn't granted.
- **Uploads:** file types are checked by magic bytes, not just extension, with a size limit, sanitized filenames, path-containment checks on every stored path, a decompression-bomb limit, and whitelisted bundle entries.
- **Destructive actions** are confirmed in the UI.
- **Credentials** come only from environment variables. OAuth tokens are encrypted and never sent to the frontend.

---

## Configuration reference

Every setting is an environment variable prefixed `PIXELFRAME_`, read from the
environment or from `backend/.env`. See
[deploy/pixelframe.env.example](deploy/pixelframe.env.example) for the
annotated list and [backend/pixelframe/config.py](backend/pixelframe/config.py)
for defaults.

## Project layout

```
backend/pixelframe/
  api/            REST + WebSocket routes (one module per area)
  media/          formats, image conversion, FFmpeg, processor, library service
  playback/       render engine, sources, vinyl, transitions, manager
  display/        Display interface, simulator, rpi-rgb-led-matrix driver
  integrations/   provider interface, Spotify, Last.fm, Manual, token store, artwork cache
  cli.py          process / push bundles
backend/tests/    pytest suites
frontend/src/     api/ (client, hooks, types), components/, pages/, lib/
deploy/           install_pi.sh, systemd unit, env template
scripts/          dev.ps1, dev.sh, test.sh
```
