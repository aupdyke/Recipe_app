"""Application configuration.

All settings can be overridden with environment variables prefixed with
``PIXELFRAME_`` (for example ``PIXELFRAME_DATA_DIR``) or through a ``.env``
file in the working directory.
"""

from __future__ import annotations

import platform
from enum import Enum
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

MATRIX_SIZE = 64


class DisplayDriver(str, Enum):
    AUTO = "auto"
    SIMULATOR = "simulator"
    MATRIX = "matrix"


class ProcessingRole(str, Enum):
    """How much media processing this node is allowed to do.

    ``full``  – images, GIFs and FFmpeg video conversion (development computer).
    ``light`` – images and GIFs only. Video must be converted on a capable
                computer and imported as a processed bundle (Raspberry Pi).
    ``auto``  – ``light`` on a Raspberry Pi, otherwise ``full``.
    """

    AUTO = "auto"
    FULL = "full"
    LIGHT = "light"


def is_raspberry_pi() -> bool:
    model = Path("/proc/device-tree/model")
    try:
        return model.exists() and "raspberry pi" in model.read_text(errors="ignore").lower()
    except OSError:
        return False


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PIXELFRAME_", env_file=".env", extra="ignore")

    # --- storage -----------------------------------------------------------
    data_dir: Path = Field(default=Path(__file__).resolve().parents[2] / "data")
    database_url: str | None = None  # defaults to sqlite in data_dir/database

    # --- server ------------------------------------------------------------
    host: str = "0.0.0.0"
    port: int = 8000
    frontend_dist: Path = Field(default=Path(__file__).resolve().parents[2] / "frontend" / "dist")
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"])

    # --- security ----------------------------------------------------------
    access_password: str | None = None  # enables dashboard login when set
    secret_key: str | None = None  # auto-generated into data_dir if unset
    session_hours: int = 24 * 30
    max_upload_mb: int = 200

    # --- display / playback ------------------------------------------------
    display_driver: DisplayDriver = DisplayDriver.AUTO
    simulator_window: bool = False  # open a Tk window showing the simulated matrix
    mirror_fps: float = 12.0  # max fps of the live preview stream sent to browsers

    # Matrix (hardware) configuration – Adafruit RGB Matrix Bonnet defaults.
    matrix_rows: int = 64
    matrix_cols: int = 64
    matrix_chain_length: int = 1
    matrix_parallel: int = 1
    matrix_hardware_mapping: str = "adafruit-hat"  # "adafruit-hat-pwm" with the GPIO4-GPIO18 jumper
    matrix_gpio_slowdown: int = 2  # Pi Zero 2 W typically needs 2
    matrix_pwm_bits: int = 11
    matrix_pwm_lsb_nanoseconds: int = 130
    matrix_scan_mode: int = 0
    matrix_row_address_type: int = 0
    matrix_multiplexing: int = 0
    matrix_led_rgb_sequence: str = "RGB"
    matrix_panel_type: str = ""
    matrix_limit_refresh_hz: int = 0
    matrix_disable_hardware_pulsing: bool = False  # set True if the sound module is left enabled
    matrix_drop_privileges_user: str = ""  # e.g. "pixelframe"; empty keeps current user

    # --- media processing --------------------------------------------------
    processing_role: ProcessingRole = ProcessingRole.AUTO
    ffmpeg_path: str | None = None
    ffprobe_path: str | None = None
    max_video_seconds: float = 30.0
    max_animation_frames: int = 720
    default_fps: int = 12

    # --- integrations ------------------------------------------------------
    spotify_client_id: str | None = None
    spotify_redirect_uri: str = "http://127.0.0.1:8000/api/integrations/spotify/callback"
    lastfm_api_key: str | None = None
    integration_poll_seconds: float = 5.0

    # --- misc ---------------------------------------------------------------
    generate_samples: bool = True
    log_level: str = "INFO"

    # ----------------------------------------------------------------------
    @property
    def media_dir(self) -> Path:
        return self.data_dir / "media"

    @property
    def originals_dir(self) -> Path:
        return self.media_dir / "originals"

    @property
    def processed_dir(self) -> Path:
        return self.media_dir / "processed"

    @property
    def thumbnails_dir(self) -> Path:
        return self.media_dir / "thumbnails"

    @property
    def playlists_dir(self) -> Path:
        return self.data_dir / "playlists"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def database_dir(self) -> Path:
        return self.data_dir / "database"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def secrets_dir(self) -> Path:
        return self.data_dir / "secrets"

    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite:///{(self.database_dir / 'pixelframe.db').as_posix()}"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def effective_processing_role(self) -> ProcessingRole:
        if self.processing_role is ProcessingRole.AUTO:
            return ProcessingRole.LIGHT if is_raspberry_pi() else ProcessingRole.FULL
        return self.processing_role

    @property
    def effective_display_driver(self) -> DisplayDriver:
        if self.display_driver is DisplayDriver.AUTO:
            return DisplayDriver.MATRIX if is_raspberry_pi() else DisplayDriver.SIMULATOR
        return self.display_driver

    def ensure_directories(self) -> None:
        for path in (
            self.originals_dir,
            self.processed_dir,
            self.thumbnails_dir,
            self.playlists_dir,
            self.cache_dir / "artwork",
            self.database_dir,
            self.logs_dir,
            self.secrets_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()


def platform_summary() -> dict[str, str]:
    return {
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "raspberry_pi": str(is_raspberry_pi()).lower(),
    }
