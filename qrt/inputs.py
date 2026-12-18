"""Read a period's inputs/ folder into typed tables and check them against the contract (qrt.tables).

Inputs are read, never modified. Every check returns {id, level, status, detail[, data]}; status is pass, warn
or fail. A fail stops the run before any calculation.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from .tables import (BONDS, CAT_PERILS, EQUITIES, MODULES, PERIOD_FIELDS, SCALARS, SCENARIO_SUBMODULES,
                     TABLE_BY_NAME, TABLES)

_TRUE = {"1", "true", "t", "yes", "y", "x"}
_FALSE = {"0", "false", "f", "no", "n"}


def check(level: str, cid: str, ok: bool, detail: str, **data) -> dict:
    return {"id": cid, "level": level, "status": "pass" if ok else level, "detail": detail, **({"data": data} if data else {})}


def status_of(checks: list[dict]) -> str:
    st = {c["status"] for c in checks}
    return "fail" if "fail" in st else "warn" if "warn" in st else "ok"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclass
class Inputs:
    meta: dict
    tables: dict[str, pd.DataFrame]
    scalars: dict[str, float]
    scalar_sources: dict[str, str] = field(default_factory=dict)
    files: list[dict] = field(default_factory=list)
    checks: list[dict] = field(default_factory=list)

    def has(self, name: str) -> bool:
        return name in self.tables and len(self.tables[name]) > 0

    def table(self, name: str) -> pd.DataFrame:
        if name in self.tables:
            return self.tables[name]
        return pd.DataFrame({c.name: pd.Series(dtype=_DTYPE[c.kind]) for c in TABLE_BY_NAME[name].cols})

    def scalar(self, key: str, default=None):
        v = self.scalars.get(key)
        return default if v is None or (isinstance(v, float) and np.isnan(v)) else v

    @property
    def as_at(self) -> date:
        return date.fromisoformat(str(self.meta["as_at"]))

    @property
    def currency(self) -> str:
        return str(self.meta.get("reporting_currency") or "EUR").upper()

    def in_scope(self, module: str) -> bool:
        return bool((self.meta.get("modules") or {}).get(module, True))

    def copy(self) -> "Inputs":
        return Inputs(json.loads(json.dumps(self.meta)), {k: v.copy() for k, v in self.tables.items()},
                      dict(self.scalars), dict(self.scalar_sources), list(self.files), [])


_DTYPE = {"str": "string", "float": "float64", "int": "Int64", "bool": "boolean", "date": "datetime64[ms]"}


# ------------------------------------------------------------------ typing


def _convert(raw: pd.Series, kind: str) -> tuple[pd.Series, int]:
    """Text column -> typed column. Returns (column, number of values that could not be converted)."""
    s = raw.astype("string").str.strip()
    blank = s.isna() | (s == "")
    if kind == "str":
        return s.mask(blank), 0
    if kind in ("float", "int"):
        txt = s.str.replace(",", "", regex=False).str.replace("\u00a0", "", regex=False)
        n = pd.to_numeric(txt.mask(blank), errors="coerce")
        bad = int((n.isna() & ~blank).sum())
        if kind == "int":
            frac = n.notna() & (n != np.floor(n.fillna(0)))
            bad += int(frac.sum())
            return n.where(~frac).round().astype("Int64"), bad
        return n.astype("float64"), bad
    if kind == "bool":
        low = s.str.lower()
        out = pd.Series(pd.NA, index=s.index, dtype="boolean")
        out[low.isin(_TRUE).fillna(False)] = True
        out[low.isin(_FALSE).fillna(False)] = False
        bad = int((out.isna() & ~blank).sum())
        return out, bad
    if kind == "date":
        d = pd.to_datetime(s.mask(blank), errors="coerce", format="mixed", dayfirst=False)
        bad = int((d.isna() & ~blank).sum())
        return d.dt.normalize().astype("datetime64[ms]"), bad
    raise ValueError(kind)


def type_table(name: str, raw: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Raw text frame -> typed frame with every contract column (missing optional ones empty)."""
    spec = TABLE_BY_NAME[name]
    raw = raw.rename(columns=lambda c: str(c).strip().lower())
    out = pd.DataFrame(index=raw.index)
    info = {"missing_required": [], "unknown": [], "unparsed": {}, "null_required": {}}
    for c in spec.cols:
        if c.name not in raw.columns:
            if c.required:
                info["missing_required"].append(c.name)
            out[c.name] = pd.Series(pd.NA if c.kind != "float" else np.nan, index=raw.index, dtype=_DTYPE[c.kind])
            continue
        out[c.name], bad = _convert(raw[c.name], c.kind)
        if bad:
            info["unparsed"][c.name] = bad
        if c.required:
            n = int(out[c.name].isna().sum())
            if n:
                info["null_required"][c.name] = n
    info["unknown"] = [c for c in raw.columns if c not in {k.name for k in spec.cols}]
    return out.reset_index(drop=True), info


# ------------------------------------------------------------------ loading


def load(folder: Path) -> Inputs:
    """Read and check inputs/. Never raises on bad content: problems are checks in Inputs.checks."""
    folder = Path(folder)
    checks: list[dict] = []
    files: list[dict] = []
    meta: dict = {}
    pj = folder / "period.json"
    if pj.is_file():
        files.append({"file": "period.json", "sha256": sha256(pj), "bytes": pj.stat().st_size})
        try:
            meta = json.loads(pj.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            checks.append(check("fail", "I01_period_json", False, f"period.json is not valid JSON: {e}"))
    else:
        checks.append(check("fail", "I01_period_json", False, f"no period.json in {folder}"))
    tables: dict[str, pd.DataFrame] = {}
    infos: dict[str, dict] = {}
    for spec in TABLES:
        p = folder / spec.file
        if not p.is_file():
            continue
        files.append({"file": spec.file, "sha256": sha256(p), "bytes": p.stat().st_size})
        raw = pd.read_csv(p, dtype=str, keep_default_na=False, encoding="utf-8-sig")
        tables[spec.name], infos[spec.name] = type_table(spec.name, raw)
    inp = from_tables(meta, tables, infos=infos, prior=checks)
    inp.files = files
    return inp


def from_tables(meta: dict, tables: dict[str, pd.DataFrame], infos: dict | None = None,
                prior: list[dict] | None = None) -> Inputs:
    """Typed tables (scalars as a table) -> Inputs with all checks. Used by load(), scenarios and tests."""
    tables = dict(tables)
    if infos is None:  # frames built in memory: re-type them through text so they get the same checks
        infos = {}
        for name in list(tables):
            df = tables[name].astype(object).where(tables[name].notna(), "")
            tables[name], infos[name] = type_table(name, df.astype(str))
    sc = tables.get("scalars")
    scalars, sources = {}, {}
    if sc is not None:
        for _, r in sc.iterrows():
            scalars[str(r["key"])] = float(r["value"]) if pd.notna(r["value"]) else None
            sources[str(r["key"])] = None if pd.isna(r["source"]) else str(r["source"])
    inp = Inputs(meta, tables, scalars, sources, [], [])
    inp.checks = list(prior or []) + validate(inp, infos)
    return inp


# ------------------------------------------------------------------ checks


def validate(inp: Inputs, infos: dict) -> list[dict]:
    out: list[dict] = []
    m = inp.meta
    problems = []
    if m:
        for k in ("period", "as_at", "reporting_currency", "rfr_basis"):
            if not m.get(k):
                problems.append(f"{k} missing")
        try:
            date.fromisoformat(str(m.get("as_at")))
        except ValueError:
            problems.append("as_at is not YYYY-MM-DD")
        if m.get("rfr_basis") not in (None, "no_va", "with_va"):
            problems.append("rfr_basis must be no_va or with_va")
        bad_mod = [k for k in (m.get("modules") or {}) if k not in MODULES]
        if bad_mod:
            problems.append(f"unknown modules {bad_mod}")
        unknown = [k for k in m if k not in PERIOD_FIELDS]
        if unknown:
            problems.append(f"unknown fields {unknown}")
        out.append(check("fail", "I01_period_json", not problems, "period.json complete" if not problems else "; ".join(problems)))

    miss = {n: i["missing_required"] for n, i in infos.items() if i["missing_required"]}
    out.append(check("fail", "I02_required_columns", not miss,
                     "every required column present" if not miss else "missing: " + "; ".join(f"{n}: {', '.join(c)}" for n, c in miss.items()),
                     missing=miss))
    unk = {n: i["unknown"] for n, i in infos.items() if i["unknown"]}
    out.append(check("warn", "I03_unknown_columns", not unk,
                     "no column outside the contract" if not unk else "ignored: " + "; ".join(f"{n}: {', '.join(c)}" for n, c in unk.items()),
                     unknown=unk))
    bad = {n: i["unparsed"] for n, i in infos.items() if i["unparsed"]}
    out.append(check("fail", "I04_values_parse", not bad,
                     "every value converted" if not bad else "values that are not of the column's type: " + json.dumps(bad), unparsed=bad))
    nul = {n: i["null_required"] for n, i in infos.items() if i["null_required"]}
    out.append(check("fail", "I05_required_values", not nul,
                     "no empty required value" if not nul else "empty required values: " + json.dumps(nul), empty=nul))

    dups = {}
    for name, df in inp.tables.items():
        key = list(TABLE_BY_NAME[name].key)
        k = df[key].astype(str)
        d = k.duplicated(keep=False)
        if d.any():
            dups[name] = k[d].head(5).values.tolist()
    out.append(check("fail", "I06_keys_unique", not dups,
                     "one row per key in every table" if not dups else "duplicated keys: " + json.dumps(dups, default=str), duplicates=dups))

    wrong = []
    for name, df in inp.tables.items():
        for c in TABLE_BY_NAME[name].cols:
            if c.enum and c.name in df:
                v = df[c.name].dropna()
                for x in sorted(set(v[~v.isin(c.enum)].astype(str)))[:5]:
                    wrong.append(f"{name}.{c.name}={x}")
    us = inp.table("uw_scenarios")
    for _, r in us.iterrows():
        if r["module"] in SCENARIO_SUBMODULES and r["submodule"] not in SCENARIO_SUBMODULES[r["module"]]:
            wrong.append(f"uw_scenarios {r['module']}.{r['submodule']}")
    cat = inp.table("nl_cat")
    for _, r in cat.iterrows():
        if r["group"] in CAT_PERILS and r["peril"] not in CAT_PERILS[r["group"]]:
            wrong.append(f"nl_cat {r['group']}.{r['peril']}")
    for k in inp.scalars:
        if k not in SCALARS:
            wrong.append(f"scalars.key={k}")
    a = inp.table("assets")
    cq = pd.concat([a["cqs"], inp.table("counterparties")["cqs"]]).dropna()
    if ((cq < 0) | (cq > 6)).any():
        wrong.append("cqs outside 0-6")
    out.append(check("fail", "I07_allowed_values", not wrong,
                     "every code is one the contract knows" if not wrong else "unknown codes: " + ", ".join(wrong[:20]), unknown=wrong))

    nosrc = {n: int(df["source"].isna().sum()) for n, df in inp.tables.items() if "source" in df and df["source"].isna().any()}
    out.append(check("warn", "I08_sources", not nosrc,
                     "every row says where it comes from" if not nosrc else "rows without source: " + json.dumps(nosrc), rows=nosrc))

    need = {"mkt": ["assets", "currency_exposure"], "def": ["counterparties", "receivables"],
            "nl": ["prem_res_volumes"], "life": ["uw_scenarios"], "health": ["prem_res_volumes", "uw_scenarios"]}
    gaps = []
    for mod, tabs in need.items():
        if inp.in_scope(mod) and not any(inp.has(t) for t in tabs):
            gaps.append(f"{mod}: none of {', '.join(tabs)}")
    out.append(check("fail", "I09_module_inputs", not gaps,
                     "every module in scope has inputs" if not gaps else "modules in scope without inputs (declare them false in period.json if not applicable): " + "; ".join(gaps)))

    # curves for every currency with interest-sensitive flows
    if inp.in_scope("mkt"):
        need_ccy = set(a.loc[a["asset_class"].isin(BONDS), "currency"].dropna().str.upper())
        need_ccy |= set(inp.table("liability_cashflows")["currency"].dropna().str.upper())
        have = set(inp.table("rfr")["currency"].dropna().str.upper())
        missing = sorted(need_ccy - have)
        out.append(check("fail", "I10_rfr_coverage", not missing,
                         f"risk-free curves for {', '.join(sorted(need_ccy)) or 'no currency needed'}" if not missing else f"no EIOPA curve for {', '.join(missing)}",
                         missing=missing))
        sa = inp.scalar("equity_symmetric_adjustment")
        has_eq = a["asset_class"].isin(EQUITIES).any()
        ok = (sa is None and not has_eq) or (sa is not None and -0.10 - 1e-12 <= sa <= 0.10 + 1e-12)
        out.append(check("fail", "I11_symmetric_adjustment", ok,
                         "no equity held" if sa is None and not has_eq else
                         ("equities held but scalars.equity_symmetric_adjustment missing" if sa is None else f"symmetric adjustment {sa:+.2%}" + ("" if ok else " outside [-10%, +10%]"))))

    cab = float(a.loc[a["asset_class"] == "cash_at_bank", "market_value_eur"].sum())
    cp = inp.table("counterparties")
    banks = float(cp.loc[cp["kind"] == "bank", "exposure_eur"].fillna(0).sum())
    if cab or banks:
        out.append(check("warn", "I12_cash_vs_banks", abs(cab - banks) < 1.0,
                         f"cash at bank in assets {cab:,.2f} vs bank exposures in counterparties {banks:,.2f}"))
    ctl = []
    ti = inp.scalar("check_total_investments_eur")
    if ti is not None:
        s = float(a["market_value_eur"].sum())
        ctl.append(("investments", s, ti))
    rc = inp.scalar("check_recoverables_eur")
    if rc is not None:
        ctl.append(("recoverables", float(cp["recoverables_eur"].fillna(0).sum()), rc))
    if ctl:
        off = [f"{n}: tables {x:,.2f} vs control {y:,.2f}" for n, x, y in ctl if abs(x - y) > max(1.0, 1e-6 * abs(y))]
        out.append(check("warn", "I13_control_totals", not off,
                         "tables add up to the control totals: " + ", ".join(n for n, *_ in ctl) if not off else "; ".join(off)))
    lc = inp.table("liability_cashflows")
    if len(lc):
        net, g, r = lc["bel_net_eur"].notna(), lc["bel_gross_eur"].notna(), lc["recoverables_eur"].notna()
        none_ = int((~net & ~(g & r)).sum())
        both = net & g & r
        clash = int((both & ((lc["bel_gross_eur"] - lc["recoverables_eur"] - lc["bel_net_eur"]).abs() > 0.01)).sum())
        out.append(check("fail", "I14_liability_flows", not none_ and not clash,
                         "every liability cash flow has its net (bel_net_eur, or bel_gross_eur and recoverables_eur)"
                         if not none_ and not clash else
                         f"{none_} row(s) with neither bel_net_eur nor both bel_gross_eur and recoverables_eur; "
                         f"{clash} row(s) where bel_net_eur differs from bel_gross_eur - recoverables_eur"))
    how = inp.meta.get("ir_asset_valuation") or "z_spread"
    out.append(check("fail", "I15_ir_asset_valuation", how in ("z_spread", "rfr"),
                     f"interest rate risk values assets with cash flows by {how}"
                     + ("" if how in ("z_spread", "rfr") else ": period.json ir_asset_valuation must be z_spread or rfr")))
    return out
