"""Square-root aggregation with a correlation matrix, the standard formula's one operation."""

from __future__ import annotations

import numpy as np


def aggregate(values, corr) -> float:
    v = np.asarray([0.0 if x is None else float(x) for x in values])
    c = np.asarray(corr, dtype=float)
    return float(np.sqrt(max(float(v @ c @ v), 0.0)))


def pos(x) -> float:
    """A capital requirement is never negative: max(x, 0)."""
    return max(float(x), 0.0)
