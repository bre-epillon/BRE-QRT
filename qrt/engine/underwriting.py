"""Underwriting modules: non-life (DR Art 114-135), life (136-143), health (144-163); one view at a time.

view = "gross" (before retro: the hypothetical requirement without risk mitigation) or "net" (after retro:
the regulatory figure). Scenario sub-modules (lapse, life, SLT health, health cat) and the cat perils are
inputs; premium & reserve risk is computed from the volume measures.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from ..params import matrix
from .agg import aggregate, pos


def _num(v, default=0.0) -> float:
    return default if v is None or pd.isna(v) else float(v)


COMPONENTS = ("premium_next12_eur", "premium_last12_eur", "fp_existing_eur", "fp_future_eur", "reserves_eur")


def geo_div(inp, view: str, code: str, given, div_one) -> tuple[float, str, dict]:
    """Geographical diversification factor of a segment (DR Art 116(5), Annex III) and how it was set."""
    if code in div_one:
        return 1.0, "1 by DR Annex III(5)", {}
    if given is not None and not pd.isna(given):
        return float(given), "input", {}
    reg = inp.table("prem_res_regions")
    reg = reg[(reg["segment"] == code) & (reg["view"] == view)]
    if not len(reg):
        return 1.0, "1 (no regional split)", {}
    v = (reg[["premium_next12_eur", "premium_last12_eur"]].astype(float).max(axis=1)
         + reg["fp_existing_eur"].astype(float) + reg["fp_future_eur"].astype(float) + reg["reserves_eur"].astype(float))
    tot = float(v.sum())
    sums = {c: float(reg[c].astype(float).sum()) for c in COMPONENTS}
    if tot == 0:
        return 1.0, "1 (regional volumes add up to 0)", sums
    return float((v ** 2).sum()) / tot ** 2, f"computed from {len(reg)} regions", sums


def prem_res(inp, view: str, seg_params: dict, seg_corr, mult: float, geo_w, div_one=()) -> dict:
    vol = inp.table("prem_res_volumes")
    vol = vol[(vol["view"] == view) & vol["segment"].isin(list(seg_params))]
    codes = list(seg_params)
    sv = np.zeros(len(codes))
    rows, floored = [], []
    for i, code in enumerate(codes):
        r = vol[vol["segment"] == code]
        if not len(r):
            continue
        r = r.iloc[0]
        P, Pl = _num(r["premium_next12_eur"]), _num(r["premium_last12_eur"])
        vprem = max(P, Pl) + _num(r["fp_existing_eur"]) + _num(r["fp_future_eur"])
        vres = _num(r["reserves_eur"])
        if vprem < 0 or vres < 0:
            floored.append(code)
        vprem, vres = max(vprem, 0.0), max(vres, 0.0)
        sp = seg_params[code]["sigma_prem"] * _num(r.get("np_factor"), 1.0)
        sr = seg_params[code]["sigma_res"]
        tot = vprem + vres
        sigma = math.sqrt(sp * sp * vprem * vprem + sp * sr * vprem * vres + sr * sr * vres * vres) / tot if tot > 0 else 0.0
        div, div_src, sums = geo_div(inp, view, code, r.get("geo_div"), div_one)
        off = [c for c in COMPONENTS if sums and abs(sums[c] - _num(r[c])) > 1.0]
        V = tot * (geo_w[0] + geo_w[1] * div)
        sv[i] = sigma * V
        rows.append({"segment": code, "label": seg_params[code]["label"], "view": view, "v_prem": vprem, "v_res": vres,
                     "sigma_prem": sp, "sigma_res": sr, "sigma": sigma, "geo_div": div, "geo_div_source": div_src,
                     "regions_differ": ", ".join(off), "volume": V,
                     "sigma_x_volume": sigma * V, "standalone_scr": mult * sigma * V})
    det = pd.DataFrame(rows)
    vtot = float(det["volume"].sum()) if len(det) else 0.0
    s = math.sqrt(max(float(sv @ np.asarray(seg_corr, float) @ sv), 0.0))
    return {"scr": mult * s, "sigma": s / vtot if vtot else 0.0, "volume": vtot, "detail": det,
            "provided": bool(len(det)), "floored": floored,
            "undiversified": float(det["standalone_scr"].sum()) if len(det) else 0.0}


def scenario(inp, module: str, view: str) -> dict:
    """submodule -> loss (floored at 0) for one module and view; plus whether the module has any row."""
    u = inp.table("uw_scenarios")
    m = u[u["module"] == module]
    v = m[m["view"] == view]
    vals = {str(k): float(x) for k, x in zip(v["submodule"], v["loss_eur"])}
    return {"values": vals, "provided": bool(len(m))}


def lapse_of(vals: dict) -> tuple[float, str]:
    opts = {k: vals.get(k, 0.0) for k in ("lapse_up", "lapse_down", "lapse_mass")}
    k = max(opts, key=lambda x: opts[x])
    return pos(opts[k]), k


# ------------------------------------------------------------------ non-life


def cat(inp, view: str, p) -> dict:
    c = inp.table("nl_cat")
    c = c[c["view"] == view]
    get = lambda g, peril: pos(c.loc[(c["group"] == g) & (c["peril"] == peril), "loss_eur"].sum())  # noqa: E731
    cp = p["nonlife"]["cat"]
    perils = {f"natcat.{k}": get("natcat", k) for k in cp["natcat_perils"]}
    perils.update({f"manmade.{k}": get("manmade", k) for k in cp["manmade_perils"]})
    perils.update({f"other.{k}": get("other", k) for k in cp["other_groups"]})
    nat = math.sqrt(sum(perils[f"natcat.{k}"] ** 2 for k in cp["natcat_perils"]))
    npp = get("np_property", "np_property")
    mm = math.sqrt(sum(perils[f"manmade.{k}"] ** 2 for k in cp["manmade_perils"]))
    g = [perils[f"other.{k}"] for k in cp["other_groups"]]
    oth = math.sqrt((g[0] + g[1]) ** 2 + g[2] ** 2 + g[3] ** 2 + g[4] ** 2)
    total = math.sqrt((nat + npp) ** 2 + mm ** 2 + oth ** 2)
    return {"scr": total, "natcat": nat, "np_property": npp, "manmade": mm, "other": oth, "perils": perils,
            "provided": bool(len(inp.table("nl_cat"))),
            "undiversified": nat + npp + mm + oth}


def nonlife(inp, p, view: str) -> dict:
    nl = p["nonlife"]
    pr = prem_res(inp, view, nl["segments"], nl["segment_corr"], nl["prem_res_multiplier"], nl["geo_div_weights"],
                  nl.get("geo_div_one", ()))
    sc = scenario(inp, "nl", view)
    lapse = pos(sc["values"].get("lapse", 0.0))
    ct = cat(inp, view, p)
    vals = [pr["scr"], lapse, ct["scr"]]
    return {"scr": aggregate(vals, nl["corr"]), "undiversified": float(sum(vals)),
            "sub": {"prem_res": pr, "lapse": {"scr": lapse, "provided": sc["provided"]}, "cat": ct}}


# ------------------------------------------------------------------ life


def life(inp, p, view: str) -> dict:
    lp = p["life"]
    sc = scenario(inp, "life", view)
    v = sc["values"]
    lapse, binding = lapse_of(v)
    sub = {k: pos(v.get(k, 0.0)) for k in lp["submodules"] if k != "lapse"}
    sub["lapse"] = lapse
    vals = [sub[k] for k in lp["submodules"]]
    return {"scr": aggregate(vals, matrix(lp["corr"])), "undiversified": float(sum(vals)), "sub": sub,
            "lapse_binding": binding, "provided": sc["provided"]}


# ------------------------------------------------------------------ health


def health(inp, p, view: str) -> dict:
    hp = p["health"]
    sl = scenario(inp, "health_slt", view)
    lapse, binding = lapse_of(sl["values"])
    slt_sub = {k: pos(sl["values"].get(k, 0.0)) for k in hp["slt_submodules"] if k != "lapse"}
    slt_sub["lapse"] = lapse
    slt_vals = [slt_sub[k] for k in hp["slt_submodules"]]
    slt = aggregate(slt_vals, matrix(hp["slt_corr"]))

    pr = prem_res(inp, view, hp["segments"], hp["segment_corr"], p["nonlife"]["prem_res_multiplier"],
                  p["nonlife"]["geo_div_weights"], hp.get("geo_div_one", ()))
    ns = scenario(inp, "health_nslt", view)
    nslt_lapse = pos(ns["values"].get("lapse", 0.0))
    nslt = aggregate([pr["scr"], nslt_lapse], hp["nslt_corr"])

    hc = scenario(inp, "health_cat", view)
    cat_sub = {k: pos(hc["values"].get(k, 0.0)) for k in hp["cat_submodules"]}
    hcat = math.sqrt(sum(x * x for x in cat_sub.values()))

    vals = [slt, nslt, hcat]
    return {"scr": aggregate(vals, hp["corr"]), "undiversified": float(sum(vals)),
            "sub": {"slt": {"scr": slt, "sub": slt_sub, "undiversified": float(sum(slt_vals)), "provided": sl["provided"],
                            "lapse_binding": binding},
                    "nslt": {"scr": nslt, "undiversified": pr["scr"] + nslt_lapse,
                             "sub": {"prem_res": pr, "lapse": {"scr": nslt_lapse, "provided": ns["provided"]}}},
                    "cat": {"scr": hcat, "sub": cat_sub, "undiversified": float(sum(cat_sub.values())), "provided": hc["provided"]}}}
