"""inputs + parameter set -> the results tree, its detail tables and the result checks.

Nodes (CONTRACT.md section 4) carry gross (before retro) and net (after retro, the regulatory figure),
the undiversified sum of their children and the diversification. Unknown is None, never 0.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .. import params as P
from ..inputs import check, status_of
from .agg import aggregate
from .default import default
from .market import market
from .underwriting import health, life, nonlife

LABELS = {
    "scr": "Solvency capital requirement", "bscr": "Basic SCR",
    "mkt": "Market risk", "mkt.interest": "Interest rate risk", "mkt.equity": "Equity risk",
    "mkt.property": "Property risk", "mkt.spread": "Spread risk", "mkt.currency": "Currency risk",
    "mkt.concentration": "Market risk concentrations",
    "def": "Counterparty default risk", "def.type1": "Type 1 exposures", "def.type2": "Type 2 exposures",
    "life": "Life underwriting risk", "life.mortality": "Mortality risk", "life.longevity": "Longevity risk",
    "life.disability": "Disability-morbidity risk", "life.lapse": "Lapse risk", "life.expense": "Life expense risk",
    "life.revision": "Revision risk", "life.cat": "Life catastrophe risk",
    "health": "Health underwriting risk", "health.slt": "SLT health", "health.slt.mortality": "Mortality risk",
    "health.slt.longevity": "Longevity risk", "health.slt.disability": "Disability-morbidity risk",
    "health.slt.lapse": "Lapse risk", "health.slt.expense": "Expense risk", "health.slt.revision": "Revision risk",
    "health.nslt": "NSLT health", "health.nslt.prem_res": "Premium and reserve risk", "health.nslt.lapse": "Lapse risk",
    "health.cat": "Health catastrophe risk", "health.cat.mass_accident": "Mass accident",
    "health.cat.accident_concentration": "Accident concentration", "health.cat.pandemic": "Pandemic",
    "nl": "Non-life underwriting risk", "nl.prem_res": "Premium and reserve risk", "nl.lapse": "Lapse risk",
    "nl.cat": "Catastrophe risk", "nl.cat.natcat": "Natural catastrophe", "nl.cat.np_property": "Non-proportional property reinsurance",
    "nl.cat.manmade": "Man-made catastrophe", "nl.cat.other": "Other non-life catastrophe",
    "bscr.intangible": "Intangible asset risk",
    "op": "Operational risk", "lac_tp": "Loss-absorbing capacity of technical provisions",
    "lac_dt": "Loss-absorbing capacity of deferred taxes", "add_on": "Capital add-on",
    "own_funds": "Eligible own funds to meet the SCR", "ratio": "Solvency ratio",
    "memo.uw": "Underwriting modules, diversified (life, health, non-life)", "memo.rm_reinsurance": "Risk-mitigating effect of retro (RM)",
}
for _g, _ps in (("natcat", ("windstorm", "earthquake", "flood", "hail", "subsidence")),
                ("manmade", ("motor", "marine", "aviation", "fire", "liability", "credit_suretyship")),
                ("other", ("group1", "group2", "group3", "group4", "group5"))):
    for _p in _ps:
        LABELS[f"nl.cat.{_g}.{_p}"] = _p.replace("_", " ").capitalize()


@dataclass
class Result:
    nodes: list[dict]
    details: dict[str, pd.DataFrame]
    facts: dict
    checks: list[dict] = field(default_factory=list)

    def node(self, code: str) -> dict:
        return next(n for n in self.nodes if n["node"] == code)

    def value(self, code: str, view: str = "net"):
        return self.node(code)[view]

    @property
    def status(self) -> str:
        return status_of(self.checks)

    def frame(self) -> pd.DataFrame:
        return pd.DataFrame(self.nodes)


class _Tree:
    def __init__(self):
        self.nodes: list[dict] = []

    def add(self, code, parent, gross, net, undiv_gross=None, undiv_net=None, missing=False, note=None):
        level = 0 if parent is None else next(n["level"] for n in self.nodes if n["node"] == parent) + 1
        self.nodes.append({"node": code, "label": LABELS.get(code, code), "parent": parent, "level": level,
                           "gross": gross, "net": net, "undiversified_gross": undiv_gross, "undiversified_net": undiv_net,
                           "diversification_gross": None if undiv_gross is None or gross is None else undiv_gross - gross,
                           "diversification_net": None if undiv_net is None or net is None else undiv_net - net,
                           "input_missing": bool(missing), "note": note})


def compute(inp, p: dict | None = None) -> Result:
    p = p or P.load(inp.meta.get("params"))
    t = _Tree()
    details: dict[str, pd.DataFrame] = {}
    facts: dict = {"params": p["id"], "params_verified_by": p["review"]["verified_by"]}
    missing: list[str] = []
    on = {m: inp.in_scope(m) for m in ("mkt", "def", "life", "health", "nl")}

    # underwriting modules, both views
    uw = {}
    for view in ("gross", "net"):
        uw[view] = {"nl": nonlife(inp, p, view) if on["nl"] else None,
                    "life": life(inp, p, view) if on["life"] else None,
                    "health": health(inp, p, view) if on["health"] else None}
    bp = p["bscr"]
    order = bp["modules"]
    corr = P.matrix(bp["corr"])
    idx = [order.index(m) for m in ("life", "health", "nl")]
    sub_corr = corr[[[i] for i in idx], idx]
    uw_div = {v: aggregate([(uw[v][m] or {}).get("scr", 0.0) for m in ("life", "health", "nl")], sub_corr) for v in uw}
    rm_override = inp.scalar("rm_reinsurance_eur")
    rm_total = float(rm_override) if rm_override is not None else max(uw_div["gross"] - uw_div["net"], 0.0)
    facts["rm_reinsurance"] = {"value": rm_total, "method": "scalar rm_reinsurance_eur" if rm_override is not None else
                               "diversified underwriting modules gross minus net (life, health, non-life)"}

    mk = market(inp, p) if on["mkt"] else None
    df = default(inp, p, rm_total) if on["def"] else None

    # ---- market
    t.add("scr", None, None, None)
    t.add("bscr", "scr", None, None)
    if mk:
        t.add("mkt", "bscr", mk["scr"], mk["scr"], mk["undiversified"], mk["undiversified"])
        for k in p["market"]["submodules"]:
            v = mk["sub"][k]["scr"]
            miss = (k == "currency" and not inp.has("currency_exposure")) or \
                   (k == "interest" and not (inp.has("liability_cashflows") or inp.has("assets")))
            if miss:
                missing.append(f"mkt.{k}")
            t.add(f"mkt.{k}", "mkt", v, v, missing=miss)
        facts["interest"] = {"direction": mk["sub"]["interest"]["direction"], "A": mk["A"],
                             "asset_valuation": inp.meta.get("ir_asset_valuation") or "z_spread",
                             "loss_up": mk["sub"]["interest"]["loss_up"], "loss_down": mk["sub"]["interest"]["loss_down"]}
        facts["equity"] = {"symmetric_adjustment": mk["sub"]["equity"]["sa"], "type1": mk["sub"]["equity"]["type1"],
                           "type2": mk["sub"]["equity"]["type2"]}
        facts["concentration_assets_xl"] = mk["sub"]["concentration"]["assets_xl"]
        details["mkt_interest"] = mk["sub"]["interest"]["detail"]
        details["mkt_equity"] = mk["sub"]["equity"]["detail"]
        details["mkt_spread"] = mk["sub"]["spread"]["detail"]
        details["mkt_currency"] = mk["sub"]["currency"]["detail"]
        details["mkt_concentration"] = mk["sub"]["concentration"]["detail"]
    else:
        t.add("mkt", "bscr", 0.0, 0.0, note="declared not applicable")

    # ---- default
    if df:
        t.add("def", "bscr", df["scr"], df["scr"], df["undiversified"], df["undiversified"])
        for k in ("type1", "type2"):
            v = df["sub"][k]["scr"]
            miss = not inp.has("counterparties" if k == "type1" else "receivables")
            if miss:
                missing.append(f"def.{k}")
            t.add(f"def.{k}", "def", v, v, missing=miss)
        t1 = df["sub"]["type1"]
        facts["default_type1"] = {k: t1.get(k) for k in ("sigma", "sum_lgd", "v_inter", "v_intra", "rm_total")}
        details["def_type1"] = t1["detail"]
        details["def_type1_names"] = t1["names"]
        details["def_type2"] = df["sub"]["type2"]["detail"]
    else:
        t.add("def", "bscr", 0.0, 0.0, note="declared not applicable")

    # ---- life
    if on["life"]:
        g, n = uw["gross"]["life"], uw["net"]["life"]
        miss = not n["provided"]
        if miss:
            missing.append("life")
        t.add("life", "bscr", g["scr"], n["scr"], g["undiversified"], n["undiversified"], missing=miss)
        for k in p["life"]["submodules"]:
            t.add(f"life.{k}", "life", g["sub"][k], n["sub"][k],
                  note=f"max of lapse up / down / mass: {n['lapse_binding']}" if k == "lapse" else None)
    else:
        t.add("life", "bscr", 0.0, 0.0, note="declared not applicable")

    # ---- health
    if on["health"]:
        g, n = uw["gross"]["health"], uw["net"]["health"]
        t.add("health", "bscr", g["scr"], n["scr"], g["undiversified"], n["undiversified"])
        gs, ns_ = g["sub"], n["sub"]
        miss = not ns_["slt"]["provided"]
        if miss:
            missing.append("health.slt")
        t.add("health.slt", "health", gs["slt"]["scr"], ns_["slt"]["scr"], gs["slt"]["undiversified"], ns_["slt"]["undiversified"], missing=miss)
        for k in p["health"]["slt_submodules"]:
            t.add(f"health.slt.{k}", "health.slt", gs["slt"]["sub"][k], ns_["slt"]["sub"][k])
        t.add("health.nslt", "health", gs["nslt"]["scr"], ns_["nslt"]["scr"], gs["nslt"]["undiversified"], ns_["nslt"]["undiversified"])
        for k in ("prem_res", "lapse"):
            prov = ns_["nslt"]["sub"][k]["provided"]
            if not prov:
                missing.append(f"health.nslt.{k}")
            t.add(f"health.nslt.{k}", "health.nslt", gs["nslt"]["sub"][k]["scr"], ns_["nslt"]["sub"][k]["scr"], missing=not prov)
        miss = not ns_["cat"]["provided"]
        if miss:
            missing.append("health.cat")
        t.add("health.cat", "health", gs["cat"]["scr"], ns_["cat"]["scr"], gs["cat"]["undiversified"], ns_["cat"]["undiversified"], missing=miss)
        for k in p["health"]["cat_submodules"]:
            t.add(f"health.cat.{k}", "health.cat", gs["cat"]["sub"][k], ns_["cat"]["sub"][k])
        details["health_nslt_prem_res"] = pd.concat([gs["nslt"]["sub"]["prem_res"]["detail"], ns_["nslt"]["sub"]["prem_res"]["detail"]], ignore_index=True)
    else:
        t.add("health", "bscr", 0.0, 0.0, note="declared not applicable")

    # ---- non-life
    if on["nl"]:
        g, n = uw["gross"]["nl"], uw["net"]["nl"]
        t.add("nl", "bscr", g["scr"], n["scr"], g["undiversified"], n["undiversified"])
        for k in ("prem_res", "lapse"):
            prov = n["sub"][k]["provided"]
            if not prov:
                missing.append(f"nl.{k}")
            t.add(f"nl.{k}", "nl", g["sub"][k]["scr"], n["sub"][k]["scr"], missing=not prov)
        gc, nc = g["sub"]["cat"], n["sub"]["cat"]
        if not nc["provided"]:
            missing.append("nl.cat")
        t.add("nl.cat", "nl", gc["scr"], nc["scr"], gc["undiversified"], nc["undiversified"], missing=not nc["provided"])
        for k in ("natcat", "np_property", "manmade", "other"):
            und = None
            t.add(f"nl.cat.{k}", "nl.cat", gc[k], nc[k], und, und)
            for pk in gc["perils"]:
                if pk.startswith(k + "."):
                    t.add(f"nl.cat.{pk}", f"nl.cat.{k}", gc["perils"][pk], nc["perils"][pk])
        details["nl_prem_res"] = pd.concat([g["sub"]["prem_res"]["detail"], n["sub"]["prem_res"]["detail"]], ignore_index=True)
        facts["nl_prem_res_sigma"] = {"gross": g["sub"]["prem_res"]["sigma"], "net": n["sub"]["prem_res"]["sigma"]}
    else:
        t.add("nl", "bscr", 0.0, 0.0, note="declared not applicable")

    # ---- BSCR
    intang = float(inp.scalar("intangible_assets_eur", 0.0) or 0.0) * bp["intangible_factor"]
    t.add("bscr.intangible", "bscr", intang, intang)
    mods = {m: next(x for x in t.nodes if x["node"] == m) for m in order}
    bscr = {v: aggregate([mods[m][v] for m in order], corr) + intang for v in ("gross", "net")}
    und = {v: sum(mods[m][v] for m in order) + intang for v in ("gross", "net")}
    b = next(x for x in t.nodes if x["node"] == "bscr")
    b.update(gross=bscr["gross"], net=bscr["net"], undiversified_gross=und["gross"], undiversified_net=und["net"],
             diversification_gross=und["gross"] - bscr["gross"], diversification_net=und["net"] - bscr["net"])

    # ---- operational risk (net only: it uses gross volumes but is one figure)
    op, op_facts = operational(inp, p, bscr["net"])
    if op is None:
        missing.append("op")
    facts["operational"] = op_facts
    t.add("op", "scr", None, op or 0.0, missing=op is None)

    lac_tp = float(inp.scalar("lac_tp_eur", 0.0) or 0.0)
    lac_tp = -abs(lac_tp) if lac_tp else 0.0
    t.add("lac_tp", "scr", None, lac_tp)
    lac_dt, ld = lac_deferred_tax(inp, bscr["net"] + (op or 0.0) + lac_tp)
    facts["lac_dt"] = ld
    if lac_dt is None:
        missing.append("lac_dt")
    t.add("lac_dt", "scr", None, lac_dt or 0.0, missing=lac_dt is None, note=ld["method"])
    add_on = float(inp.scalar("capital_add_on_eur", 0.0) or 0.0)
    t.add("add_on", "scr", None, add_on)
    scr = bscr["net"] + (op or 0.0) + lac_tp + (lac_dt or 0.0) + add_on
    s = t.nodes[0]
    s.update(net=scr)

    # ---- own funds, ratio
    of, of_facts = own_funds(inp, p, scr)
    facts["own_funds"] = of_facts
    t.add("own_funds", None, None, of, note=of_facts.get("method"))
    t.add("ratio", None, None, of / scr if of is not None and scr > 0 else None)
    t.add("memo.uw", None, uw_div["gross"], uw_div["net"],
          sum((uw["gross"][m] or {}).get("scr", 0.0) for m in ("life", "health", "nl")),
          sum((uw["net"][m] or {}).get("scr", 0.0) for m in ("life", "health", "nl")))
    t.add("memo.rm_reinsurance", None, None, rm_total, note=facts["rm_reinsurance"]["method"])

    res = Result(t.nodes, {k: v for k, v in details.items() if v is not None}, facts)
    res.checks = result_checks(inp, p, res, mk, df, uw, missing)
    return res


def operational(inp, p, bscr: float):
    o = p["operational"]
    keys = ["op_earn_life_eur", "op_earn_life_ul_eur", "op_pearn_life_eur", "op_pearn_life_ul_eur", "op_earn_nl_eur",
            "op_pearn_nl_eur", "op_tp_life_eur", "op_tp_life_ul_eur", "op_tp_nl_eur", "op_exp_ul_eur"]
    given = [k for k in keys if inp.scalar(k) is not None]
    if not given:
        return None, {"method": "missing: no op_* scalar"}
    v = {k: float(inp.scalar(k, 0.0) or 0.0) for k in keys}
    g = o["growth_threshold"]
    prem = (o["premium_factor_life"] * (v["op_earn_life_eur"] - v["op_earn_life_ul_eur"])
            + o["premium_factor_nl"] * v["op_earn_nl_eur"]
            + max(0.0, o["premium_factor_life"] * (v["op_earn_life_eur"] - g * v["op_pearn_life_eur"]
                                                    - (v["op_earn_life_ul_eur"] - g * v["op_pearn_life_ul_eur"])))
            + max(0.0, o["premium_factor_nl"] * (v["op_earn_nl_eur"] - g * v["op_pearn_nl_eur"])))
    prov = o["tp_factor_life"] * max(0.0, v["op_tp_life_eur"] - v["op_tp_life_ul_eur"]) + o["tp_factor_nl"] * max(0.0, v["op_tp_nl_eur"])
    basic = max(prem, prov)
    cap = o["bscr_cap"] * bscr
    op = min(cap, basic) + o["unit_linked_expense_factor"] * v["op_exp_ul_eur"]
    return op, {"op_premiums": prem, "op_provisions": prov, "op_basic": basic, "cap_30pct_bscr": cap,
                "binding": "cap" if cap < basic else ("premiums" if prem >= prov else "provisions"), "method": "DR Art 204"}


def lac_deferred_tax(inp, loss: float):
    given = inp.scalar("lac_dt_eur")
    if given is not None:
        return -abs(float(given)), {"method": "given by Finance (scalars.lac_dt_eur)", "value": -abs(float(given))}
    rate = inp.scalar("tax_rate")
    if rate is None:
        return None, {"method": "missing: neither lac_dt_eur nor tax_rate"}
    notional = float(rate) * max(loss, 0.0)
    cap = inp.scalar("lac_dt_cap_eur")
    if cap is None:
        return -notional, {"method": "notional tax on the shock loss, uncapped", "notional": notional}
    v = min(notional, max(float(cap), 0.0))
    return -v, {"method": "notional tax on the shock loss, capped", "notional": notional, "cap": float(cap),
                "binding": "cap" if float(cap) < notional else "notional"}


def own_funds(inp, p, scr: float):
    o = p["own_funds"]
    tiers = {k: inp.scalar(f"of_{k}_eur") for k in ("tier1_unrestricted", "tier1_restricted", "tier2", "tier3")}
    reported = inp.scalar("of_eligible_scr_eur")
    if all(v is None for v in tiers.values()):
        if reported is None:
            return None, {"method": "missing: no own-funds scalar"}
        return float(reported), {"method": "as reported by Finance (of_eligible_scr_eur)", "reported": float(reported)}
    t = {k: float(v or 0.0) for k, v in tiers.items()}
    t1 = t["tier1_unrestricted"] + t["tier1_restricted"]
    t2e = min(t["tier2"], o["tier2_plus_tier3_max_share_of_scr"] * scr)
    t3e = min(t["tier3"], o["tier3_max_share_of_scr"] * scr, max(0.0, o["tier2_plus_tier3_max_share_of_scr"] * scr - t2e))
    of = t1 + t2e + t3e
    return of, {"method": "tiers with the DR Art 82 limits", "tier1": t1, "tier2_eligible": t2e, "tier3_eligible": t3e,
                "tier1_share_of_scr": t1 / scr if scr else None, "reported": reported}


def result_checks(inp, p, res: Result, mk, df, uw, missing) -> list[dict]:
    out = []
    rv = p["review"]
    out.append(check("warn", "R01_params_verified", bool(rv.get("verified_by")),
                     f"parameter set {p['id']} verified by {rv.get('verified_by')} on {rv.get('verified_on')}" if rv.get("verified_by")
                     else f"parameter set {p['id']} not yet verified by a second person against the official text"))
    ok = P.applies_to(p, inp.as_at)
    out.append(check("fail", "R02_params_period", ok,
                     f"{p['id']} applies to as-at {inp.as_at}" if ok else f"{p['id']} does not apply to as-at {inp.as_at} ({p['applies_to_as_at']})"))
    probs = P.check_all(p)
    out.append(check("fail", "R03_correlation_matrices", not probs, "every correlation matrix symmetric, unit diagonal, PSD" if not probs else "; ".join(probs)))
    out.append(check("warn", "R04_submodules_with_input", not missing,
                     "every sub-module in scope has input" if not missing else
                     "no input, counted as 0: " + ", ".join(missing) + " (add rows with 0 and a source to state a true zero)",
                     missing=missing))
    over = [n["node"] for n in res.nodes for v in ("gross", "net")
            if n[f"undiversified_{v}"] is not None and n[v] is not None and n[v] > n[f"undiversified_{v}"] + 1e-6]
    out.append(check("warn", "R05_diversification", not over, "no aggregate above the sum of its parts" if not over else "above their parts: " + ", ".join(sorted(set(over)))))
    if mk:
        ap = mk["sub"]["interest"]["approximated"]
        out.append(check("warn", "R06_interest_revaluation", not ap,
                         "every bond revalued from cash flows priced to its market value" if not ap else
                         f"{len(ap)} bonds approximated or not revalued: " + ", ".join(f"{a['item']} ({a['method']})" for a in ap[:10]),
                         assets=ap))
        nd = mk["sub"]["spread"]["no_duration"]
        out.append(check("warn", "R07_spread_duration", not nd, "every bond has a duration" if not nd else
                         f"{len(nd)} bonds without duration or cash flows (maturity used, or the floor): " + ", ".join(map(str, nd[:10]))))
        bel = inp.scalar("check_bel_gross_eur")
        det = mk["sub"]["interest"]["detail"]
        if bel is not None and len(det) and "bel_gross" in det and det["bel_gross"].notna().any():
            pvg = float(det["bel_gross"].fillna(0).sum())
            ok = abs(pvg - bel) <= 0.01 * abs(bel)
            out.append(check("warn", "R08_bel_from_cashflows", ok,
                             f"discounted gross cash flows {pvg:,.0f} vs BEL control {bel:,.0f} ({(pvg / bel - 1) if bel else 0:+.2%})"))
    fl = set()
    for v in uw:
        if uw[v]["nl"]:
            fl.update(f"{s} {v}" for s in uw[v]["nl"]["sub"]["prem_res"]["floored"])
        if uw[v]["health"]:
            fl.update(f"{s} {v}" for s in uw[v]["health"]["sub"]["nslt"]["sub"]["prem_res"]["floored"])
    fl = sorted(fl)
    out.append(check("warn", "R09_negative_volumes", not fl, "no negative volume measure" if not fl else "negative volumes set to 0: " + ", ".join(fl)))
    if df and df["sub"]["type2"].get("negative"):
        out.append(check("warn", "R10_negative_receivables", False, f"{df['sub']['type2']['negative']} receivables with a negative amount reduce type 2"))
    s = res.node("scr")["net"]
    parts = sum(res.node(c)["net"] for c in ("bscr", "op", "lac_tp", "lac_dt", "add_on"))
    out.append(check("fail", "R11_scr_identity", abs(s - parts) < 0.005, f"SCR {s:,.2f} = BSCR + Op + LAC TP + LAC DT + add-on {parts:,.2f}"))
    of = res.facts.get("own_funds", {})
    if of.get("reported") is not None and of.get("method", "").startswith("tiers"):
        ok = abs(of["reported"] - res.node("own_funds")["net"]) < 1.0
        out.append(check("warn", "R12_own_funds_reported", ok, f"eligible own funds computed {res.node('own_funds')['net']:,.2f} vs reported {of['reported']:,.2f}"))
    if of.get("tier1_share_of_scr") is not None:
        ok = of["tier1_share_of_scr"] >= p["own_funds"]["tier1_min_share_of_scr"]
        out.append(check("warn", "R13_tier1_share", ok, f"tier 1 is {of['tier1_share_of_scr']:.0%} of the SCR (minimum 50%)"))
    if df:
        d1 = df["sub"]["type1"]["detail"]
        given = d1[d1["rm_source"] == "input"] if len(d1) else d1
        if len(given):
            g, ours = float(given["rm"].sum()), float(res.node("memo.uw")["gross"] - res.node("memo.uw")["net"])
            ok = abs(g - ours) <= max(1.0, 1e-3 * abs(ours))
            out.append(check("warn", "R14_rm_given_vs_computed", ok,
                             f"risk-mitigating effect given per counterparty {g:,.2f} vs underwriting modules gross minus net {ours:,.2f}"
                             + ("" if ok else f" ({g - ours:+,.2f}): type 1 uses the given figures"), given=g, computed=ours))
    geo = []
    for v in uw:
        prs = []
        if uw[v]["nl"]:
            prs.append(uw[v]["nl"]["sub"]["prem_res"])
        if uw[v]["health"]:
            prs.append(uw[v]["health"]["sub"]["nslt"]["sub"]["prem_res"])
        for pr in prs:
            d = pr["detail"]
            for _, r in d.iterrows() if len(d) else []:
                if r["geo_div"] > 1 + 1e-12:
                    geo.append(f"{r['segment']} {v}: DIV {r['geo_div']:.4f} > 1 (negative regional volumes)")
                if r.get("regions_differ"):
                    geo.append(f"{r['segment']} {v}: regions do not add up to the segment ({r['regions_differ']})")
    out.append(check("warn", "R15_geo_diversification", not geo, "every DIV within (0, 1], regions add up to their segments" if not geo else "; ".join(geo), issues=geo))
    return out
