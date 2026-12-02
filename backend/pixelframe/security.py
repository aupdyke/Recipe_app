"""Local-network security: optional access password, sessions, CSRF guard.

* ``PIXELFRAME_ACCESS_PASSWORD`` set  → every ``/api`` route (except health,
  auth and the OAuth callback) needs a signed session cookie or a
  ``Bearer`` token obtained from ``POST /api/auth/login``.
* All state-changing requests must carry ``X-PixelFrame-Client`` – browsers
  cannot add custom headers cross-site without a CORS pre-flight, which we
  do not grant, so drive-by CSRF from other websites is blocked.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from .config import Settings

COOKIE_NAME = "pixelframe_session"
CLIENT_HEADER = "x-pixelframe-client"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
PUBLIC_PATHS = {
    "/api/health",
    "/api/auth/login",
    "/api/auth/status",
    "/api/auth/logout",
    "/api/integrations/spotify/callback",
}


def load_secret(cfg: Settings) -> str:
    if cfg.secret_key:
        return cfg.secret_key
    path: Path = cfg.secrets_dir / "secret.key"
    if path.exists():
        return path.read_text().strip()
    path.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_urlsafe(48)
    path.write_text(key)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return key


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


class SessionSigner:
    def __init__(self, secret: str, password: str | None, hours: int) -> None:
        self._key = hashlib.sha256(("pixelframe-session:" + secret).encode()).digest()
        # Changing the password invalidates every existing session.
        self._pw_tag = hashlib.sha256((password or "").encode()).hexdigest()[:16]
        self._ttl = hours * 3600

    def issue(self) -> str:
        body = _b64(json.dumps({"exp": int(time.time()) + self._ttl, "pw": self._pw_tag, "n": secrets.token_hex(4)}).encode())
        sig = _b64(hmac.new(self._key, body.encode(), hashlib.sha256).digest())
        return f"{body}.{sig}"

    def verify(self, token: str | None) -> bool:
        if not token or "." not in token:
            return False
        body, sig = token.rsplit(".", 1)
        expected = _b64(hmac.new(self._key, body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            return False
        try:
            data = json.loads(_unb64(body))
        except (ValueError, json.JSONDecodeError):
            return False
        return data.get("pw") == self._pw_tag and int(data.get("exp", 0)) > time.time()


def check_password(configured: str | None, supplied: str) -> bool:
    if not configured:
        return True
    return hmac.compare_digest(
        hashlib.sha256(configured.encode()).digest(), hashlib.sha256(supplied.encode()).digest()
    )


def request_token(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get(COOKIE_NAME)


class SecurityMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, cfg: Settings, signer: SessionSigner) -> None:  # type: ignore[no-untyped-def]
        super().__init__(app)
        self.cfg = cfg
        self.signer = signer

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path
        if path.startswith("/api") or path.startswith("/ws"):
            if request.method not in SAFE_METHODS and path not in PUBLIC_PATHS - {"/api/auth/login"}:
                if not request.headers.get(CLIENT_HEADER):
                    return JSONResponse({"detail": "Missing X-PixelFrame-Client header"}, status_code=403)
            if self.cfg.access_password and path not in PUBLIC_PATHS and not path.startswith("/ws"):
                if not self.signer.verify(request_token(request)):
                    return JSONResponse({"detail": "Authentication required"}, status_code=401)
        return await call_next(request)
