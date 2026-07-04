"""One-Euro filter — low-lag smoothing for the crop path.

http://cristal.univ-lille.fr/~casiez/1euro/  (standard formulation)
"""

from __future__ import annotations

import math


class OneEuroFilter:
    def __init__(
        self, *, min_cutoff: float = 0.8, beta: float = 0.004, d_cutoff: float = 1.0
    ) -> None:
        self.min_cutoff = min_cutoff
        self.beta = beta
        self.d_cutoff = d_cutoff
        self._prev_t: float | None = None
        self._prev_x: float | None = None
        self._prev_dx = 0.0

    @staticmethod
    def _alpha(cutoff: float, dt: float) -> float:
        tau = 1.0 / (2.0 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def __call__(self, t: float, x: float) -> float:
        if self._prev_t is None or self._prev_x is None:
            self._prev_t, self._prev_x = t, x
            return x
        dt = max(1e-6, t - self._prev_t)

        dx = (x - self._prev_x) / dt
        a_d = self._alpha(self.d_cutoff, dt)
        dx_hat = a_d * dx + (1 - a_d) * self._prev_dx

        cutoff = self.min_cutoff + self.beta * abs(dx_hat)
        a = self._alpha(cutoff, dt)
        x_hat = a * x + (1 - a) * self._prev_x

        self._prev_t, self._prev_x, self._prev_dx = t, x_hat, dx_hat
        return x_hat

    def reset(self) -> None:
        self._prev_t = self._prev_x = None
        self._prev_dx = 0.0
