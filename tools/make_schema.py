"""Write schema/qrt_contract_v<version>.json and the empty input templates (templates/*.csv) from the code, so the
machine-readable contract and the templates can never drift from what the tool reads. Run after changing
qrt/tables.py, the result nodes or the checks:

    python tools/make_schema.py            # write
    python tools/make_schema.py --check    # exit 1 if a committed file differs (used by the tests)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qrt import CONTRACT, CONTRACT_VERSION  # noqa: E402
from qrt.engine.compute import LABELS  # noqa: E402
from qrt.results import S2501  # noqa: E402
from qrt.tables import CAT_PERILS, PERIOD_FIELDS, SCALARS, SCENARIO_SUBMODULES, TABLES  # noqa: E402

TYPES = {"str": "string", "float": "number", "int": "integer", "bool": "boolean", "date": "date"}
CHECKS = {
    "inputs": ["I01_period_json", "I02_required_columns", "I03_unknown_columns", "I04_values_parse", "I05_required_values",
               "I06_keys_unique", "I07_allowed_values", "I08_sources", "I09_module_inputs", "I10_rfr_coverage",
               "I11_symmetric_adjustment", "I12_cash_vs_banks", "I13_control_totals"],
    "results": ["R01_params_verified", "R02_params_period", "R03_correlation_matrices", "R04_submodules_with_input",
                "R05_diversification", "R06_interest_revaluation", "R07_spread_duration", "R08_bel_from_cashflows",
                "R09_negative_volumes", "R10_negative_receivables", "R11_scr_identity", "R12_own_funds_reported",
                "R13_tier1_share"],
}


def schema() -> dict:
    return {
        "contract": CONTRACT,
        "version": CONTRACT_VERSION,
        "description": "Solvency II standard-formula SCR module by module, gross and net of retro, reconciled to the second floor. See CONTRACT.md.",
        "period_json": PERIOD_FIELDS,
        "input_tables": [{"name": t.name, "file": f"inputs/{t.file}", "key": list(t.key), "provided_by": t.who, "used_by": list(t.used_by),
                          "description": t.doc,
                          "columns": [{"name": c.name, "type": TYPES[c.kind], "required": c.required, "description": c.doc,
                                       **({"allowed": list(c.enum)} if c.enum else {})} for c in t.cols]} for t in TABLES],
        "scalars": {k: {"description": d, "used_by": u} for k, (d, u) in SCALARS.items()},
        "scenario_submodules": {k: list(v) for k, v in SCENARIO_SUBMODULES.items()},
        "cat_perils": {k: list(v) for k, v in CAT_PERILS.items()},
        "result_nodes": [{"node": k, "label": v} for k, v in LABELS.items()],
        "result_node_fields": ["node", "label", "parent", "level", "gross", "net", "undiversified_gross", "undiversified_net",
                               "diversification_gross", "diversification_net", "input_missing", "note"],
        "s2501_rows": [{"row": r, "label": lab, "node": n.lstrip("=")} for r, lab, n in S2501],
        "reconciliation_status": ["match", "differs", "only_ours", "only_second_floor", "unknown_node"],
        "checks": CHECKS,
        "run_folder": ["manifest.json", "results.json", "results.csv", "s2501.csv", "reconciliation.csv", "details/*.csv",
                       "results.xlsx", "dashboard.html"],
        "cli": {"json_flag": "--json", "exit_codes": {"0": "done", "2": "done with warnings or second-floor differences", "1": "failed"}},
    }


def templates() -> dict[str, str]:
    out = {t.file: ",".join(c.name for c in t.cols) + "\n" for t in TABLES}
    return out


def main() -> int:
    targets = {ROOT / "schema" / f"qrt_contract_v{CONTRACT_VERSION}.json": json.dumps(schema(), indent=2) + "\n"}
    targets.update({ROOT / "templates" / f: txt for f, txt in templates().items()})
    if "--check" in sys.argv:
        stale = [p.name for p, txt in targets.items() if not p.is_file() or p.read_text(encoding="utf-8") != txt]
        print("schema and templates up to date" if not stale else f"stale: {', '.join(stale)}: run python tools/make_schema.py")
        return 1 if stale else 0
    for p, txt in targets.items():
        p.parent.mkdir(exist_ok=True)
        p.write_text(txt, encoding="utf-8", newline="\n")
        print(f"wrote {p.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
