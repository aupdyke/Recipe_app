"""Select the display driver for the current environment."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from ..config import DisplayDriver, Settings
from .base import Display
from .simulator import SimulatorDisplay

log = logging.getLogger(__name__)


@dataclass
class DisplaySelection:
    display: Display
    requested: DisplayDriver
    hardware_error: str | None = None

    @property
    def hardware_mode(self) -> bool:
        return self.requested is DisplayDriver.MATRIX

    @property
    def hardware_connected(self) -> bool:
        return self.hardware_mode and self.hardware_error is None and self.display.connected


def create_display(cfg: Settings) -> DisplaySelection:
    """Create and initialise a display.

    In hardware mode a failing matrix falls back to the simulator so the
    dashboard keeps working and reports the hardware error instead of the
    whole service crash-looping.
    """
    driver = cfg.effective_display_driver
    if driver is DisplayDriver.MATRIX:
        from .rpi_matrix import RaspberryPiMatrixDisplay

        matrix = RaspberryPiMatrixDisplay(cfg)
        try:
            matrix.initialize()
            return DisplaySelection(matrix, driver)
        except Exception as exc:  # noqa: BLE001
            log.error("LED matrix unavailable, falling back to simulator: %s", exc)
            sim = SimulatorDisplay(window=False)
            sim.initialize()
            return DisplaySelection(sim, driver, hardware_error=str(exc))

    sim = SimulatorDisplay(window=cfg.simulator_window)
    sim.initialize()
    return DisplaySelection(sim, driver)
