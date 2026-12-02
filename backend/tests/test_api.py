from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient

from pixelframe.config import Settings
from pixelframe.main import create_app

from .conftest import CLIENT_HEADERS, gif_bytes, png_bytes, upload, wait_for, wait_ready


def test_health_and_status(client):
    assert client.get("/api/health").json()["status"] == "ok"
    st = client.get("/api/status").json()
    assert st["display"]["driver"] == "simulator"
    assert st["display"]["hardware_mode"] is False
    info = client.get("/api/system/info").json()
    assert info["processing_role"] == "full"
    assert client.get("/openapi.json").status_code == 200


# ------------------------------------------------------------------ uploads
def test_upload_image_processes_to_ready(client):
    m = upload(client, png_bytes(), "Cover Art.png", media_type="album_art")
    assert m["processing_status"] in ("pending", "processing", "ready")
    m = wait_ready(client, m["id"])
    assert m["processing_status"] == "ready", m["processing_error"]
    assert m["media_type"] == "album_art"
    assert (m["width"], m["height"], m["frame_count"]) == (64, 64, 1)
    assert m["title"] == "Cover Art"
    thumb = client.get(m["thumbnail_url"])
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/png"
    raw = client.get(f"/api/media/{m['id']}/preview?format=raw")
    assert len(raw.content) == 64 * 64 * 3 and raw.headers["x-frame-count"] == "1"


def test_upload_rejects_bad_extension(client):
    r = client.post("/api/media/upload", files={"file": ("notes.txt", b"hello")})
    assert r.status_code == 415


def test_upload_rejects_spoofed_content(client):
    r = client.post("/api/media/upload", files={"file": ("image.png", b"<?php echo 'not an image'; ?>" * 3)})
    assert r.status_code == 415
    assert "not a supported" in r.json()["detail"]


def test_upload_rejects_oversize(client, cfg):
    big = png_bytes()[:32] + b"\x00" * (cfg.max_upload_bytes + 10)
    r = client.post("/api/media/upload", files={"file": ("big.png", big)})
    assert r.status_code == 413
    assert list(cfg.originals_dir.iterdir()) == []


def test_album_art_must_be_still(client):
    r = client.post("/api/media/upload", files={"file": ("a.gif", gif_bytes())}, data={"media_type": "album_art"})
    assert r.status_code == 415


def test_traversal_filename_is_sanitised(client, cfg):
    m = upload(client, png_bytes(), "../../evil.png")
    assert m["original_filename"] == "evil.png"
    for p in cfg.data_dir.rglob("*"):
        assert cfg.data_dir.resolve() in p.resolve().parents


def test_corrupt_upload_reports_error_not_crash(client):
    m = upload(client, b"\x89PNG\r\n\x1a\n" + b"\x00" * 200, "broken.png")
    m = wait_ready(client, m["id"])
    assert m["processing_status"] == "error"
    assert m["processing_error"]


def test_list_filter_search_update_delete(client):
    a = wait_ready(client, upload(client, png_bytes(), "sunrise.png")["id"])
    b = wait_ready(client, upload(client, gif_bytes(), "loop.gif")["id"])
    assert {m["id"] for m in client.get("/api/media").json()} == {a["id"], b["id"]}
    assert [m["id"] for m in client.get("/api/media?type=animation").json()] == [b["id"]]
    assert [m["id"] for m in client.get("/api/media?q=sunr").json()] == [a["id"]]

    r = client.put(f"/api/media/{a['id']}", json={"title": "Morning", "artist": "Someone", "media_type": "album_art"})
    assert r.status_code == 200
    assert r.json()["title"] == "Morning" and r.json()["metadata"]["artist"] == "Someone"
    assert client.put(f"/api/media/{b['id']}", json={"media_type": "album_art"}).status_code == 422

    assert client.delete(f"/api/media/{a['id']}").status_code == 204
    assert client.get(f"/api/media/{a['id']}").status_code == 404
    assert client.delete(f"/api/media/{a['id']}").status_code == 404


def test_reprocess_with_settings_and_live_preview(client):
    m = wait_ready(client, upload(client, png_bytes((400, 200)), "wide.png")["id"])
    settings = {"fit": "fit", "background": "#ff0000", "brightness": 1.2}
    prev = client.post(f"/api/media/{m['id']}/preview", json=settings)
    assert prev.status_code == 200 and prev.headers["x-frame-count"] == "1"
    r = client.post(f"/api/media/{m['id']}/process", json=settings)
    assert r.status_code == 202
    wait_for(lambda: client.get(f"/api/media/{m['id']}").json()["metadata"]["processing"]["fit"] == "fit")
    m2 = wait_ready(client, m["id"])
    raw = client.get(f"/api/media/{m['id']}/preview?format=raw").content
    assert raw[:3] == b"\xff\x00\x00"  # top-left pixel is the red letterbox
    assert m2["metadata"]["processing"]["background"] == "#ff0000"
    assert client.post(f"/api/media/{m['id']}/process", json={"zoom": 0.5}).status_code == 422


def test_export_import_roundtrip(client):
    m = wait_ready(client, upload(client, gif_bytes(5), "anim.gif")["id"])
    bundle = client.get(f"/api/media/{m['id']}/export")
    assert bundle.status_code == 200 and bundle.headers["content-type"] == "application/zip"
    r = client.post("/api/media/import", files={"file": ("x.zip", bundle.content)})
    assert r.status_code == 201, r.text
    imported = r.json()
    assert imported["id"] != m["id"] and imported["frame_count"] == 5
    assert imported["processing_status"] == "ready"
    assert client.post(f"/api/playback/select/{imported['id']}").status_code == 202


def test_import_rejects_malicious_bundle(client):
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("../../escape.txt", "x")
        zf.writestr("manifest.json", "{}")
    r = client.post("/api/media/import", files={"file": ("evil.zip", buf.getvalue())})
    assert r.status_code == 422


# ---------------------------------------------------------------- playlists
def _three(client):
    return [wait_ready(client, upload(client, png_bytes(color=c), f"{c}.png")["id"]) for c in ("red", "green", "blue")]


def test_playlist_crud_and_ordering(client):
    a, b, c = _three(client)
    r = client.post("/api/playlists", json={"name": "Evening", "items": [
        {"media_id": a["id"], "duration": 5}, {"media_id": b["id"]}, {"media_id": c["id"], "duration": 2}]})
    assert r.status_code == 201
    pl = r.json()
    assert [i["media_id"] for i in pl["items"]] == [a["id"], b["id"], c["id"]]
    assert [i["position"] for i in pl["items"]] == [0, 1, 2]
    assert pl["total_duration"] == pytest.approx(5 + 10 + 2)

    r = client.put(f"/api/playlists/{pl['id']}", json={"items": [
        {"media_id": c["id"]}, {"media_id": a["id"], "duration": 3}], "name": "Late", "loop": False})
    pl2 = r.json()
    assert pl2["name"] == "Late" and pl2["loop"] is False
    assert [i["media_id"] for i in pl2["items"]] == [c["id"], a["id"]]
    assert pl2["items"][1]["duration"] == 3

    assert client.put(f"/api/playlists/{pl['id']}", json={"items": [{"media_id": "nope"}]}).status_code == 422
    assert len(client.get("/api/playlists").json()) == 1
    assert client.delete(f"/api/playlists/{pl['id']}").status_code == 204
    assert client.get(f"/api/playlists/{pl['id']}").status_code == 404


def test_deleting_media_removes_it_from_playlists(client):
    a, b, _ = _three(client)
    pl = client.post("/api/playlists", json={"name": "P", "items": [{"media_id": a["id"]}, {"media_id": b["id"]}]}).json()
    client.delete(f"/api/media/{a['id']}")
    assert [i["media_id"] for i in client.get(f"/api/playlists/{pl['id']}").json()["items"]] == [b["id"]]


# ------------------------------------------------------- playback & display
def test_api_commands_reach_playback_manager(client):
    a, b, c = _three(client)
    assert client.post(f"/api/playback/select/{a['id']}").status_code == 202
    st = wait_for(lambda: (s := client.get("/api/playback/status").json())["media_id"] == a["id"] and s)
    assert st["mode"] == "clip" and st["status"] == "playing"

    client.post("/api/playback/pause")
    wait_for(lambda: client.get("/api/playback/status").json()["status"] == "paused")
    client.post("/api/playback/resume")
    wait_for(lambda: client.get("/api/playback/status").json()["status"] == "playing")
    client.post("/api/playback/next")
    wait_for(lambda: client.get("/api/playback/status").json()["media_id"] == b["id"])
    client.post("/api/playback/previous")
    wait_for(lambda: client.get("/api/playback/status").json()["media_id"] == a["id"])
    client.post("/api/playback/stop")
    wait_for(lambda: client.get("/api/playback/status").json()["status"] == "stopped")
    assert client.post("/api/playback/select/media_missing").status_code == 404

    pl = client.post("/api/playlists", json={"name": "P", "items": [{"media_id": x["id"]} for x in (a, b, c)]}).json()
    assert client.post(f"/api/playlists/{pl['id']}/play", json={"start_index": 2}).status_code == 202
    st = wait_for(lambda: (s := client.get("/api/playback/status").json())["mode"] == "playlist" and s)
    assert st["index"] == 2 and st["media_id"] == c["id"] and st["item_count"] == 3


def test_display_modes(client):
    art = wait_ready(client, upload(client, png_bytes(), "cover.png", media_type="album_art")["id"])
    for mode in ("vinyl", "album"):
        assert client.post("/api/display/mode", json={"mode": mode}).status_code == 202
        st = wait_for(lambda: (s := client.get("/api/playback/status").json())["mode"] == mode and s)
        assert st["artwork_media_id"] == art["id"]
    assert client.post("/api/display/mode", json={"mode": "off"}).status_code == 202
    wait_for(lambda: client.get("/api/playback/status").json()["mode"] == "off")
    assert client.post("/api/display/mode", json={"mode": "playlist"}).status_code == 409  # none yet
    assert client.post("/api/display/mode", json={"mode": "disco"}).status_code == 422


def test_brightness_updates_settings_and_display(client):
    r = client.post("/api/display/brightness", json={"brightness": 25})
    assert r.json() == {"brightness": 25}
    assert client.get("/api/display/settings").json()["brightness"] == 25
    wait_for(lambda: client.get("/api/playback/status").json()["display"]["brightness"] == 25)
    assert client.post("/api/display/brightness", json={"brightness": 101}).status_code == 422

    r = client.put("/api/display/settings", json={"animation_speed": 2.0, "transition_type": "wipe", "rotation": 90})
    assert r.status_code == 200 and r.json()["transition_type"] == "wipe"
    wait_for(lambda: client.get("/api/playback/status").json()["speed"] == 2.0)
    wait_for(lambda: client.get("/api/playback/status").json()["display"]["rotation"] == 90)


def test_restart_playback(client):
    assert client.post("/api/system/restart-playback").status_code == 202
    wait_for(lambda: client.get("/api/health").json()["renderer_alive"])


# ----------------------------------------------------------------- security
def test_mutations_require_client_header(cfg):
    app = create_app(cfg)
    with TestClient(app) as c:
        assert c.post("/api/playback/pause").status_code == 403
        assert c.post("/api/playback/pause", headers=CLIENT_HEADERS).status_code == 202
        assert c.get("/api/playback/status").status_code == 200


def test_access_password(tmp_path):
    cfg = Settings(data_dir=tmp_path / "d", generate_samples=False, access_password="hunter2",
                   frontend_dist=tmp_path / "none")
    app = create_app(cfg)
    with TestClient(app, headers=CLIENT_HEADERS) as c:
        assert c.get("/api/health").status_code == 200
        assert c.get("/api/media").status_code == 401
        assert c.get("/api/auth/status").json() == {"auth_enabled": True, "authenticated": False}
        assert c.post("/api/auth/login", json={"password": "wrong"}).status_code == 401
        r = c.post("/api/auth/login", json={"password": "hunter2"})
        assert r.status_code == 200 and r.json()["token"]
        assert c.get("/api/media").status_code == 200  # cookie session
        token = r.json()["token"]
        c.cookies.clear()
        assert c.get("/api/media").status_code == 401
        assert c.get("/api/media", headers={"Authorization": f"Bearer {token}"}).status_code == 200
        with pytest.raises(Exception):
            with c.websocket_connect("/ws/events") as ws:
                ws.receive_json()


def test_websockets_deliver_events_and_frames(client):
    with client.websocket_connect("/ws/events") as ws:
        assert ws.receive_json()["type"] == "hello"
        client.post("/api/display/brightness", json={"brightness": 33})
        types = set()
        for _ in range(5):
            e = ws.receive_json()
            types.add(e["type"])
            if e["type"] == "display.settings":
                assert e["data"]["brightness"] == 33
                break
        assert "display.settings" in types
    with client.websocket_connect("/ws/display") as ws:
        assert len(ws.receive_bytes()) == 64 * 64 * 3


def test_processing_progress_events(client):
    with client.websocket_connect("/ws/events") as ws:
        ws.receive_json()
        m = upload(client, gif_bytes(8), "p.gif")
        seen = []
        for _ in range(30):
            e = ws.receive_json()
            if e["type"] == "processing.progress" and e["data"]["media_id"] == m["id"]:
                seen.append(e["data"]["status"])
                if e["data"]["status"] == "ready":
                    break
        assert "ready" in seen


def test_cli_bundle_imports_into_frame(client, tmp_path):
    from pixelframe.cli import main as cli_main

    src = tmp_path / "anim.gif"
    src.write_bytes(gif_bytes(6))
    out = tmp_path / "anim.pixelframe.zip"
    assert cli_main(["process", str(src), "--out", str(out), "--fps", "8", "--title", "From CLI"]) == 0
    r = client.post("/api/media/import", files={"file": ("anim.zip", out.read_bytes())})
    assert r.status_code == 201, r.text
    assert r.json()["title"] == "From CLI" and r.json()["fps"] == pytest.approx(8.0)


def test_shuffled_playlist_starts_with_requested_item(client, monkeypatch):
    import pixelframe.playback.manager as manager_mod

    monkeypatch.setattr(manager_mod.random, "shuffle", lambda seq: seq.reverse())
    ids = [wait_ready(client, upload(client, png_bytes(color=(i * 40, 0, 0)), f"s{i}.png")["id"])["id"] for i in range(4)]
    pl = client.post("/api/playlists", json={"name": "S", "shuffle": True, "items": [{"media_id": i} for i in ids]}).json()
    assert pl["shuffle"] is True
    assert client.post(f"/api/playlists/{pl['id']}/play", json={"start_index": 1}).status_code == 202
    st = wait_for(lambda: (s := client.get("/api/playback/status").json())["mode"] == "playlist" and s)
    # Requested item plays first; the rest are shuffled (reversed by the stub).
    assert st["index"] == 0 and st["media_id"] == ids[1] and st["item_count"] == 4
    client.post("/api/playback/next")
    wait_for(lambda: client.get("/api/playback/status").json()["media_id"] == ids[3])
