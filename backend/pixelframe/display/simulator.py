"""SimulatorDisplay – an in-memory 64×64 matrix for development computers.

The current framebuffer is mirrored to the web dashboard over a WebSocket
(by the playback engine). Optionally a scaled Tk window shows the output on
the desktop (``PIXELFRAME_SIMULATOR_WINDOW=1``). No GPIO libraries needed.
"""

from __future__ import annotations

import logging
import threading

import numpy as np

from .base import Display

log = logging.getLogger(__name__)

FRAME_BYTES = 64 * 64 * 3


class SimulatorDisplay(Display):
    name = "simulator"

    def __init__(self, window: bool = False, scale: int = 8) -> None:
        super().__init__()
        self._framebuffer = bytearray(FRAME_BYTES)
        self._lock = threading.Lock()
        self._initialized = False
        self._window_enabled = window
        self._scale = scale
        self._window_thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.frames_shown = 0

    @property
    def connected(self) -> bool:
        return self._initialized

    def initialize(self) -> None:
        self._initialized = True
        self._stop.clear()
        if self._window_enabled and self._window_thread is None:
            self._window_thread = threading.Thread(target=self._run_window, name="simulator-window", daemon=True)
            self._window_thread.start()
        log.info("Simulator display initialised (window=%s)", self._window_enabled)

    def display_frame(self, frame: bytes | bytearray | memoryview) -> None:
        if len(frame) != FRAME_BYTES:
            raise ValueError(f"frame must be {FRAME_BYTES} bytes, got {len(frame)}")
        if self._rotation:
            arr = np.frombuffer(frame, dtype=np.uint8).reshape(64, 64, 3)
            frame = np.ascontiguousarray(np.rot90(arr, k=-self._rotation // 90)).tobytes()
        with self._lock:
            self._framebuffer[:] = frame
        self.frames_shown += 1

    def set_brightness(self, percent: int) -> None:
        self._brightness = max(0, min(100, int(percent)))

    def clear(self) -> None:
        with self._lock:
            self._framebuffer[:] = bytes(FRAME_BYTES)

    def shutdown(self) -> None:
        self._stop.set()
        self.clear()
        self._initialized = False

    def snapshot(self, apply_brightness: bool = True) -> bytes:
        """Copy of what the simulated panel currently emits."""
        with self._lock:
            data = bytes(self._framebuffer)
        if apply_brightness and self._brightness < 100:
            arr = np.frombuffer(data, dtype=np.uint8).astype(np.uint16)
            data = (arr * self._brightness // 100).astype(np.uint8).tobytes()
        return data

    # ------------------------------------------------------------------
    def _run_window(self) -> None:  # pragma: no cover - interactive only
        try:
            import tkinter as tk
        except ImportError:
            log.warning("tkinter unavailable – simulator window disabled")
            return
        root = tk.Tk()
        root.title("PIXELFRAME simulator")
        root.configure(bg="#0a0a0a")
        size = 64 * self._scale
        img = tk.PhotoImage(width=64, height=64)
        zoomed = img.zoom(self._scale, self._scale)
        label = tk.Label(root, image=zoomed, bg="#0a0a0a", bd=0)
        label.pack(padx=12, pady=12)
        root.geometry(f"{size + 24}x{size + 24}")

        def refresh() -> None:
            nonlocal zoomed
            if self._stop.is_set():
                root.destroy()
                return
            data = self.snapshot()
            rows = []
            for y in range(64):
                off = y * 192
                rows.append("{" + " ".join(
                    f"#{data[off + x * 3]:02x}{data[off + x * 3 + 1]:02x}{data[off + x * 3 + 2]:02x}" for x in range(64)
                ) + "}")
            img.put(" ".join(rows))
            zoomed = img.zoom(self._scale, self._scale)
            label.configure(image=zoomed)
            root.after(50, refresh)

        refresh()
        root.mainloop()
