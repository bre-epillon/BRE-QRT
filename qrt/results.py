"""Result tables: the flat node table, the S.25.01 view, the reconciliation with the second floor."""

from __future__ import annotations

import numpy as np
import pandas as pd

# S.25.01.21 (standard formula) rows, net of retro. Row codes to be checked against the taxonomy in force.
S2501 = [
    ("R0010", "Market risk", "mkt"),
    ("R0020", "Counterparty default risk", "def"),
    ("R0030", "Life underwriting risk", "life"),
    ("R0040", "Health underwriting risk", "health"),
    ("R0050", "Non-life underwriting risk", "nl"),
    ("R0060", "Diversification", "=diversification"),
    ("R0070", "Intangible asset risk", "bscr.intangible"),
    ("R0100", "Basic Solvency Capital Requirement", "bscr"),
    ("R0130", "Operational risk", "op"),
    ("R0140", "Loss-absorbing capacity of technical provisions", "lac_tp"),
    ("R0150", "Loss-absorbing capacity of deferred taxes", "lac_dt"),
    ("R0200", "SCR excluding capital add-on", "=scr_excl_add_on"),
    ("R0210", "Capital add-on already set", "add_on"),
    ("R0220", "Solvency capital requirement", "scr"),
]


def flat(res) -> pd.DataFrame:
    return res.frame()


def s2501(res) -> pd.DataFrame:
    rows = []
    for code, label, node in S2501:
        if node == "=diversification":
            v = res.value("bscr") - sum(res.value(m) for m in ("mkt", "def", "life", "health", "nl", "bscr.intangible"))
        elif node == "=scr_excl_add_on":
            v = res.value("scr") - res.value("add_on")
        else:
            v = res.value(node)
        rows.append({"row": code, "label": label, "node": node.lstrip("="), "C0110_value_eur": v})
    return pd.DataFrame(rows)


def reconcile(res, second_floor: pd.DataFrame, abs_tol: float = 1.0, rel_tol: float = 1e-4) -> pd.DataFrame:
    """Compare our figures with the second floor's, node by node. The second floor is the reference."""
    ours = {(n["node"], v): n[v] for n in res.nodes for v in ("gross", "net")}
    labels = {n["node"]: n["label"] for n in res.nodes}
    rows = []
    for _, r in second_floor.iterrows():
        key = (str(r["node"]), str(r["view"]))
        sf = float(r["value_eur"])
        mine = ours.get(key)
        tol = 1e-6 if key[0] == "ratio" else max(abs_tol, rel_tol * abs(sf))
        if key[0] not in labels:
            status, diff = "unknown_node", None
        elif mine is None:
            status, diff = "only_second_floor", None
        else:
            diff = mine - sf
            status = "match" if abs(diff) <= tol else "differs"
        rows.append({"node": key[0], "label": labels.get(key[0], ""), "view": key[1], "ours": mine, "second_floor": sf,
                     "diff": diff, "rel_diff": (diff / sf) if diff is not None and sf else None, "tolerance": tol,
                     "status": status, "source": r.get("source")})
    have = {(str(a), str(b)) for a, b in zip(second_floor["node"], second_floor["view"])}
    for n in res.nodes:
        if n["level"] <= 1 and not n["node"].startswith("memo") and n["net"] is not None and (n["node"], "net") not in have:
            rows.append({"node": n["node"], "label": n["label"], "view": "net", "ours": n["net"], "second_floor": None,
                         "diff": None, "rel_diff": None, "tolerance": None, "status": "only_ours", "source": None})
    order = {n["node"]: i for i, n in enumerate(res.nodes)}
    out = pd.DataFrame(rows)
    if len(out):
        out["_o"] = out["node"].map(order).fillna(1e9)
        out = out.sort_values(["_o", "view"]).drop(columns="_o").reset_index(drop=True)
    return out


def recon_summary(rec: pd.DataFrame | None) -> dict | None:
    if rec is None:
        return None
    cnt = rec["status"].value_counts().to_dict()
    d = rec[rec["status"] == "differs"]
    worst = None
    if len(d):
        w = d.loc[d["diff"].abs().idxmax()]
        worst = {"node": w["node"], "view": w["view"], "diff": float(w["diff"]), "rel_diff": w["rel_diff"]}
    scr = rec[(rec["node"] == "scr") & (rec["view"] == "net")]
    return {"compared": int(len(rec)), "counts": cnt, "status": "match" if not len(d) and not cnt.get("unknown_node") else "differs",
            "worst": worst, "scr_diff": float(scr["diff"].iloc[0]) if len(scr) and pd.notna(scr["diff"].iloc[0]) else None}


def jsonable(o):
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [jsonable(v) for v in o]
    if isinstance(o, pd.DataFrame):
        return jsonable(o.to_dict("records"))
    if isinstance(o, (np.floating, float)):
        return None if np.isnan(o) or np.isinf(o) else float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if o is pd.NA or o is pd.NaT:
        return None
    if isinstance(o, pd.Timestamp):
        return o.date().isoformat()
    return o
