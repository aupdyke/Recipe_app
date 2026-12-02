"""Run the server: ``python -m pixelframe``."""

from __future__ import annotations

import uvicorn

from .config import get_settings


def main() -> None:
    cfg = get_settings()
    uvicorn.run(
        "pixelframe.main:create_app",
        factory=True,
        host=cfg.host,
        port=cfg.port,
        log_level=cfg.log_level.lower(),
        # One worker: only one process may own the LED matrix.
        workers=1,
        ws_ping_interval=20,
    )


if __name__ == "__main__":
    main()
