"""Command line. Every command takes --json (one JSON document on stdout, nothing else) and --data DIR.

Exit codes: 0 done; 2 done with warnings (a check warned, or the second floor differs); 1 failed.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import webbrowser
from pathlib import Path

from . import CONTRACT_VERSION, __version__


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="qrt", description="BRE-QRT: Solvency II standard-formula SCR, reconciled to the second floor.")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__} (contract {CONTRACT_VERSION})")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="print the result as JSON on stdout")
    common.add_argument("--data", metavar="DIR", help="data folder (default: QRT_DATA or qrt.toml)")
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="COMMAND")
    sub.add_parser("menu", help="interactive menu (what a double-click on qrt.bat opens)")

    def cmd(name, help_):
        return sub.add_parser(name, help=help_, description=help_, parents=[common])

    p = cmd("init", "create a period folder: raw/, prepare/, inputs/ with period.json and empty templates")
    p.add_argument("period")
    p.add_argument("--as-at", help="reporting date YYYY-MM-DD")
    p = cmd("validate", "check a period's inputs against the contract (no calculation)")
    p.add_argument("period")
    p = cmd("run", "check, compute, reconcile with the second floor, write a run folder and its dashboard")
    p.add_argument("period")
    p.add_argument("--abs-tol", type=float, default=1.0, help="second floor: absolute tolerance, EUR (default 1)")
    p.add_argument("--rel-tol", type=float, default=1e-4, help="second floor: relative tolerance (default 0.01%%)")
    p.add_argument("--open", action="store_true", help="open the dashboard afterwards")
    p = cmd("show", "print the results tree of a run")
    p.add_argument("period")
    p.add_argument("--run", default="latest")
    p.add_argument("--depth", type=int, default=2, help="levels to print (default 2: modules)")
    p = cmd("reconcile", "print the second-floor reconciliation of a run")
    p.add_argument("period")
    p.add_argument("--run", default="latest")
    p.add_argument("--all", action="store_true", help="every node, not only the differences")
    p = cmd("scenario", "what-if: apply a JSON spec to the inputs, recompute, report the change")
    p.add_argument("period")
    p.add_argument("spec", help="scenario JSON (see templates/scenario_example.json)")
    p = cmd("runs", "list the runs of a period")
    p.add_argument("period")
    cmd("periods", "list the periods in the data folder")
    p = cmd("verify", "re-hash every run's outputs against its manifest")
    p.add_argument("period")
    p = cmd("open", "open the latest dashboard of a period")
    p.add_argument("period")
    p.add_argument("--run", default="latest")
    cmd("contract", "print the input tables, scalars and result nodes of the contract")
    cmd("params", "the regulatory parameter sets and whether they were verified")
    p = cmd("demo", "write a made-up period (and a second-floor file) to a data folder and run it")
    p.add_argument("--period", default="2026Q4")
    return ap


def out(args, obj, text: str | None = None) -> None:
    if args.json:
        from .results import jsonable

        sys.stdout.write(json.dumps(jsonable(obj), indent=1, default=str) + "\n")
    elif text is not None:
        sys.stdout.write(text.rstrip() + "\n")


def _rc(status: str) -> int:
    return {"ok": 0, "warn": 2}.get(status, 1)


def _fmt(v, ratio=False) -> str:
    if v is None:
        return ""
    return f"{v:.2%}" if ratio else f"{v:,.0f}"


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    if not argv or argv == ["menu"]:
        from . import menu

        return menu.run()
    args = build_parser().parse_args(argv)
    if getattr(args, "data", None):
        os.environ["QRT_DATA"] = os.path.abspath(args.data)
    try:
        return COMMANDS[args.cmd](args)
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        err = {"ok": False, "command": args.cmd, "error": f"{type(e).__name__}: {e}", "hint": hint_for(e)}
        try:
            from .config import data_dir
            from .run import log

            log(data_dir(), kind="error", command=args.cmd, error=err["error"])
        except Exception:  # noqa: BLE001
            pass
        if args.json:
            out(args, err)
        else:
            print(f"ERROR: {err['error']}" + (f"\nhint: {err['hint']}" if err["hint"] else ""), file=sys.stderr)
        return 1


def hint_for(e: Exception) -> str | None:
    s = str(e)
    if isinstance(e, FileNotFoundError) and "inputs" in s:
        return "create the period with: qrt init <period>, then prepare inputs/ (see the skill or CONTRACT.md section 2)"
    if isinstance(e, FileNotFoundError) and "run" in s:
        return "run the period first: qrt run <period>"
    if "period" in s and "use e.g." in s:
        return "period names look like 2026Q4"
    if isinstance(e, json.JSONDecodeError):
        return "the file is not valid JSON"
    return None


# ------------------------------------------------------------------ commands


def c_init(args) -> int:
    from . import config
    from .tables import TABLES

    per = config.period(args.period)
    tpl = Path(__file__).resolve().parent.parent / "templates"
    for d in (per.raw, per.prepare, per.inputs):
        d.mkdir(parents=True, exist_ok=True)
    made = []
    pj = per.inputs / "period.json"
    if not pj.exists():
        meta = json.loads((tpl / "period.json").read_text(encoding="utf-8"))
        meta["period"] = per.name
        if args.as_at:
            meta["as_at"] = args.as_at
        pj.write_text(json.dumps(meta, indent=1), encoding="utf-8")
        made.append("inputs/period.json")
    for t in TABLES:
        f = per.inputs / t.file
        if not f.exists() and (tpl / t.file).is_file():
            shutil.copy(tpl / t.file, f)
            made.append(f"inputs/{t.file}")
    res = {"ok": True, "period": per.name, "dir": str(per.root), "created": made}
    out(args, res, f"period {per.name} at {per.root}\ncreated: {', '.join(made) or 'nothing (already there)'}\n"
                   f"next: put the source files in raw/, prepare inputs/ (CONTRACT.md section 2), then qrt validate {per.name}")
    return 0


def c_validate(args) -> int:
    from . import config, inputs as I

    per = config.period(args.period)
    if not per.inputs.is_dir():
        raise FileNotFoundError(f"no inputs folder {per.inputs}")
    inp = I.load(per.inputs)
    st = I.status_of(inp.checks)
    res = {"ok": st != "fail", "status": st, "period": per.name, "files": inp.files, "checks": inp.checks}
    text = f"inputs of {per.name}: {st}\n" + "\n".join(f"  [{c['status']}] {c['id']}: {c['detail']}" for c in inp.checks)
    out(args, res, text)
    return _rc(st)


def _print_run(res: dict) -> str:
    lines = [f"run {res['run_id']}: {res['status']}  ({res['dir']})"]
    h = res.get("headline")
    if h:
        lines.append(f"  SCR {_fmt(h['scr'])}   BSCR {_fmt(h['bscr'])}   own funds {_fmt(h['own_funds'])}   ratio {_fmt(h['ratio'], True)}")
        lines.append("  " + "   ".join(f"{k} {_fmt(h[k])}" for k in ("mkt", "def", "life", "health", "nl", "op", "lac_dt")))
    r = res.get("reconciliation")
    if r:
        lines.append(f"  second floor: {r['status']} ({r['counts']})" + (f", worst {r['worst']['node']} {r['worst']['view']} {r['worst']['diff']:+,.2f}" if r.get("worst") else ""))
    for c in res.get("checks", []):
        lines.append(f"  [{c['status']}] {c['id']}: {c['detail']}")
    return "\n".join(lines)


def c_run(args) -> int:
    from .run import run

    res = run(args.period, abs_tol=args.abs_tol, rel_tol=args.rel_tol)
    out(args, res, _print_run(res))
    if args.open and res.get("ok"):
        webbrowser.open((Path(res["dir"]) / "dashboard.html").as_uri())
    return _rc(res["status"])


def _load_run(args) -> tuple[Path, dict]:
    from .run import resolve_run

    d = resolve_run(args.period, args.run)
    return d, json.loads((d / "results.json").read_text(encoding="utf-8"))


def c_show(args) -> int:
    d, doc = _load_run(args)
    nodes = [n for n in doc["nodes"] if n["level"] <= args.depth]
    lines = [f"{doc['manifest']['period']} run {doc['manifest']['run_id']} ({doc['summary']['status']})",
             f"{'node':<44}{'gross':>18}{'net':>18}{'diversification':>18}"]
    for n in nodes:
        r = n["node"] == "ratio"
        lines.append(f"{'  ' * n['level'] + n['label']:<44}{_fmt(n['gross'], r):>18}{_fmt(n['net'], r):>18}{_fmt(n['diversification_net']):>18}"
                     + ("   (no input: 0)" if n["input_missing"] else ""))
    out(args, {"ok": True, "run": str(d), "nodes": nodes, "summary": doc["summary"]}, "\n".join(lines))
    return 0


def c_reconcile(args) -> int:
    d, doc = _load_run(args)
    rec = doc.get("reconciliation")
    summ = doc["summary"].get("reconciliation")
    if rec is None:
        res = {"ok": True, "status": "warn", "run": str(d), "reconciliation": None,
               "hint": "no inputs/second_floor.csv in this run: add it and run again"}
        out(args, res, f"run {doc['manifest']['run_id']} has no second-floor figures: add inputs/second_floor.csv and run again")
        return 2
    rows = rec if args.all else [r for r in rec if r["status"] != "match"]
    lines = [f"second floor vs run {doc['manifest']['run_id']}: {summ['status']} {summ['counts']}",
             f"{'node':<34}{'view':<6}{'ours':>18}{'second floor':>18}{'diff':>14}  status"]
    for r in rows:
        rr = r["node"] == "ratio"
        diff = "" if r["diff"] is None else (f"{r['diff']:+.4%}" if rr else f"{r['diff']:+,.2f}")
        lines.append(f"{r['node']:<34}{r['view']:<6}{_fmt(r['ours'], rr):>18}{_fmt(r['second_floor'], rr):>18}{diff:>14}  {r['status']}")
    out(args, {"ok": True, "status": "ok" if summ["status"] == "match" else "warn", "run": str(d), "summary": summ, "rows": rows},
        "\n".join(lines))
    return 0 if summ["status"] == "match" else 2


def c_scenario(args) -> int:
    from .scenario import run_scenarios

    res = run_scenarios(args.period, Path(args.spec))
    lines = [f"base: SCR {_fmt(res.get('base', {}).get('scr'))}, ratio {_fmt(res.get('base', {}).get('ratio'), True)}"]
    for s in res.get("scenarios", []):
        lines.append(f"scenario {s['name']}: {s['status']}" + (f"  SCR {_fmt(s.get('scr'))}  ratio {_fmt(s.get('ratio'), True)}  ({s.get('dir')})" if s.get("ok") else ""))
        for a in s.get("applied", []):
            lines.append(f"    {a}")
        for k, v in (s.get("delta_net") or {}).items():
            if v:
                lines.append(f"    delta {k:<22}{v:+,.0f}" if k != "ratio" else f"    delta {k:<22}{v:+.2%}")
        for c in s.get("checks", []):
            lines.append(f"    [{c['status']}] {c['id']}: {c['detail']}")
    out(args, res, "\n".join(lines))
    return _rc(res["status"])


def c_runs(args) -> int:
    from .run import runs

    rs = runs(args.period)
    lines = [f"{'run':<22}{'status':<8}{'SCR':>16}{'ratio':>9}  second floor  by"]
    lines += [f"{r['run_id']:<22}{r['status'] or '':<8}{_fmt(r['scr']):>16}{_fmt(r['ratio'], True):>9}  {r['reconciliation'] or '-':<13} {r['created_by']}" for r in rs]
    out(args, {"ok": True, "runs": rs}, "\n".join(lines))
    return 0


def c_periods(args) -> int:
    from .config import data_dir, periods

    ps = periods()
    out(args, {"ok": True, "data": str(data_dir()), "periods": ps}, f"data folder {data_dir()}\n" + "\n".join(ps))
    return 0


def c_verify(args) -> int:
    from .run import verify

    v = verify(args.period)
    bad = [x for x in v if not x["ok"]]
    out(args, {"ok": not bad, "runs": v}, "\n".join(f"{x['run_id']}: {'ok' if x['ok'] else 'CHANGED ' + ', '.join(x['changed_or_missing'])}" for x in v) or "no runs")
    return 1 if bad else 0


def c_open(args) -> int:
    from .run import resolve_run

    p = resolve_run(args.period, args.run) / "dashboard.html"
    webbrowser.open(p.as_uri())
    out(args, {"ok": True, "dashboard": str(p)}, str(p))
    return 0


def c_contract(args) -> int:
    from .engine.compute import LABELS
    from .tables import PERIOD_FIELDS, SCALARS, TABLES

    lines = ["period.json: " + ", ".join(PERIOD_FIELDS)]
    for t in TABLES:
        lines.append(f"\n{t.file}  key ({', '.join(t.key)})  from {t.who}: {t.doc}")
        for c in t.cols:
            lines.append(f"  {c.name:<22}{c.kind:<6}{'required' if c.required else '':<9}{c.doc}" + (f"  [{', '.join(c.enum)}]" if c.enum else ""))
    lines.append("\nscalars.key:")
    lines += [f"  {k:<30}{d}" for k, (d, _) in SCALARS.items()]
    lines.append("\nresult nodes:")
    lines += [f"  {k:<34}{v}" for k, v in LABELS.items()]
    doc = {"ok": True, "contract_version": CONTRACT_VERSION, "period_fields": PERIOD_FIELDS,
           "tables": [{"name": t.name, "file": t.file, "key": t.key, "doc": t.doc, "who": t.who,
                       "columns": [c.__dict__ for c in t.cols]} for t in TABLES],
           "scalars": {k: d for k, (d, _) in SCALARS.items()}, "nodes": LABELS}
    out(args, doc, "\n".join(lines))
    return 0


def c_params(args) -> int:
    from . import params as P

    rows = []
    for pid in P.available():
        p = P.load(pid)
        rows.append({"id": pid, "title": p["title"], "applies_to_as_at": p["applies_to_as_at"], "verified_by": p["review"]["verified_by"],
                     "verified_on": p["review"]["verified_on"], "sha256": P.sha256(pid), "matrix_problems": P.check_all(p)})
    out(args, {"ok": True, "params": rows}, "\n".join(
        f"{r['id']}: {r['title']}\n  as-at {r['applies_to_as_at']}\n  verified by {r['verified_by'] or 'NOBODY YET'} {r['verified_on'] or ''}\n"
        f"  matrices {'ok' if not r['matrix_problems'] else r['matrix_problems']}" for r in rows))
    return 0 if all(r["verified_by"] for r in rows) else 2


def c_demo(args) -> int:
    from . import config, synthetic
    from .run import run

    per = config.period(args.period)
    synthetic.write_period(per.root)
    res = run(per.name)
    res["note"] = "made-up figures; the second-floor file differs on purpose on mkt.currency and def.type1"
    out(args, res, _print_run(res) + f"\n\n{res['note']}\ndashboard: {Path(res['dir']) / 'dashboard.html'}")
    return _rc(res["status"])


COMMANDS = {"init": c_init, "validate": c_validate, "run": c_run, "show": c_show, "reconcile": c_reconcile,
            "scenario": c_scenario, "runs": c_runs, "periods": c_periods, "verify": c_verify, "open": c_open,
            "contract": c_contract, "params": c_params, "demo": c_demo}
