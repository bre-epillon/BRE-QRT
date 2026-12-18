"""Credit quality steps from ECAI ratings (S&P / Fitch / AM Best / Moody's long-term scales).

AAA/Aaa 0, AA/Aa 1, A 2, BBB/Baa 3, BB/Ba 4, B 5, CCC/Caa and below 6. Modifiers (+, -, 1, 2, 3) do not
change the step. Several ratings: the second best (with two, the higher step), DR Art 4(5).
"""

from __future__ import annotations

import math
import re

_STEP = {"AAA": 0, "AA": 1, "A": 2, "BBB": 3, "BAA": 3, "BB": 4, "BA": 4, "B": 5,
         "CCC": 6, "CAA": 6, "CC": 6, "CA": 6, "C": 6, "D": 6, "SD": 6, "RD": 6}
_UNRATED = {"", "NR", "N/R", "UNRATED", "WR", "NA", "N/A", "-", "NONE"}


def cqs_of(rating) -> int | None:
    """CQS of one rating string, or None when not rated / not recognised."""
    if rating is None or (isinstance(rating, float) and math.isnan(rating)):
        return None
    s = str(rating).strip().upper()
    s = re.sub(r"\(.*?\)", "", s).strip()
    if s in _UNRATED:
        return None
    s = re.sub(r"(\+|-|[123])$", "", s).strip()
    return _STEP.get(s)


def cqs_from_ratings(*ratings) -> int | None:
    steps = sorted(c for c in (cqs_of(r) for r in ratings) if c is not None)
    if not steps:
        return None
    return steps[0] if len(steps) == 1 else steps[1]
