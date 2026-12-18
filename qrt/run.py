"""A run: read inputs/, check them, compute, reconcile with the second floor, write one immutable run folder.

    runs/<run_id>/
        manifest.json        provenance: inputs and raw files with sha256, parameter set, code version, checks, outputs
        results.json         every node, the facts, the checks, the reconciliation summary
        results.csv          one row per node (gross, net, undiversified, diversification)
        s2501.csv            the S.25.01 view (net of retro)
        reconciliation.csv   node by node against inputs/second_floor.csv (when present)
        details/*.csv        per asset, currency, name, counterparty, segment
        results.xlsx         the same, one sheet per module, for review in Excel
        dashboard.html       self-contained page, data inside
"""

from __future__ import annotations

import getpass
import json
import os
import platform
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from . import CONTRACT, CONTRACT_VERSION, __version__
from . import config, inputs as I, params as P
from .engine import compute
from .results import flat, jsonable, recon_summary, reconcile, s2501


def code_version() -> dict:
    root = Path(__file__).resolve().parent.parent
    try:
        r = subprocess.run(["git", "rev-parse", "--verify", "-q", "HEAD"], cwd=root, capture_output=True, text=True, timeout=10)
        head = r.stdout.strip() if r.returncode == 0 else None
        dirty = bool(subprocess.run(["git", "status", "--porcelain", "--", "qrt"], cwd=root, capture_output=True, text=True,
                                    timeout=10).stdout.strip())
        return {"commit": head or None, "uncommitted_changes": dirty}
    except Exception:  # noqa: BLE001
        return {"commit": None, "uncommitted_changes": None}


def new_run_id(base: Path) -> str:
    rid = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    k, out = 1, rid
    while (base / out).exists():
        k += 1
        out = f"{rid}_{k}"
    return out


def log(data: Path, **rec) -> None:
    data.mkdir(parents=True, exist_ok=True)
    rec = {"at": datetime.now().isoformat(timespec="seconds"), "by": getpass.getuser(), **rec}
    with (data / "runs.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(jsonable(rec), default=str) + "\n")


def raw_files(per) -> list[dict]:
    if not per.raw.is_dir():
        return []
    return [{"file": str(p.relative_to(per.raw)).replace("\\", "/"), "sha256": I.sha256(p), "bytes": p.stat().st_size}
            for p in sorted(per.raw.rglob("*")) if p.is_file()]


def base_manifest(per, inp, run_id: str, kind: str = "run") -> dict:
    pid = inp.meta.get("params") or P.DEFAULT
    try:
        prm = P.load(pid)
        pinfo = {"id": pid, "sha256": P.sha256(pid), "verified_by": prm["review"]["verified_by"],
                 "verified_on": prm["review"]["verified_on"]}
    except ValueError as e:
        pinfo = {"id": pid, "error": str(e)}
    return {"contract": CONTRACT, "contract_version": CONTRACT_VERSION, "tool_version": __version__, "code": code_version(),
            "kind": kind, "run_id": run_id, "period": per.name, "as_at": inp.meta.get("as_at"),
            "entity": inp.meta.get("entity"), "created_at": datetime.now().isoformat(timespec="seconds"),
            "created_by": getpass.getuser(), "host": platform.node(), "params": pinfo,
            "inputs": inp.files, "raw": raw_files(per), "prepared_by": inp.meta.get("prepared_by"),
            "rfr_basis": inp.meta.get("rfr_basis")}


def write_outputs(out: Path, inp, res, rec, man: dict, title: str) -> dict:
    """Write every output of a computed run into out/ and return the manifest (with file hashes)."""
    from . import dashboard, excel

    out.mkdir(parents=True, exist_ok=True)
    (out / "details").mkdir(exist_ok=True)
    flat(res).to_csv(out / "results.csv", index=False)
    s2501(res).to_csv(out / "s2501.csv", index=False)
    for k, df in res.details.items():
        if df is not None and len(df):
            df.to_csv(out / "details" / f"{k}.csv", index=False)
    if rec is not None:
        rec.to_csv(out / "reconciliation.csv", index=False)
    summary = {"ok": res.status != "fail", "status": res.status, "period": man["period"], "as_at": man["as_at"],
               "run_id": man["run_id"], "headline": headline(res), "reconciliation": recon_summary(rec)}
    doc = {"manifest": {k: v for k, v in man.items() if k not in ("inputs", "raw")}, "summary": summary,
           "nodes": res.nodes, "facts": res.facts, "checks": inp.checks + res.checks,
           "s2501": s2501(res), "reconciliation": rec, "details": {k: v for k, v in res.details.items() if v is not None}}
    (out / "results.json").write_text(json.dumps(jsonable(doc), indent=1, default=str), encoding="utf-8")
    excel.write(out / "results.xlsx", doc, title)
    dashboard.write(out / "dashboard.html", doc, title)
    man["status"] = res.status
    man["checks"] = inp.checks + res.checks
    man["headline"] = summary["headline"]
    man["reconciliation"] = summary["reconciliation"]
    man["outputs"] = [{"file": str(p.relative_to(out)).replace("\\", "/"), "sha256": I.sha256(p), "bytes": p.stat().st_size}
                      for p in sorted(out.rglob("*")) if p.is_file() and p.name != "manifest.json"]
    (out / "manifest.json").write_text(json.dumps(jsonable(man), indent=1, default=str), encoding="utf-8")
    return man


def headline(res) -> dict:
    v = lambda c: res.value(c)  # noqa: E731
    return {"scr": v("scr"), "bscr": v("bscr"), "op": v("op"), "lac_dt": v("lac_dt"), "own_funds": v("own_funds"),
            "ratio": v("ratio"), "mkt": v("mkt"), "def": v("def"), "life": v("life"), "health": v("health"), "nl": v("nl"),
            "bscr_gross": res.node("bscr")["gross"], "rm_reinsurance": v("memo.rm_reinsurance")}


def run(period: str, data: Path | None = None, abs_tol: float = 1.0, rel_tol: float = 1e-4) -> dict:
    data = data or config.data_dir()
    per = config.period(period, data)
    if not per.inputs.is_dir():
        raise FileNotFoundError(f"no inputs folder {per.inputs} (qrt init {period} creates it)")
    inp = I.load(per.inputs)
    rid = new_run_id(per.runs)
    out = per.runs / rid
    man = base_manifest(per, inp, rid)
    if I.status_of(inp.checks) == "fail":
        out.mkdir(parents=True, exist_ok=True)
        man.update(status="fail", checks=inp.checks, outputs=[])
        (out / "manifest.json").write_text(json.dumps(jsonable(man), indent=1, default=str), encoding="utf-8")
        log(data, kind="run", period=period, run_id=rid, status="fail", stage="inputs")
        return {"ok": False, "status": "fail", "stage": "inputs", "run_id": rid, "dir": str(out),
                "checks": [c for c in inp.checks if c["status"] != "pass"]}
    res = compute(inp)
    rec = reconcile(res, inp.table("second_floor"), abs_tol, rel_tol) if inp.has("second_floor") else None
    man = write_outputs(out, inp, res, rec, man, f"QRT {period} - run {rid}")
    st = res.status if res.status == "fail" else ("warn" if res.status == "warn" or (rec is not None and recon_summary(rec)["status"] != "match") else "ok")
    if res.status != "fail":
        if per.latest.exists():
            shutil.rmtree(per.latest)
        shutil.copytree(out, per.latest)
        (per.latest / "RUN_ID").write_text(rid + "\n", encoding="utf-8")
    log(data, kind="run", period=period, run_id=rid, status=st, scr=man["headline"]["scr"], ratio=man["headline"]["ratio"],
        reconciliation=(man["reconciliation"] or {}).get("status"))
    return {"ok": res.status != "fail", "status": st, "run_id": rid, "dir": str(out), "headline": man["headline"],
            "reconciliation": man["reconciliation"], "checks": [c for c in man["checks"] if c["status"] != "pass"]}


def runs(period: str, data: Path | None = None) -> list[dict]:
    per = config.period(period, data)
    out = []
    for d in sorted(per.runs.iterdir()) if per.runs.is_dir() else []:
        m = d / "manifest.json"
        if m.is_file():
            j = json.loads(m.read_text(encoding="utf-8"))
            out.append({"run_id": j["run_id"], "status": j.get("status"), "created_by": j.get("created_by"),
                        "scr": (j.get("headline") or {}).get("scr"), "ratio": (j.get("headline") or {}).get("ratio"),
                        "reconciliation": (j.get("reconciliation") or {}).get("status"), "params": j["params"].get("id"),
                        "code": (j.get("code") or {}).get("commit")})
    return out


def resolve_run(period: str, run_id: str | None, data: Path | None = None) -> Path:
    per = config.period(period, data)
    if run_id in (None, "latest"):
        if not (per.latest / "manifest.json").is_file():
            raise FileNotFoundError(f"no successful run for {period} yet (qrt run {period})")
        return per.latest
    d = per.runs / run_id
    if not (d / "manifest.json").is_file():
        raise FileNotFoundError(f"no run {run_id} in {per.runs}")
    return d


def verify(period: str, data: Path | None = None) -> list[dict]:
    """Re-hash every run's outputs against its manifest."""
    per = config.period(period, data)
    out = []
    for d in sorted(per.runs.iterdir()) if per.runs.is_dir() else []:
        m = d / "manifest.json"
        if not m.is_file():
            continue
        j = json.loads(m.read_text(encoding="utf-8"))
        bad = [f["file"] for f in j.get("outputs", []) if not (d / f["file"]).is_file() or I.sha256(d / f["file"]) != f["sha256"]]
        out.append({"run_id": d.name, "files": len(j.get("outputs", [])), "ok": not bad, "changed_or_missing": bad})
    return out
