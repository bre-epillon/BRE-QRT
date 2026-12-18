"""Python API for analyses and other tools. Figures come from the engine, never typed by hand.

    from qrt import api
    inp = api.inputs("2026Q4")            # checked input tables
    res = api.compute("2026Q4")           # engine result (nodes, details, facts, checks), nothing written
    doc = api.latest("2026Q4")            # results.json of the latest run
    api.run("2026Q4")                     # a full run, writes a run folder
"""

from __future__ import annotations

import json

import pandas as pd

from . import config, inputs as I
from .engine import compute as _compute
from .run import resolve_run, run  # noqa: F401
from .scenario import apply, delta, run_scenarios  # noqa: F401


def inputs(period: str) -> I.Inputs:
    return I.load(config.period(period).inputs)


def compute(period: str):
    inp = inputs(period)
    if I.status_of(inp.checks) == "fail":
        raise ValueError("inputs fail their checks: " + "; ".join(c["detail"] for c in inp.checks if c["status"] == "fail"))
    return _compute(inp)


def latest(period: str, run_id: str | None = None) -> dict:
    return json.loads((resolve_run(period, run_id) / "results.json").read_text(encoding="utf-8"))


def nodes(period: str, run_id: str | None = None) -> pd.DataFrame:
    return pd.DataFrame(latest(period, run_id)["nodes"])
