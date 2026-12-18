# BRE-QRT

Our own reproduction of the Solvency II **standard-formula SCR**, module by module, gross and net of retro, so we
can **match the second floor** (whose figures are the final truth), analyse every sub-module down to the asset,
counterparty and segment, and **project** with what-if scenarios.

```
raw files (Finance, EIOPA, UW / actuarial, second floor)
   -> prepare/  scripts (Claude, with the skill) clean them into the contract's input tables
   -> inputs/   CSV + period.json, checked by `qrt validate`
   -> qrt run   deterministic engine: market, default, life, health, non-life, BSCR, Op, LAC DT, SCR, ratio
   -> runs/<id>/ results.json / .csv / .xlsx, dashboard.html, reconciliation with the second floor
```

The contract (inputs, outputs, definitions, checks, open points) is **[CONTRACT.md](CONTRACT.md)**.

**Code only, no data.** Inputs, runs and second-floor figures live in the data folder (`QRT_DATA`); `.gitignore`
refuses CSV, Excel, JSON (outside the schema, templates and parameter sets) and the local config.

> **Status v0.2**: reproduces the second floor's Q3 2026 baseline node by node (CONTRACT.md §10.9). The regulatory
> parameters are not yet verified by a second person; every run warns until they are (CONTRACT.md §10).

## Setup (once per laptop)

1. Clone to `C:\Users\<you>\repos\BRE-QRT` (never inside OneDrive/SharePoint).
2. `copy qrt.example.toml qrt.toml` and set `data_dir` (or set `QRT_DATA`).
3. The first `qrt.bat` call creates `.venv` (uv if present, else pip).

## Every quarter

| | |
|---|---|
| `qrt.bat init 2026Q4 --as-at 2026-12-31` | create `<data>/periods/2026Q4/` with `raw/`, `prepare/`, `inputs/` and empty templates |
| put the source files in `raw/` | Finance working paper, FRBS currency exposure, aging report, OS retro recoveries, TP tool outputs, EIOPA RFR and symmetric adjustment, cat results, the second floor's output |
| ask Claude to prepare the inputs | the skill `.claude/skills/qrt/SKILL.md`: scripts in `prepare/`, every row with its `source` |
| `qrt.bat validate 2026Q4` | input checks only |
| `qrt.bat run 2026Q4 --open` | compute, reconcile with `inputs/second_floor.csv`, write the run folder, open the dashboard |
| `qrt.bat reconcile 2026Q4` | the nodes where we differ from the second floor |
| `qrt.bat show 2026Q4 --depth 3` | the tree in the terminal |
| `qrt.bat scenario 2026Q4 my_spec.json` | what-if / projection (example: `templates/scenario_example.json`) |
| `qrt.bat runs 2026Q4` / `verify 2026Q4` | list runs / re-hash them against their manifests |
| `qrt.bat demo --data C:\temp\qrt-demo` | a made-up period, to try everything |

Double-click `qrt.bat` for a menu. Every command takes `--json` and `--data DIR`; exit codes 0 done, 2 done with
warnings or second-floor differences, 1 failed.

## What a run holds

`runs/<run_id>/` (and a copy in `latest/`): `results.xlsx` (Summary with the S.25.01 view, Modules tree beside the
second floor, one sheet per sub-module detail, Checks, Facts), `dashboard.html` (ratio, SCR, own funds, the SCR
build-up, the tree with each node's second-floor status, a tab per sub-module, provenance), `results.json`,
`results.csv`, `s2501.csv`, `reconciliation.csv`, `details/*.csv`, `manifest.json` (sha256 of every input, raw file
and output, the parameter set and who verified it, the code commit).

## Tests

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```

Made-up data only (`qrt/synthetic.py`), formulas against hand-worked figures. After changing `qrt/tables.py` or the
nodes, run `python tools/make_schema.py` (a test checks the schema and templates match the code).

## Layout

```
qrt/tables.py                the input contract: tables, columns, scalars
qrt/inputs.py                read and check inputs/
qrt/params/sf_2015_35.json   regulatory parameters (with sources and review status)   qrt/params.py  loader, matrix checks
qrt/engine/                  market.py, default.py, underwriting.py, curves.py, agg.py, compute.py (tree, Op, LAC DT, own funds, checks)
qrt/results.py               flat results, S.25.01 view, reconciliation with the second floor
qrt/run.py                   run folder, manifest, verify, log      qrt/scenario.py   what-if runs
qrt/excel.py, qrt/dashboard.py, qrt/web/dashboard.html            review outputs
qrt/cli.py, qrt/menu.py, qrt/api.py                               interfaces
qrt/synthetic.py             made-up period for tests and the demo
templates/                   empty input tables, period.json, scenario example
schema/, tools/make_schema.py   machine-readable contract
```
