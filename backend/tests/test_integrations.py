from __future__ import annotations

import asyncio
import io
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from PIL import Image

from pixelframe.integrations.artwork import ArtworkCache
from pixelframe.integrations.base import IntegrationError, NowPlaying
from pixelframe.integrations.lastfm import LastFmProvider
from pixelframe.integrations.spotify import SpotifyProvider, pkce_pair
from pixelframe.integrations.tokens import TokenStore

from .conftest import png_bytes, upload, wait_for, wait_ready


def run(coro):
    return asyncio.run(coro)


def jpeg_bytes(color="purple") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (300, 300), color).save(buf, "JPEG")
    return buf.getvalue()


# ------------------------------------------------------------------ tokens
def test_token_store_encrypts_at_rest(tmp_path):
    store = TokenStore(tmp_path / "tokens.json", "secret-1")
    ref = store.put({"access_token": "SUPER-SECRET-TOKEN", "refresh_token": "R"})
    raw = (tmp_path / "tokens.json").read_text()
    assert "SUPER-SECRET-TOKEN" not in raw
    assert store.get(ref)["access_token"] == "SUPER-SECRET-TOKEN"
    assert TokenStore(tmp_path / "tokens.json", "other-secret").get(ref) is None
    store.delete(ref)
    assert store.get(ref) is None


# ------------------------------------------------------------------ spotify
def spotify_transport(state: dict):
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith("https://accounts.spotify.com/api/token"):
            form = parse_qs(request.content.decode())
            state.setdefault("token_calls", []).append(form)
            assert "client_secret" not in form  # PKCE: no secret
            return httpx.Response(200, json={"access_token": f"AT{len(state['token_calls'])}", "refresh_token": "RT", "expires_in": 3600})
        if url.endswith("/v1/me"):
            return httpx.Response(200, json={"display_name": "Listener"})
        if "currently-playing" in url:
            if state.get("expire_once"):
                state["expire_once"] = False
                return httpx.Response(401)
            if state.get("nothing"):
                return httpx.Response(204)
            return httpx.Response(200, json={
                "is_playing": True, "progress_ms": 30000,
                "item": {"type": "track", "id": "t1", "name": "Song", "duration_ms": 120000,
                         "artists": [{"name": "A"}, {"name": "B"}],
                         "album": {"name": "Album", "images": [
                             {"url": "https://i.scdn.co/640", "width": 640},
                             {"url": "https://i.scdn.co/300", "width": 300},
                             {"url": "https://i.scdn.co/64", "width": 64}]}},
            })
        return httpx.Response(404)
    return httpx.MockTransport(handler)


def test_spotify_pkce_flow_and_now_playing(tmp_path):
    state: dict = {}
    http = httpx.AsyncClient(transport=spotify_transport(state))
    sp = SpotifyProvider("client123", "http://127.0.0.1:8000/cb", TokenStore(tmp_path / "t.json", "s"), http)
    url = sp.authorize_url("/integrations")
    q = parse_qs(urlparse(url).query)
    assert q["code_challenge_method"] == ["S256"] and q["client_id"] == ["client123"]
    assert "user-read-currently-playing" in q["scope"][0]

    # User pastes the redirected URL (phone → 127.0.0.1 flow)
    pasted = f"http://127.0.0.1:8000/cb?code=abc&state={q['state'][0]}"
    result = run(sp.connect({"redirect_url": pasted}))
    assert result.connected and sp.account_name() == "Listener"
    assert state["token_calls"][0]["code_verifier"]

    np_ = run(sp.now_playing())
    assert np_.track == "Song" and np_.artist == "A, B" and np_.album == "Album"
    assert np_.artwork_url == "https://i.scdn.co/300"
    assert np_.progress_fraction(np_.fetched_at) == pytest.approx(0.25)

    # Expired access token → refresh once → retry succeeds
    state["expire_once"] = True
    assert run(sp.now_playing()).track == "Song"
    assert state["token_calls"][-1]["grant_type"] == ["refresh_token"]

    state["nothing"] = True
    assert run(sp.now_playing()) is None


def test_spotify_rejects_unknown_state(tmp_path):
    sp = SpotifyProvider("c", "http://127.0.0.1/cb", TokenStore(tmp_path / "t.json", "s"))
    with pytest.raises(IntegrationError):
        run(sp.connect({"redirect_url": "http://127.0.0.1/cb?code=x&state=forged"}))


def test_pkce_challenge_shape():
    verifier, challenge = pkce_pair()
    assert 43 <= len(verifier) <= 128 and "=" not in challenge


# ------------------------------------------------------------------ last.fm
def test_lastfm_now_playing():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"recenttracks": {"track": [{
            "name": "Tune", "artist": {"#text": "Band"}, "album": {"#text": "LP"}, "@attr": {"nowplaying": "true"},
            "image": [{"#text": "https://lastfm/s.jpg", "size": "small"}, {"#text": "https://lastfm/xl.jpg", "size": "extralarge"}],
        }]}}, headers={"content-type": "application/json"})

    lf = LastFmProvider("key", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    assert run(lf.connect({"username": "me"})).connected
    np_ = run(lf.now_playing())
    assert (np_.track, np_.artist, np_.album, np_.artwork_url) == ("Tune", "Band", "LP", "https://lastfm/xl.jpg")


# ------------------------------------------------------------------ artwork cache
def test_artwork_cache_works_offline(tmp_path):
    calls = []

    def online(request):
        calls.append(1)
        return httpx.Response(200, content=jpeg_bytes())

    cache = ArtworkCache(tmp_path, httpx.AsyncClient(transport=httpx.MockTransport(online)))
    frame = run(cache.get_frame("https://img/1.jpg"))
    assert frame is not None and len(frame) == 64 * 64 * 3

    def offline(request):
        raise httpx.ConnectError("no network")

    offline_cache = ArtworkCache(tmp_path, httpx.AsyncClient(transport=httpx.MockTransport(offline)))
    assert run(offline_cache.get_frame("https://img/1.jpg")) == frame  # served from disk
    assert run(offline_cache.get_frame("https://img/2.jpg")) is None  # unknown + offline → graceful None
    assert len(calls) == 1


# ------------------------------------------------------------------ service level
def test_integration_failure_does_not_interrupt_playback(client):
    ctx = client.app.state.ctx
    m = wait_ready(client, upload(client, png_bytes(), "a.png")["id"])
    client.post(f"/api/playback/select/{m['id']}")
    wait_for(lambda: client.get("/api/playback/status").json()["media_id"] == m["id"])

    class Broken(LastFmProvider):
        async def now_playing(self):
            raise IntegrationError("network down")

    broken = Broken("key")
    broken.username = "me"
    ctx.integrations.providers["lastfm"] = broken
    for _ in range(3):
        client.post("/api/integrations/refresh")
    frames = ctx.playback.engine.state.frames_rendered
    wait_for(lambda: ctx.playback.engine.state.frames_rendered > frames)
    st = client.get("/api/playback/status").json()
    assert st["status"] == "playing" and st["media_id"] == m["id"]
    status = client.get("/api/integrations/lastfm/status").json()
    assert status["last_error"] == "network down"


def test_manual_integration_drives_album_mode(client):
    art = wait_ready(client, upload(client, png_bytes(color="red"), "art.png", media_type="album_art")["id"])
    other = wait_ready(client, upload(client, png_bytes(color="blue"), "other.png", media_type="album_art")["id"])
    client.post("/api/display/mode", json={"mode": "album", "media_id": other["id"]})
    client.post("/api/display/mode", json={"mode": "album"})  # follow live artwork from now on
    r = client.post("/api/integrations/manual/connect", json={"track": "Side A", "artist": "Me", "media_id": art["id"]})
    assert r.status_code == 200 and r.json()["connected"]
    client.post("/api/integrations/refresh")
    ctx = client.app.state.ctx
    expected = ctx.media.first_frame(_media(ctx, art["id"]))
    wait_for(lambda: ctx.playback.engine.last_frame_bytes() == expected, timeout=5)
    listing = client.get("/api/integrations").json()
    assert listing["now_playing"]["track"] == "Side A"
    assert client.post("/api/integrations/manual/disconnect").json()["connected"] is False


def _media(ctx, media_id):
    from pixelframe.db import session_scope
    from pixelframe.models import Media

    with session_scope() as s:
        return s.get(Media, media_id)


def test_unconfigured_provider_reports_setup_hint(client):
    data = client.get("/api/integrations").json()
    spotify = next(i for i in data["integrations"] if i["provider"] == "spotify")
    assert spotify["configured"] is False and "PIXELFRAME_SPOTIFY_CLIENT_ID" in spotify["setup_hint"]
    assert client.post("/api/integrations/spotify/connect", json={}).status_code == 412
    assert client.get("/api/integrations/nope/status").status_code == 404


def test_now_playing_progress_extrapolates():
    np_ = NowPlaying("x", True, progress_ms=0, duration_ms=10_000, fetched_at=time.time() - 5)
    assert np_.progress_fraction() == pytest.approx(0.5, abs=0.05)
