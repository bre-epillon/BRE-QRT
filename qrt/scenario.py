"""What-if runs: change the base inputs in memory, recompute, report the change node by node.

A spec is a JSON file with one scenario, or {"scenarios": [...]} for several:

    {"name": "bund_to_alphabet", "description": "...", "changes": [
        {"op": "remove_rows", "table": "assets", "where": {"asset_id": "DE0001"}},
        {"op": "add_rows", "table": "assets", "rows": [{"asset_id": "XS1", "asset_class": "corp_bond", ...}]},
        {"op": "set", "table": "assets", "where": {"asset_id": "XS0005"}, "values": {"market_value_eur": 5000000}},
        {"op": "scale", "table": "prem_res_volumes", "where": {"view": "net"}, "columns": ["premium_next12_eur"], "factor": 1.1},
        {"op": "set_scalar", "key": "equity_symmetric_adjustment", "value": 0.05, "source": "stress"}]}

`where` matches columns by equality (a list means any of). The base inputs are never written to.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd

from . import config, inputs as I
from .engine import compute
from .results import jsonable
from .run import base_manifest, log, new_run_id, write_outputs
from .tables import TABLE_BY_NAME

OPS = ("remove_rows", "add_rows", "set", "scale", "set_scalar")
_NAME = re.compile(r"^[A-Za-z0-9_\-]{1,60}$")


def _mask(df: pd.DataFrame, where: dict | None) -> pd.Series:
    m = pd.Series(True, index=df.index)
    for col, val in (where or {}).items():
        if col not in df:
            raise ValueError(f"where: no column {col!r}")
        vals = val if isinstance(val, list) else [val]
        m &= df[col].astype("string").isin([str(v) for v in vals])
    return m


def apply(inp: I.Inputs, changes: list[dict]) -> tuple[I.Inputs, list[str]]:
    meta = json.loads(json.dumps(inp.meta))
    tabs = {k: v.copy() for k, v in inp.tables.items()}
    log_ = []
    for ch in changes:
        op = ch.get("op")
        if op not in OPS:
            raise ValueError(f"unknown op {op!r} (use {', '.join(OPS)})")
        if op == "set_scalar":
            sc = tabs.get("scalars", pd.DataFrame(columns=["key", "value", "source"]))
            sc = sc[sc["key"] != ch["key"]]
            sc = pd.concat([sc, pd.DataFrame([{"key": ch["key"], "value": ch["value"], "source": ch.get("source", "scenario")}])],
                           ignore_index=True)
            tabs["scalars"] = sc
            log_.append(f"scalar {ch['key']} = {ch['value']}")
            continue
        name = ch["table"]
        if name not in TABLE_BY_NAME:
            raise ValueError(f"unknown table {name!r}")
        df = tabs.get(name, inp.table(name))
        if op == "remove_rows":
            m = _mask(df, ch.get("where"))
            if not m.any():
                raise ValueError(f"remove_rows on {name}: no row matches {ch.get('where')}")
            tabs[name] = df[~m]
            log_.append(f"{name}: removed {int(m.sum())} row(s) {ch.get('where')}")
        elif op == "add_rows":
            add = pd.DataFrame(ch["rows"])
            if "source" not in add:
                add["source"] = "scenario"
            tabs[name] = pd.concat([df, add], ignore_index=True)
            log_.append(f"{name}: added {len(add)} row(s)")
        elif op == "set":
            m = _mask(df, ch.get("where"))
            if not m.any():
                raise ValueError(f"set on {name}: no row matches {ch.get('where')}")
            df = df.copy().astype(object)
            for col, val in ch["values"].items():
                df.loc[m, col] = val
            tabs[name] = df
            log_.append(f"{name}: set {ch['values']} on {int(m.sum())} row(s)")
        elif op == "scale":
            m = _mask(df, ch.get("where"))
            df = df.copy()
            for col in ch["columns"]:
                df.loc[m, col] = df.loc[m, col].astype(float) * float(ch["factor"])
            tabs[name] = df
            log_.append(f"{name}: {', '.join(ch['columns'])} x {ch['factor']} on {int(m.sum())} row(s)")
    return I.from_tables(meta, tabs), log_


def delta(base, scen) -> pd.DataFrame:
    b = {n["node"]: n for n in base.nodes}
    rows = []
    for n in scen.nodes:
        for v in ("gross", "net"):
            x, y = (b.get(n["node"]) or {}).get(v), n[v]
            if x is None and y is None:
                continue
            rows.append({"node": n["node"], "label": n["label"], "level": n["level"], "view": v, "base": x, "scenario": y,
                         "delta": None if x is None or y is None else y - x})
    return pd.DataFrame(rows)


def specs_of(spec: dict) -> list[dict]:
    items = spec["scenarios"] if "scenarios" in spec else [spec]
    for s in items:
        if not _NAME.match(str(s.get("name", ""))):
            raise ValueError(f"scenario name {s.get('name')!r}: letters, digits, _ and - only")
    return items


def run_scenarios(period: str, spec_path: Path, data: Path | None = None) -> dict:
    data = data or config.data_dir()
    per = config.period(period, data)
    spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    base_inp = I.load(per.inputs)
    if I.status_of(base_inp.checks) == "fail":
        return {"ok": False, "status": "fail", "stage": "base inputs", "checks": [c for c in base_inp.checks if c["status"] == "fail"]}
    base = compute(base_inp)
    out = {"ok": True, "status": "ok", "base": {"scr": base.value("scr"), "ratio": base.value("ratio")}, "scenarios": []}
    for s in specs_of(spec):
        inp, applied = apply(base_inp, s.get("changes", []))
        inp.files = base_inp.files
        fails = [c for c in inp.checks if c["status"] == "fail"]
        if fails:
            out["scenarios"].append({"name": s["name"], "ok": False, "status": "fail", "applied": applied, "checks": fails})
            out["ok"], out["status"] = False, "fail"
            continue
        res = compute(inp)
        d = delta(base, res)
        sdir = per.scenarios / s["name"]
        rid = new_run_id(sdir)
        man = base_manifest(per, base_inp, rid, kind="scenario")
        man["scenario"] = {"name": s["name"], "description": s.get("description"), "changes": s.get("changes", []),
                           "applied": applied, "spec_file": str(spec_path)}
        man = write_outputs(sdir / rid, inp, res, None, man, f"QRT {period} - scenario {s['name']}")
        d.to_csv(sdir / rid / "delta.csv", index=False)
        (sdir / rid / "spec.json").write_text(json.dumps(s, indent=1), encoding="utf-8")
        log(data, kind="scenario", period=period, scenario=s["name"], run_id=rid, status=res.status, scr=res.value("scr"))
        top = d[(d["view"] == "net") & (d["level"] <= 2) & ~d["node"].str.startswith("memo")]
        out["scenarios"].append({"name": s["name"], "ok": res.status != "fail", "status": res.status, "dir": str(sdir / rid),
                                 "applied": applied, "scr": res.value("scr"), "ratio": res.value("ratio"),
                                 "delta_net": {r["node"]: r["delta"] for _, r in top.iterrows()}})
        if res.status == "warn" and out["status"] == "ok":
            out["status"] = "warn"
    return jsonable(out)
