from __future__ import annotations

import io
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from pixelframe.config import DisplayDriver, ProcessingRole, Settings
from pixelframe.main import create_app

CLIENT_HEADERS = {"X-PixelFrame-Client": "tests"}


@pytest.fixture
def cfg(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        generate_samples=False,
        display_driver=DisplayDriver.SIMULATOR,
        processing_role=ProcessingRole.FULL,
        frontend_dist=tmp_path / "no-frontend",
        integration_poll_seconds=0.2,
        max_upload_mb=5,
    )


@pytest.fixture
def client(cfg: Settings) -> Iterator[TestClient]:
    app = create_app(cfg)
    with TestClient(app, headers=CLIENT_HEADERS) as c:
        yield c


def png_bytes(size: tuple[int, int] = (300, 200), color: str = "navy") -> bytes:
    img = Image.new("RGB", size, color)
    ImageDraw.Draw(img).ellipse((size[0] // 4, size[1] // 4, size[0] * 3 // 4, size[1] * 3 // 4), fill="orange")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def gif_bytes(n: int = 6, durations: list[int] | None = None, size: tuple[int, int] = (100, 80)) -> bytes:
    frames = [Image.new("RGB", size, (i * 40 % 256, 30, 255 - i * 40 % 256)) for i in range(n)]
    buf = io.BytesIO()
    frames[0].save(buf, "GIF", save_all=True, append_images=frames[1:], duration=durations or 100, loop=0)
    return buf.getvalue()


def upload(client: TestClient, data: bytes, name: str, **form: str) -> dict:
    r = client.post("/api/media/upload", files={"file": (name, data)}, data=form)
    assert r.status_code == 202, r.text
    return r.json()


def wait_ready(client: TestClient, media_id: str, timeout: float = 30.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        m = client.get(f"/api/media/{media_id}").json()
        if m["processing_status"] in ("ready", "error"):
            return m
        time.sleep(0.05)
    raise AssertionError("processing timed out")


def wait_for(predicate, timeout: float = 5.0, interval: float = 0.05):  # type: ignore[no-untyped-def]
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    raise AssertionError("condition not met in time")
