"""Counterparty default risk module (DR Art 189-202): type 1 (retro, banks, derivatives), type 2 (receivables).

Type 1 needs the risk-mitigating effect of retro (RM): computed by the caller from the underwriting modules
gross and net of retro, and allocated to each retrocessionaire by its recoverables unless given per row.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from ..ratings import cqs_from_ratings
from .agg import aggregate


def pd_of(row, dp: dict) -> tuple[float, str]:
    if pd.notna(row.get("pd_override")):
        return float(row["pd_override"]), "override"
    cqs = row.get("cqs")
    if pd.isna(cqs):
        r = row.get("rating")
        cqs = cqs_from_ratings(*str(r).split(";")) if pd.notna(r) else None
    if cqs is not None and not pd.isna(cqs):
        return dp["pd_by_cqs"][str(int(cqs))], f"cqs {int(cqs)}"
    if pd.notna(row.get("solvency_ratio")):
        ratio = float(row["solvency_ratio"])
        for floor, p in dp["pd_unrated_solvency_ii_by_ratio"]["floors"]:
            if ratio >= floor:
                return p, f"unrated, SII ratio {ratio:.0%}"
    return dp["pd_unrated"], "unrated"


def type1(inp, p, rm_total: float) -> dict:
    dp = p["default"]
    cp = inp.table("counterparties")
    rein = cp["kind"].isin(["reinsurer", "reinsurer_collateralised"])
    rec_all = float(cp.loc[rein, "recoverables_eur"].fillna(0).clip(lower=0).sum())
    rows = []
    for _, r in cp.iterrows():
        kind = r["kind"]
        rule = dp["lgd"][kind]
        rec = float(r["recoverables_eur"]) if pd.notna(r.get("recoverables_eur")) else 0.0
        if pd.notna(r.get("rm_eur")):
            rm, rm_src = float(r["rm_eur"]), "input"
        elif kind.startswith("reinsurer") and rec_all > 0:
            rm, rm_src = rm_total * max(rec, 0.0) / rec_all, "allocated by recoverables"
        else:
            rm, rm_src = 0.0, "none"
        expo = float(r["exposure_eur"]) if pd.notna(r.get("exposure_eur")) else 0.0
        coll = float(r["collateral_eur"]) if pd.notna(r.get("collateral_eur")) else 0.0
        F = float(r["collateral_factor"]) if pd.notna(r.get("collateral_factor")) else 1.0
        if rule.get("collateral_in_rate", True):
            lgd = max(rule["rate"] * (expo + rec + rule["rm_weight"] * rm - F * coll), 0.0)
        else:  # DR Art 192(2): the collateral is deducted after the loss rate
            lgd = max(rule["rate"] * (expo + rec + rule["rm_weight"] * rm) - F * coll, 0.0)
        pdv, pd_src = pd_of(r, dp)
        group = r["group"] if pd.notna(r.get("group")) else r["counterparty_id"]
        rows.append({"counterparty_id": r["counterparty_id"], "name": r.get("name"), "group": str(group), "kind": kind,
                     "exposure": expo, "recoverables": rec, "rm": rm, "rm_source": rm_src, "collateral": coll, "F": F,
                     "lgd": lgd, "pd": pdv, "pd_source": pd_src})
    det = pd.DataFrame(rows)
    if not len(det) or det["lgd"].sum() <= 0:
        return {"scr": 0.0, "sigma": 0.0, "sum_lgd": 0.0, "detail": det, "names": pd.DataFrame(), "rm_total": rm_total}
    # single-name exposures: LGD added up, PD = LGD-weighted average
    names = det.groupby("group").apply(
        lambda g: pd.Series({"lgd": g["lgd"].sum(),
                             "pd": float((g["pd"] * g["lgd"]).sum() / g["lgd"].sum()) if g["lgd"].sum() > 0 else float(g["pd"].mean())}),
        include_groups=False).reset_index()
    names = names[names["lgd"] > 0]
    pds = names.groupby("pd").agg(tlgd=("lgd", "sum"), slgd=("lgd", lambda x: float((x ** 2).sum()))).reset_index()
    pv, tl, sl = pds["pd"].to_numpy(float), pds["tlgd"].to_numpy(float), pds["slgd"].to_numpy(float)
    u = np.outer(pv * (1 - pv), pv * (1 - pv)) / (1.25 * (pv[:, None] + pv[None, :]) - np.outer(pv, pv))
    v_inter = float(tl @ u @ tl)
    v_intra = float(np.sum(1.5 * pv * (1 - pv) / (2.5 - pv) * sl))
    sigma = math.sqrt(max(v_inter + v_intra, 0.0))
    total = float(names["lgd"].sum())
    scr = total
    for share, mult in dp["type1_bands"]:
        if sigma <= share * total:
            scr = mult * sigma
            break
    return {"scr": scr, "sigma": sigma, "sum_lgd": total, "v_inter": v_inter, "v_intra": v_intra,
            "detail": det, "names": names, "rm_total": rm_total}


def type2(inp, p) -> dict:
    dp = p["default"]
    r = inp.table("receivables")
    if not len(r):
        return {"scr": 0.0, "overdue_intermediaries": 0.0, "other": 0.0, "detail": pd.DataFrame()}
    od = (r["kind"] == "intermediary") & r["overdue_3m"].fillna(False).astype(bool)
    a = float(r.loc[od, "amount_eur"].sum())
    b = float(r.loc[~od, "amount_eur"].sum())
    det = r.assign(factor=np.where(od, dp["type2_overdue_intermediary_factor"], dp["type2_factor"]))
    det["scr"] = det["amount_eur"] * det["factor"]
    return {"scr": dp["type2_overdue_intermediary_factor"] * a + dp["type2_factor"] * b,
            "overdue_intermediaries": a, "other": b, "detail": det, "negative": int((r["amount_eur"] < 0).sum())}


def default(inp, p, rm_total: float) -> dict:
    t1, t2 = type1(inp, p, rm_total), type2(inp, p)
    c = p["default"]["corr_type1_type2"]
    return {"sub": {"type1": t1, "type2": t2}, "scr": aggregate([t1["scr"], t2["scr"]], [[1, c], [c, 1]]),
            "undiversified": t1["scr"] + t2["scr"]}
