"""Regulatory parameter sets (qrt/params/<id>.json). Code never hard-codes a regulatory figure."""

from __future__ import annotations

import json
from datetime import date
from functools import lru_cache
from pathlib import Path

import numpy as np

DIR = Path(__file__).resolve().parent / "params"
DEFAULT = "sf_2015_35"


@lru_cache(maxsize=8)
def _load(pid: str) -> str:
    p = DIR / f"{pid}.json"
    if not p.is_file():
        raise ValueError(f"unknown parameter set {pid!r} (have: {', '.join(available())})")
    return p.read_text(encoding="utf-8")


def load(pid: str | None = None) -> dict:
    """A fresh copy of the parameter set (callers may not mutate the cached one)."""
    return json.loads(_load(pid or DEFAULT))


def available() -> list[str]:
    return sorted(p.stem for p in DIR.glob("*.json"))


def sha256(pid: str | None = None) -> str:
    import hashlib

    return hashlib.sha256(_load(pid or DEFAULT).encode("utf-8")).hexdigest()


def matrix(rows, A: float | None = None) -> np.ndarray:
    return np.array([[A if v == "A" else v for v in r] for r in rows], dtype=float)


def matrix_problems(name: str, m: np.ndarray) -> list[str]:
    out = []
    if m.shape[0] != m.shape[1]:
        return [f"{name}: not square"]
    if not np.allclose(m, m.T):
        out.append(f"{name}: not symmetric")
    if not np.allclose(np.diag(m), 1.0):
        out.append(f"{name}: diagonal not 1")
    if np.min(np.linalg.eigvalsh(m)) < -1e-9:
        out.append(f"{name}: not positive semi-definite")
    return out


def check_all(p: dict) -> list[str]:
    probs = []
    probs += matrix_problems("bscr", matrix(p["bscr"]["corr"]))
    for A in (p["market"]["A_if_up"], p["market"]["A_if_down"]):
        probs += matrix_problems(f"market (A={A})", matrix(p["market"]["corr"], A))
    probs += matrix_problems("nonlife", matrix(p["nonlife"]["corr"]))
    probs += matrix_problems("nonlife segments", matrix(p["nonlife"]["segment_corr"]))
    probs += matrix_problems("life", matrix(p["life"]["corr"]))
    probs += matrix_problems("health", matrix(p["health"]["corr"]))
    probs += matrix_problems("health SLT", matrix(p["health"]["slt_corr"]))
    probs += matrix_problems("health segments", matrix(p["health"]["segment_corr"]))
    return sorted(set(probs))


def applies_to(p: dict, as_at: date) -> bool:
    w = p.get("applies_to_as_at") or {}
    lo = date.fromisoformat(w.get("from", "1900-01-01"))
    hi = date.fromisoformat(w.get("to", "2999-12-31"))
    return lo <= as_at <= hi
