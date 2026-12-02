"""Procedural spinning-vinyl renderer.

Everything is generated with NumPy – no downloaded animation. Geometry
(radius/angle per pixel, groove texture, static light reflection) is
precomputed once; each frame only rotates lookups, which costs well under a
millisecond on a Pi Zero 2 W.
"""

from __future__ import annotations

import math

import numpy as np

SIZE = 64
CENTER = (SIZE - 1) / 2.0


class VinylRenderer:
    def __init__(
        self,
        label: bytes | None = None,
        rpm: float = 33.3,
        show_progress: bool = True,
        record_radius: float = 29.5,
        label_radius: float = 13.0,
        accent: tuple[int, int, int] = (235, 235, 235),
    ) -> None:
        self.rpm = rpm
        self.show_progress = show_progress
        self.record_radius = record_radius
        self.label_radius = label_radius
        self.accent = np.array(accent, dtype=np.float32)
        self.progress: float | None = None  # 0..1

        ys, xs = np.mgrid[0:SIZE, 0:SIZE].astype(np.float32)
        self._dx = xs - CENTER
        self._dy = ys - CENTER
        self._r = np.sqrt(self._dx**2 + self._dy**2)
        self._theta = np.arctan2(self._dy, self._dx)

        self._record_mask = (self._r <= record_radius) & (self._r > label_radius)
        self._label_mask = self._r <= label_radius
        self._hole_mask = self._r <= 1.0
        # Anti-aliased record edge
        self._edge_alpha = np.clip(record_radius + 0.5 - self._r, 0.0, 1.0)

        self._build_static_layers()
        self.set_label(label)
        self._out = np.zeros((SIZE, SIZE, 3), dtype=np.uint8)

    # ------------------------------------------------------------------
    def _build_static_layers(self) -> None:
        rng = np.random.default_rng(7)
        r = self._r
        # Concentric grooves: fine ring modulation + a few wider "track gaps".
        rings = 0.5 + 0.5 * np.sin(r * 2.9)
        gaps = ((np.abs(((r - self.label_radius) % 5.5) - 5.2) < 0.45) & self._record_mask).astype(np.float32)
        self._groove_base = 30.0 + 12.0 * rings - 12.0 * gaps

        # Angular texture that rotates with the record (dust / pressing variation).
        self._tex_bins = 90
        self._groove_tex = rng.normal(0.0, 4.0, size=(int(self.record_radius) + 2, self._tex_bins)).astype(np.float32)
        self._r_idx = np.clip(r.astype(np.int32), 0, self._groove_tex.shape[0] - 1)

        # Static reflection: light from upper-left, two opposite highlight lobes.
        light = np.cos(2.0 * (self._theta - math.radians(-135)))
        lobe = np.clip(light, 0.0, 1.0) ** 6
        radial = np.clip((r - self.label_radius) / (self.record_radius - self.label_radius), 0.0, 1.0)
        self._highlight = (70.0 * lobe * (0.35 + 0.65 * radial)).astype(np.float32)

        # Progress ring (outside the record).
        self._ring_mask = (r > self.record_radius + 0.8) & (r <= self.record_radius + 2.3)
        # Angle measured clockwise from 12 o'clock, 0..1
        self._ring_pos = ((np.arctan2(self._dx, -self._dy) / (2 * math.pi)) % 1.0).astype(np.float32)

    def set_label(self, label: bytes | None) -> None:
        if label is None:
            self._label = self._default_label()
        else:
            self._label = np.frombuffer(label, dtype=np.uint8).reshape(SIZE, SIZE, 3).astype(np.float32)
        # Label area maps the full artwork square onto the label circle.
        self._label_scale = (SIZE / 2.0) / self.label_radius

    def _default_label(self) -> np.ndarray:
        lab = np.zeros((SIZE, SIZE, 3), dtype=np.float32)
        ys, xs = np.mgrid[0:SIZE, 0:SIZE].astype(np.float32)
        d = np.sqrt((xs - CENTER) ** 2 + (ys - CENTER) ** 2)
        lab[:] = (196, 64, 52)
        lab[(d > 24) & (d < 27)] = (238, 200, 160)
        lab[(np.abs(ys - CENTER) < 2.2) & (d < 20)] = (238, 200, 160)
        return lab

    # ------------------------------------------------------------------
    def render(self, t: float) -> np.ndarray:
        """Render the record at time ``t`` seconds. Returns a reused uint8 array."""
        phi = (t * self.rpm / 60.0) * 2.0 * math.pi
        out = np.zeros((SIZE, SIZE, 3), dtype=np.float32)

        # Grooves (rotating texture + static rings + static highlight)
        bins = (((self._theta - phi) / (2 * math.pi)) % 1.0 * self._tex_bins).astype(np.int32) % self._tex_bins
        tex = self._groove_tex[self._r_idx, bins]
        groove = self._groove_base + tex + self._highlight
        rec = self._record_mask
        out[rec] = groove[rec, None] * np.array([1.0, 1.0, 1.08], dtype=np.float32)

        # Rotating label: sample artwork at the inverse-rotated coordinate.
        c, s = math.cos(-phi), math.sin(-phi)
        u = (self._dx * c - self._dy * s) * self._label_scale + CENTER
        v = (self._dx * s + self._dy * c) * self._label_scale + CENTER
        ui = np.clip(np.rint(u).astype(np.int32), 0, SIZE - 1)
        vi = np.clip(np.rint(v).astype(np.int32), 0, SIZE - 1)
        lab = self._label_mask
        out[lab] = self._label[vi[lab], ui[lab]] * 0.92 + self._highlight[lab, None] * 0.25
        out[self._hole_mask] = 4.0

        # Anti-aliased outer edge
        out *= np.where(self._r > self.record_radius - 0.5, self._edge_alpha, 1.0)[..., None]

        if self.show_progress and self.progress is not None:
            ring = self._ring_mask
            filled = ring & (self._ring_pos <= self.progress)
            out[ring] = 26.0
            out[filled] = self.accent * 0.8

        np.clip(out, 0, 255, out=out)
        self._out[:] = out.astype(np.uint8)
        return self._out

    def render_bytes(self, t: float) -> bytes:
        return self.render(t).tobytes()
