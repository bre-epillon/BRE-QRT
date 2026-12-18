"""Market risk module: interest, equity, property, spread, currency, concentration (DR Art 164-188).

Each function returns {"scr": float, "detail": DataFrame, "notes": [...], ...}. Market risk is computed once,
on the actual balance sheet (net of retro): its gross and net figures are the same.
"""

from __future__ import annotations

import math
from datetime import date

import numpy as np
import pandas as pd

from ..ratings import cqs_from_ratings
from ..tables import BONDS, EQUITIES
from .agg import aggregate, pos
from .curves import Curve, effective_duration, pv, z_spread


def _is(v) -> bool | None:
    return None if v is None or v is pd.NA or (isinstance(v, float) and math.isnan(v)) else bool(v)


def asset_cqs(row) -> int | None:
    if pd.notna(row.get("cqs")):
        return int(row["cqs"])
    r = row.get("rating")
    if r is None or r is pd.NA or (isinstance(r, float) and math.isnan(r)):
        return None
    return cqs_from_ratings(*str(r).split(";"))


def curves(inp) -> dict[str, Curve]:
    r = inp.table("rfr")
    return {c.upper(): Curve(g["maturity"].astype(float), g["rate"].astype(float)) for c, g in r.groupby("currency")}


def _years(as_at: date, d) -> float:
    return (pd.Timestamp(d) - pd.Timestamp(as_at)).days / 365.25


def project_bond(row, as_at: date):
    """Fixed-coupon bullet flows from the bond's terms, or None when the terms are incomplete."""
    mat, nom, cpn = row.get("maturity_date"), row.get("nominal_eur"), row.get("coupon_rate")
    if pd.isna(mat) or pd.isna(nom) or pd.isna(cpn) or pd.Timestamp(mat) <= pd.Timestamp(as_at):
        return None
    freq = int(row["coupon_frequency"]) if pd.notna(row.get("coupon_frequency")) else 1
    if freq not in (1, 2, 4, 12):
        return None
    step = 12 // freq
    t, cf, k = [], [], 0
    while True:
        d = pd.Timestamp(mat) - pd.DateOffset(months=step * k)
        if d <= pd.Timestamp(as_at):
            break
        t.append(_years(as_at, d))
        cf.append(float(nom) * float(cpn) / freq + (float(nom) if k == 0 else 0.0))
        k += 1
    return np.array(t[::-1]), np.array(cf[::-1])


def asset_flows(inp) -> dict[str, tuple]:
    """asset_id -> (t, cf, method) for interest-sensitive assets that have flows (given or projected)."""
    out = {}
    given = inp.table("asset_cashflows")
    by_id = {k: g for k, g in given.groupby("asset_id")} if len(given) else {}
    a = inp.table("assets")
    for _, row in a[a["asset_class"].isin(BONDS)].iterrows():
        if row["asset_id"] in by_id:
            g = by_id[row["asset_id"]].sort_values("t_years")
            out[row["asset_id"]] = (g["t_years"].to_numpy(float), g["amount_eur"].to_numpy(float), "cashflows")
            continue
        pr = project_bond(row, inp.as_at)
        if pr is not None:
            out[row["asset_id"]] = (pr[0], pr[1], "projected")
    return out


# ------------------------------------------------------------------ interest


def net_flows(lc: pd.DataFrame) -> pd.Series:
    """Net liability cash flow of each row: bel_net_eur when given, else bel_gross_eur - recoverables_eur."""
    gross = lc["bel_gross_eur"].astype(float) - lc["recoverables_eur"].astype(float)
    return lc["bel_net_eur"].astype(float).where(lc["bel_net_eur"].notna(), gross) if "bel_net_eur" in lc else gross


IR_VALUATIONS = ("z_spread", "rfr")


def interest(inp, p) -> dict:
    """Fall in own funds under the up and down curves (DR Art 165-167).

    Bonds with cash flows: valuation "z_spread" (default) prices them with a constant spread over the curve fitted to
    the market value; "rfr" (period.json ir_asset_valuation, as the second floor) discounts the cash flows at the
    risk-free curve only and takes the change of that value. Liabilities: net best-estimate cash flows by currency.
    """
    sh = p["interest"]
    how_assets = inp.meta.get("ir_asset_valuation") or "z_spread"
    cv = curves(inp)
    a = inp.table("assets")
    flows = asset_flows(inp)
    rows, notes = [], []
    d_up = d_down = 0.0
    for _, row in a[a["asset_class"].isin(BONDS)].iterrows():
        ccy = str(row["currency"]).upper()
        mv = float(row["market_value_eur"])
        c = cv.get(ccy)
        rec = {"item": row["asset_id"], "book": "asset", "currency": ccy, "base": mv, "method": "none",
               "z_spread": np.nan, "modified_duration": np.nan}
        if c is None:
            rec.update(up=mv, down=mv)
            rows.append(rec)
            continue
        cu, cd = c.shocked(sh, "up"), c.shocked(sh, "down")
        if row["asset_id"] in flows and how_assets == "rfr":
            t, cf, how = flows[row["asset_id"]]
            b = pv(t, cf, c.rate(t))
            rec.update(method=how + "_rfr", base=b, modified_duration=effective_duration(t, cf, c.rate(t), 0.0),
                       up=pv(t, cf, cu.rate(t)), down=pv(t, cf, cd.rate(t)), market_value=mv)
        elif row["asset_id"] in flows:
            t, cf, how = flows[row["asset_id"]]
            z = z_spread(t, cf, c.rate(t), mv)
            if z is not None:
                rec.update(method=how, z_spread=z, modified_duration=effective_duration(t, cf, c.rate(t), z),
                           up=pv(t, cf, cu.rate(t), z), down=pv(t, cf, cd.rate(t), z))
            else:  # flows do not price to the market value: scale their present value instead
                b = pv(t, cf, c.rate(t))
                rec.update(method=how + "_ratio", up=mv * pv(t, cf, cu.rate(t)) / b, down=mv * pv(t, cf, cd.rate(t)) / b)
        else:
            dur = row.get("modified_duration")
            how = "duration"
            if pd.isna(dur) and pd.notna(row.get("maturity_date")):
                T = max(_years(inp.as_at, row["maturity_date"]), 0.0)
                dur, how = T / (1 + float(c.rate(max(T, 1e-9)))), "maturity_proxy"
            if pd.isna(dur):
                rec.update(up=mv, down=mv)
                rows.append(rec)
                continue
            D = max(float(dur), 0.0)
            rec.update(method=how, modified_duration=D,
                       up=mv * (1 - D * float(cu.rate(D) - c.rate(D))),
                       down=mv * (1 - D * float(cd.rate(D) - c.rate(D))))
        rows.append(rec)
    for r in rows:
        d_up += r["up"] - r["base"]
        d_down += r["down"] - r["base"]
    l_up = l_down = 0.0
    lc = inp.table("liability_cashflows")
    for ccy, g in lc.groupby(lc["currency"].str.upper()) if len(lc) else []:
        c = cv.get(ccy)
        if c is None:
            continue
        g = g.assign(net=net_flows(g))
        has_gross = bool(g["bel_gross_eur"].notna().any())
        g = g.groupby("t_years", as_index=False)[["bel_gross_eur", "recoverables_eur", "net"]].sum(min_count=1)
        t = g["t_years"].to_numpy(float)
        net = g["net"].fillna(0.0).to_numpy(float)
        base, up, down = pv(t, net, c.rate(t)), pv(t, net, c.shocked(sh, "up").rate(t)), pv(t, net, c.shocked(sh, "down").rate(t))
        rows.append({"item": f"BEL net {ccy}", "book": "liability", "currency": ccy, "method": "cashflows", "base": base,
                     "up": up, "down": down, "z_spread": np.nan, "modified_duration": np.nan,
                     "bel_gross": pv(t, g["bel_gross_eur"].fillna(0.0).to_numpy(float), c.rate(t)) if has_gross else np.nan,
                     "recoverables": pv(t, g["recoverables_eur"].fillna(0.0).to_numpy(float), c.rate(t)) if has_gross else np.nan})
        l_up += up - base
        l_down += down - base
    loss_up = l_up - d_up        # fall in own funds = rise in liabilities - rise in assets
    loss_down = l_down - d_down
    det = pd.DataFrame(rows)
    if len(det):
        det["delta_up"] = det["up"] - det["base"]
        det["delta_down"] = det["down"] - det["base"]
    weak = det.loc[(det.get("book") == "asset") & det["method"].isin(["none", "duration", "maturity_proxy", "cashflows_ratio", "projected_ratio"]), ["item", "method"]] if len(det) else pd.DataFrame()
    return {"scr": pos(max(loss_up, loss_down)), "loss_up": loss_up, "loss_down": loss_down,
            "direction": "up" if loss_up >= loss_down else "down", "detail": det,
            "approximated": weak.to_dict("records") if len(weak) else []}


# ------------------------------------------------------------------ spread


def _bands(table, dur: float) -> float:
    for upper, a, b, lower in table:
        if upper is None or dur <= upper:
            return min(a + b * (dur - lower), 1.0)
    raise ValueError("bands")


def spread_class(row, cqs) -> str:
    """exempt (DR 180(2)) | government (180(3)) | covered (180(1)) | corporate (176)."""
    ex = _is(row.get("spread_exempt"))
    if ex is True:
        return "exempt"
    eea = _is(row.get("eea_government")) is True
    dom = _is(row.get("domestic_currency")) is not False
    cls = row["asset_class"]
    if cls == "gov_bond":
        if dom and eea:
            return "government" if ex is False else "exempt"
        return "government" if dom else "corporate"
    if cls == "covered_bond" and cqs in (0, 1):
        return "covered"
    return "corporate"


def spread(inp, p, durations: dict) -> dict:
    sp = p["spread"]
    a = inp.table("assets")
    rows = []
    for _, row in a[a["asset_class"].isin(BONDS)].iterrows():
        cqs = asset_cqs(row)
        cls = spread_class(row, cqs)
        dur = row.get("modified_duration")
        dsrc = "input"
        if pd.isna(dur):
            dur, dsrc = durations.get(row["asset_id"], (np.nan, "none"))
        if pd.isna(dur) and pd.notna(row.get("maturity_date")):
            dur, dsrc = max(_years(inp.as_at, row["maturity_date"]), 0.0), "maturity_proxy"
        if pd.isna(dur):
            dur, dsrc = 0.0, "none"
        d = max(float(dur), sp["duration_floor"])
        key = "unrated" if cqs is None else str(cqs)
        if cls == "exempt":
            stress = 0.0
        elif cls == "government":
            stress = _bands(sp["government"].get(key) or sp["corporate"]["unrated"], d)
        elif cls == "covered":
            stress = _bands(sp["covered"][key], d)
        else:
            stress = _bands(sp["corporate"][key], d)
        mv = float(row["market_value_eur"])
        rows.append({"asset_id": row["asset_id"], "issuer": row.get("issuer"), "asset_class": row["asset_class"],
                     "spread_class": cls, "cqs": key, "duration": d, "duration_source": dsrc,
                     "market_value": mv, "stress": stress, "scr": mv * stress})
    det = pd.DataFrame(rows)
    return {"scr": float(det["scr"].sum()) if len(det) else 0.0, "detail": det,
            "no_duration": det.loc[det["duration_source"].isin(["none", "maturity_proxy"]), "asset_id"].tolist() if len(det) else []}


# ------------------------------------------------------------------ equity, property


def equity(inp, p) -> dict:
    eq = p["equity"]
    sa = float(inp.scalar("equity_symmetric_adjustment", 0.0) or 0.0)
    a = inp.table("assets")
    rows = []
    for _, row in a[a["asset_class"].isin(EQUITIES)].iterrows():
        s = eq["shocks"][row["asset_class"]]
        shock = s["base"] + s["sa_weight"] * sa
        mv = float(row["market_value_eur"])
        rows.append({"asset_id": row["asset_id"], "asset_class": row["asset_class"], "group": s["group"],
                     "market_value": mv, "shock": shock, "scr": mv * shock})
    det = pd.DataFrame(rows)
    t1 = float(det.loc[det["group"] == "type1", "scr"].sum()) if len(det) else 0.0
    t2 = float(det.loc[det["group"] == "type2", "scr"].sum()) if len(det) else 0.0
    c = eq["corr_type1_type2"]
    return {"scr": aggregate([t1, t2], [[1, c], [c, 1]]), "type1": t1, "type2": t2, "sa": sa, "detail": det}


def property_(inp, p) -> dict:
    a = inp.table("assets")
    mv = float(a.loc[a["asset_class"] == "property", "market_value_eur"].sum())
    return {"scr": mv * p["property"]["shock"], "exposure": mv, "detail": pd.DataFrame()}


# ------------------------------------------------------------------ currency


def currency(inp, p) -> dict:
    cu = p["currency"]
    t = inp.table("currency_exposure")
    rows = []
    for _, r in t.iterrows():
        ccy = str(r["currency"]).upper()
        if ccy == inp.currency:
            continue
        shock = cu["pegged"].get(ccy, cu["shock"])
        net = float(r["assets_eur"]) - float(r["liabilities_eur"])
        up, down = -shock * net, shock * net   # loss when the currency rises / falls against EUR
        rows.append({"currency": ccy, "assets": float(r["assets_eur"]), "liabilities": float(r["liabilities_eur"]),
                     "net": net, "shock": shock, "loss_up": up, "loss_down": down, "scr": pos(max(up, down)),
                     "binding": "up" if up >= down else "down"})
    det = pd.DataFrame(rows)
    return {"scr": float(det["scr"].sum()) if len(det) else 0.0, "detail": det}


# ------------------------------------------------------------------ concentration


def concentration(inp, p) -> dict:
    cp = p["concentration"]
    a = inp.table("assets").copy()
    base = a["in_conc_base"].astype("object").where(a["in_conc_base"].notna(), a["asset_class"] != "cash_at_bank").astype(bool)
    assets_xl = float(a.loc[base, "market_value_eur"].sum())
    rows = []
    for _, row in a.iterrows():
        if row["asset_class"] == "cash_at_bank":
            continue
        ex = _is(row.get("conc_exempt"))
        if ex is None:
            ex = bool(_is(row.get("eea_government"))) and _is(row.get("domestic_currency")) is not False and row["asset_class"] == "gov_bond"
        if ex:
            continue
        cqs = asset_cqs(row)
        name = row.get("issuer_group")
        if pd.isna(name):
            name = row.get("issuer") if pd.notna(row.get("issuer")) else row["asset_id"]
        rows.append({"name": str(name), "asset_id": row["asset_id"], "asset_class": row["asset_class"],
                     "mv": float(row["market_value_eur"]), "cqs": cqs})
    ex = pd.DataFrame(rows)
    names = []
    for name, g in (ex.groupby("name") if len(ex) else []):
        e = float(g["mv"].sum())
        if e <= 0:
            continue
        if (g["asset_class"] == "property").all():
            ct, gi, step = cp["property_threshold"], cp["property_g"], "property"
        else:
            cq = g["cqs"].astype("float").fillna(cp["unrated_cqs_for_average"])
            step_i = int(math.ceil(float((cq * g["mv"]).sum() / e) - 1e-12))
            unrated = g["cqs"].isna().all()
            step = "unrated" if unrated else str(min(step_i, 6))
            ct, gi = cp["threshold"][step], cp["g"][step]
            if (g["asset_class"] == "covered_bond").all() and not unrated and step_i <= 1:
                ct = cp["covered_bond_threshold_cqs01"]
        xs = max(0.0, e - ct * assets_xl)
        names.append({"name": name, "exposure": e, "cqs": step, "threshold": ct, "excess": xs, "g": gi, "scr": xs * gi,
                      "share_of_assets_xl": e / assets_xl if assets_xl else np.nan})
    det = pd.DataFrame(names)
    scr = float(np.sqrt((det["scr"] ** 2).sum())) if len(det) else 0.0
    return {"scr": scr, "assets_xl": assets_xl, "detail": det}


# ------------------------------------------------------------------ module


def market(inp, p) -> dict:
    ir = interest(inp, p)
    durations = {}
    if len(ir["detail"]):
        d = ir["detail"]
        for _, r in d[(d["book"] == "asset") & d["method"].isin(["cashflows", "projected"])].iterrows():
            durations[r["item"]] = (r["modified_duration"], "cashflows")
    sub = {"interest": ir, "equity": equity(inp, p), "property": property_(inp, p),
           "spread": spread(inp, p, durations), "currency": currency(inp, p), "concentration": concentration(inp, p)}
    from ..params import matrix

    A = p["market"]["A_if_up"] if ir["direction"] == "up" else p["market"]["A_if_down"]
    corr = matrix(p["market"]["corr"], A)
    vals = [sub[k]["scr"] for k in p["market"]["submodules"]]
    return {"sub": sub, "scr": aggregate(vals, corr), "A": A, "undiversified": float(sum(vals))}
