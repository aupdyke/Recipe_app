"""Encrypted token store.

OAuth tokens never go into SQLite. They are encrypted with Fernet
(AES-128-CBC + HMAC) using a key derived from the instance secret and saved
to ``data/secrets/tokens.json`` (mode 0600). The database only keeps an
opaque ``token_reference``.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import threading
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken


class TokenStore:
    def __init__(self, path: Path, secret: str) -> None:
        self._path = path
        key = base64.urlsafe_b64encode(hashlib.sha256(("pixelframe-tokens:" + secret).encode()).digest())
        self._fernet = Fernet(key)
        self._lock = threading.Lock()

    def _read(self) -> dict[str, str]:
        if not self._path.exists():
            return {}
        try:
            return json.loads(self._path.read_text())
        except (OSError, json.JSONDecodeError):
            return {}

    def _write(self, data: dict[str, str]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(self._path)

    def put(self, payload: dict[str, Any], reference: str | None = None) -> str:
        ref = reference or secrets.token_hex(12)
        token = self._fernet.encrypt(json.dumps(payload).encode()).decode()
        with self._lock:
            data = self._read()
            data[ref] = token
            self._write(data)
        return ref

    def get(self, reference: str | None) -> dict[str, Any] | None:
        if not reference:
            return None
        with self._lock:
            token = self._read().get(reference)
        if not token:
            return None
        try:
            return json.loads(self._fernet.decrypt(token.encode()))
        except (InvalidToken, json.JSONDecodeError):
            return None

    def delete(self, reference: str | None) -> None:
        if not reference:
            return
        with self._lock:
            data = self._read()
            if data.pop(reference, None) is not None:
                self._write(data)
