"""results.xlsx: the run for review in Excel. Values only (no formulas): the figures are the engine's."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HEAD = PatternFill("solid", fgColor="1F3A5F")
HEAD_FONT = Font(bold=True, color="FFFFFF")
BAD = PatternFill("solid", fgColor="F8D7DA")
WARN = PatternFill("solid", fgColor="FFF3CD")
GOOD = PatternFill("solid", fgColor="D4EDDA")
MONEY = '#,##0;[Red]-#,##0'
PCT = '0.00%'

DETAIL_SHEETS = {
    "mkt_interest": "Mkt interest", "mkt_spread": "Mkt spread", "mkt_equity": "Mkt equity", "mkt_currency": "Mkt currency",
    "mkt_concentration": "Mkt concentration", "def_type1": "Def type 1", "def_type1_names": "Def type 1 names",
    "def_type2": "Def type 2", "nl_prem_res": "NL prem res", "health_nslt_prem_res": "Health NSLT prem res",
}
PCT_COLS = {"stress", "shock", "sigma", "sigma_prem", "sigma_res", "pd", "rel_diff", "share_of_assets_xl", "z_spread", "g",
            "threshold", "factor", "geo_div", "F"}


def _table(ws, df: pd.DataFrame, start_row: int = 1, indent_col: str | None = None) -> int:
    cols = list(df.columns)
    for j, c in enumerate(cols, 1):
        cell = ws.cell(start_row, j, c)
        cell.fill, cell.font = HEAD, HEAD_FONT
    for i, rec in enumerate(df.itertuples(index=False), start_row + 1):
        for j, v in enumerate(rec, 1):
            if isinstance(v, float) and pd.isna(v):
                v = None
            elif v is pd.NA or v is pd.NaT:
                v = None
            elif isinstance(v, (dict, list)):
                v = json.dumps(v, default=str)
            cell = ws.cell(i, j, v)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                cell.number_format = PCT if cols[j - 1] in PCT_COLS else MONEY
    for j, c in enumerate(cols, 1):
        width = max([len(str(c))] + [len(f"{x:,.0f}") if isinstance(x, (int, float)) and not isinstance(x, bool) else len(str(x))
                                    for x in df[c].head(200).tolist()])
        ws.column_dimensions[get_column_letter(j)].width = min(max(10, width + 2), 60)
    ws.freeze_panes = ws.cell(start_row + 1, 1)
    return start_row + len(df) + 1


def write(path: Path, doc: dict, title: str) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    man, summ = doc["manifest"], doc["summary"]
    ws["A1"] = title
    ws["A1"].font = Font(bold=True, size=14)
    info = [("Period", man.get("period")), ("As at", man.get("as_at")), ("Entity", man.get("entity")), ("Run", man.get("run_id")),
            ("Status", summ.get("status")), ("Parameter set", (man.get("params") or {}).get("id")),
            ("Parameters verified by", (man.get("params") or {}).get("verified_by") or "NOT YET VERIFIED"),
            ("Code", (man.get("code") or {}).get("commit")), ("Created", f"{man.get('created_at')} by {man.get('created_by')}"),
            ("Second floor", (summ.get("reconciliation") or {}).get("status", "not provided"))]
    for i, (k, v) in enumerate(info, 3):
        ws.cell(i, 1, k).font = Font(bold=True)
        ws.cell(i, 2, v)
    r = len(info) + 4
    h = summ["headline"]
    ws.cell(r, 1, "Headline (net of retro)").font = Font(bold=True, size=12)
    for i, (k, lab) in enumerate((("scr", "SCR"), ("bscr", "Basic SCR"), ("op", "Operational risk"), ("lac_dt", "LAC DT"),
                                  ("own_funds", "Eligible own funds"), ("ratio", "Solvency ratio")), r + 1):
        ws.cell(i, 1, lab)
        c = ws.cell(i, 2, h.get(k))
        c.number_format = PCT if k == "ratio" else MONEY
    r += 8
    ws.cell(r, 1, "S.25.01 view (C0110, net of retro)").font = Font(bold=True, size=12)
    _table(ws, pd.DataFrame(doc["s2501"]), r + 1)
    ws.freeze_panes = None
    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 48

    # module tree with the second floor alongside
    nodes = pd.DataFrame(doc["nodes"])
    rec = pd.DataFrame(doc["reconciliation"]) if doc.get("reconciliation") is not None else None
    tree = nodes[["node", "label", "level", "gross", "net", "undiversified_gross", "undiversified_net",
                  "diversification_gross", "diversification_net", "input_missing", "note"]].copy()
    tree["label"] = ["   " * lv + lab for lv, lab in zip(tree["level"], tree["label"])]
    if rec is not None and len(rec):
        for v in ("net", "gross"):
            m = rec[rec["view"] == v].set_index("node")
            tree[f"second_floor_{v}"] = tree["node"].map(m["second_floor"])
            tree[f"diff_{v}"] = tree["node"].map(m["diff"])
            tree[f"status_{v}"] = tree["node"].map(m["status"])
    ws = wb.create_sheet("Modules")
    _table(ws, tree.drop(columns=["level"]))
    for i, row in enumerate(tree.itertuples(index=False), 2):
        if getattr(row, "input_missing", False):
            for j in range(1, len(tree.columns)):
                ws.cell(i, j).fill = WARN
        for v in ("net", "gross"):
            st = getattr(row, f"status_{v}", None)
            if st in ("differs", "only_second_floor", "unknown_node"):
                col = list(tree.drop(columns=["level"]).columns).index(f"status_{v}") + 1
                ws.cell(i, col).fill = BAD
            elif st == "match":
                col = list(tree.drop(columns=["level"]).columns).index(f"status_{v}") + 1
                ws.cell(i, col).fill = GOOD
    ws.column_dimensions["B"].width = 52

    if rec is not None and len(rec):
        ws = wb.create_sheet("Second floor")
        _table(ws, rec)
        sc = list(rec.columns).index("status") + 1
        for i, st in enumerate(rec["status"], 2):
            ws.cell(i, sc).fill = GOOD if st == "match" else BAD if st in ("differs", "only_second_floor", "unknown_node") else WARN

    for key, name in DETAIL_SHEETS.items():
        df = (doc.get("details") or {}).get(key)
        if df is None:
            continue
        df = pd.DataFrame(df)
        if not len(df):
            continue
        _table(wb.create_sheet(name), df)

    ws = wb.create_sheet("Checks")
    ch = pd.DataFrame([{k: c.get(k) for k in ("id", "level", "status", "detail")} for c in doc["checks"]])
    _table(ws, ch)
    for i, st in enumerate(ch["status"], 2):
        ws.cell(i, 3).fill = GOOD if st == "pass" else WARN if st == "warn" else BAD
    ws.column_dimensions["D"].width = 120
    for row in ws.iter_rows(min_row=2, min_col=4, max_col=4):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")

    ws = wb.create_sheet("Facts")
    facts = [{"fact": f"{k}.{kk}" if isinstance(v, dict) else k, "value": json.dumps(vv, default=str) if isinstance(vv, (dict, list)) else vv}
             for k, v in doc["facts"].items() for kk, vv in (v.items() if isinstance(v, dict) else [(None, v)])]
    _table(ws, pd.DataFrame(facts))
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
