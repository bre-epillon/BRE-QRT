"""The data folder and the layout of a reporting period inside it.

Data folder, highest precedence first: --data DIR, the QRT_DATA environment variable, data_dir in qrt.toml
at the repository root (git-ignored; copy qrt.example.toml), ~/qrt-data. Never inside the repository.

    <data>/periods/<period>/
        raw/                   files as received from Finance, EIOPA, UW, the second floor (never modified)
        prepare/               the scripts that turned raw/ into inputs/ (kept as evidence)
        inputs/                the input tables of the contract (period.json + CSV), see qrt.tables
        runs/<run_id>/         one immutable folder per run
        latest/                copy of the newest successful run
        scenarios/<name>/<run_id>/   what-if runs against the base inputs
    <data>/runs.jsonl          append-only log of every run, scenario and error
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_PERIOD = re.compile(r"^[0-9]{4}(Q[1-4]|-[0-9]{2}(-[0-9]{2})?)?([_-][A-Za-z0-9]+)*$")


def _read_toml() -> dict:
    p = Path(os.getenv("QRT_CONFIG") or ROOT / "qrt.toml")
    if not p.is_file():
        return {}
    with p.open("rb") as f:
        return tomllib.load(f)


def data_dir() -> Path:
    d = os.getenv("QRT_DATA") or _read_toml().get("data_dir") or "~/qrt-data"
    return Path(os.path.expandvars(os.path.expanduser(str(d)))).resolve()


def check_period(name: str) -> str:
    name = (name or "").strip()
    if not _PERIOD.match(name):
        raise ValueError(f"period {name!r}: use e.g. 2026Q4, 2026-12 or 2026Q4_draft")
    return name


@dataclass(frozen=True)
class Period:
    name: str
    root: Path

    @property
    def raw(self) -> Path:
        return self.root / "raw"

    @property
    def prepare(self) -> Path:
        return self.root / "prepare"

    @property
    def inputs(self) -> Path:
        return self.root / "inputs"

    @property
    def runs(self) -> Path:
        return self.root / "runs"

    @property
    def latest(self) -> Path:
        return self.root / "latest"

    @property
    def scenarios(self) -> Path:
        return self.root / "scenarios"


def period(name: str, data: Path | None = None) -> Period:
    return Period(check_period(name), (data or data_dir()) / "periods" / check_period(name))


def periods(data: Path | None = None) -> list[str]:
    base = (data or data_dir()) / "periods"
    return sorted(p.name for p in base.iterdir() if p.is_dir()) if base.is_dir() else []
