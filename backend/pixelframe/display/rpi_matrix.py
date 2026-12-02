"""RaspberryPiMatrixDisplay – drives a 64×64 HUB75 panel via rpi-rgb-led-matrix.

Hardware notes (Adafruit RGB Matrix Bonnet / HAT):

* ``hardware_mapping="adafruit-hat"``. The Bonnet does NOT use the library's
  default ("regular") GPIO mapping. Use ``"adafruit-hat-pwm"`` only if the
  GPIO4↔GPIO18 jumper has been soldered (reduces flicker).
* 64×64 panels are 1:32 scan and need the **E** address line. On the Bonnet,
  bridge the "E" solder jumper to pin 8 (most panels) or 16, matching your panel.
* The on-board sound module conflicts with the hardware pulse generator;
  disable it (``dtparam=audio=off``) or set
  ``PIXELFRAME_MATRIX_DISABLE_HARDWARE_PULSING=true``.
* Pi Zero 2 W typically needs ``gpio_slowdown=2``.

The library refreshes the panel from its own C++ thread; Python only hands
over complete frames with ``SwapOnVSync``, so refresh is not GIL-bound.
"""

from __future__ import annotations

import logging
from typing import Any

from PIL import Image

from ..config import Settings
from .base import Display

log = logging.getLogger(__name__)

FRAME_BYTES = 64 * 64 * 3


class MatrixUnavailableError(RuntimeError):
    pass


def build_options(cfg: Settings, options_cls: Any) -> Any:
    """Translate PIXELFRAME settings to ``RGBMatrixOptions`` (isolated for testing)."""
    o = options_cls()
    o.rows = cfg.matrix_rows
    o.cols = cfg.matrix_cols
    o.chain_length = cfg.matrix_chain_length
    o.parallel = cfg.matrix_parallel
    o.hardware_mapping = cfg.matrix_hardware_mapping
    o.gpio_slowdown = cfg.matrix_gpio_slowdown
    o.pwm_bits = cfg.matrix_pwm_bits
    o.pwm_lsb_nanoseconds = cfg.matrix_pwm_lsb_nanoseconds
    o.scan_mode = cfg.matrix_scan_mode
    o.row_address_type = cfg.matrix_row_address_type
    o.multiplexing = cfg.matrix_multiplexing
    o.led_rgb_sequence = cfg.matrix_led_rgb_sequence
    if cfg.matrix_panel_type:
        o.panel_type = cfg.matrix_panel_type
    if cfg.matrix_limit_refresh_hz:
        o.limit_refresh_rate_hz = cfg.matrix_limit_refresh_hz
    o.disable_hardware_pulsing = cfg.matrix_disable_hardware_pulsing
    o.show_refresh_rate = False
    if cfg.matrix_drop_privileges_user:
        # Supported by recent rpi-rgb-led-matrix builds.
        if hasattr(o, "drop_priv_user"):
            o.drop_priv_user = cfg.matrix_drop_privileges_user
            o.drop_priv_group = cfg.matrix_drop_privileges_user
        o.drop_privileges = True
    else:
        o.drop_privileges = False
    return o


class RaspberryPiMatrixDisplay(Display):
    name = "rpi-rgb-led-matrix"

    def __init__(self, cfg: Settings) -> None:
        super().__init__()
        self._cfg = cfg
        self._matrix: Any = None
        self._canvas: Any = None
        self._last: bytes = bytes(FRAME_BYTES)
        self._image = Image.new("RGB", (64, 64))

    @property
    def connected(self) -> bool:
        return self._matrix is not None

    def initialize(self) -> None:
        try:
            from rgbmatrix import RGBMatrix, RGBMatrixOptions  # type: ignore[import-not-found]
        except ImportError as exc:
            raise MatrixUnavailableError(
                "rgbmatrix Python binding not installed. Run deploy/install_pi.sh on the Raspberry Pi."
            ) from exc
        options = build_options(self._cfg, RGBMatrixOptions)
        try:
            self._matrix = RGBMatrix(options=options)
        except Exception as exc:  # noqa: BLE001 - library raises plain exceptions
            raise MatrixUnavailableError(f"Could not initialise LED matrix: {exc}") from exc
        self._matrix.brightness = self._brightness
        self._canvas = self._matrix.CreateFrameCanvas()
        log.info("LED matrix initialised (%dx%d, mapping=%s)", self.width, self.height, options.hardware_mapping)

    def display_frame(self, frame: bytes | bytearray | memoryview) -> None:
        if self._matrix is None:
            return
        if len(frame) != FRAME_BYTES:
            raise ValueError(f"frame must be {FRAME_BYTES} bytes")
        self._last = bytes(frame)
        self._image.frombytes(self._last)
        img = self._image
        if self._rotation:
            img = img.rotate(-self._rotation, expand=False)
        self._canvas.SetImage(img)  # binding's fast path (unsafe=True default) for RGB images
        self._canvas = self._matrix.SwapOnVSync(self._canvas)

    def set_brightness(self, percent: int) -> None:
        self._brightness = max(0, min(100, int(percent)))
        if self._matrix is not None:
            self._matrix.brightness = self._brightness
            self.display_frame(self._last)  # brightness applies when pixels are written

    def clear(self) -> None:
        if self._matrix is None:
            return
        self._last = bytes(FRAME_BYTES)
        self._canvas.Clear()
        self._canvas = self._matrix.SwapOnVSync(self._canvas)

    def shutdown(self) -> None:
        if self._matrix is not None:
            try:
                self._matrix.Clear()
            finally:
                self._matrix = None
                self._canvas = None

