"""Frame transitions (fade / slide / wipe) composed into a reusable buffer."""

from __future__ import annotations

import numpy as np

SIZE = 64


class TransitionCompositor:
    def __init__(self) -> None:
        self._out = np.zeros((SIZE, SIZE, 3), dtype=np.uint8)
        self._fa = np.zeros((SIZE, SIZE, 3), dtype=np.float32)

    def compose(self, kind: str, a: np.ndarray, b: np.ndarray, p: float) -> np.ndarray:
        """Blend from frame ``a`` to frame ``b`` at progress ``p`` (0..1)."""
        p = float(min(1.0, max(0.0, p)))
        # Ease in-out for a softer look
        e = p * p * (3.0 - 2.0 * p)
        out = self._out
        if kind == "fade":
            np.multiply(a, 1.0 - e, out=self._fa, casting="unsafe")
            self._fa += b * e
            out[:] = self._fa.astype(np.uint8)
        elif kind == "slide":
            off = int(round(e * SIZE))
            out[:, : SIZE - off] = a[:, off:]
            out[:, SIZE - off :] = b[:, : off]
        elif kind == "wipe":
            col = int(round(e * SIZE))
            out[:, :col] = b[:, :col]
            out[:, col:] = a[:, col:]
        else:
            out[:] = b
        return out
