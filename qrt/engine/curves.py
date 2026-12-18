"""Risk-free curves, the interest-rate shocks of DR Art 166-167, discounting and z-spreads.

Rates are annual-compounding spot rates at integer maturities (EIOPA). At a fractional time t the rate is
interpolated linearly in maturity; below the first maturity the first rate applies, beyond the last the last.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

import numpy as np


def round_half_up(x, decimals: int) -> np.ndarray:
    """Round as Excel's ROUND does: on the 15-significant-digit decimal value, halves away from zero.

    np.round works on the binary value, so 0.04545 * 1.7 = 0.077265 (stored as 0.07726499...) gives 0.07726 there and
    0.07727 in Excel and in the second floor.
    """
    q = Decimal(1).scaleb(-decimals)
    f = np.vectorize(lambda v: float(Decimal(f"{v:.15g}").quantize(q, rounding=ROUND_HALF_UP)), otypes=[float])
    return f(np.asarray(x, dtype=float))


class Curve:
    def __init__(self, maturities, rates):
        m = np.asarray(maturities, dtype=float)
        r = np.asarray(rates, dtype=float)
        o = np.argsort(m)
        self.m, self.r = m[o], r[o]

    def rate(self, t) -> np.ndarray:
        return np.interp(np.asarray(t, dtype=float), self.m, self.r)

    def shocked(self, shock: dict, direction: str) -> "Curve":
        s = np.interp(self.m, shock["maturities"], shock[direction])  # flat outside [1, 90]
        if direction == "up":
            r = self.r + np.maximum(self.r * s, shock["up_min_absolute"])
        else:
            r = np.where(self.r > 0, self.r * (1.0 - s), self.r)
        d = shock.get("round_shocked_rates")
        if d is not None:
            r = round_half_up(r, int(d))
        return Curve(self.m, r)


def pv(t, cf, rates, z: float = 0.0) -> float:
    t = np.asarray(t, dtype=float)
    return float(np.sum(np.asarray(cf, dtype=float) * (1.0 + np.asarray(rates) + z) ** (-t)))


def z_spread(t, cf, rates, target: float) -> float | None:
    """Constant spread z over the curve so that pv(t, cf, rates, z) = target; None when there is none."""
    t = np.asarray(t, dtype=float)
    cf = np.asarray(cf, dtype=float)
    if target <= 0 or np.any(cf < 0) or cf.sum() <= 0:
        return None
    lo, hi = -0.5, 2.0
    f = lambda z: pv(t, cf, rates, z) - target  # noqa: E731  (decreasing in z)
    if f(lo) < 0 or f(hi) > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        if f(mid) > 0:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-12:
            break
    return (lo + hi) / 2


def effective_duration(t, cf, rates, z: float) -> float:
    """Modified (effective) duration from a +-1bp parallel move of the discount rate."""
    h = 1e-4
    p0 = pv(t, cf, rates, z)
    if p0 <= 0:
        return float("nan")
    return (pv(t, cf, rates, z - h) - pv(t, cf, rates, z + h)) / (2 * h * p0)
