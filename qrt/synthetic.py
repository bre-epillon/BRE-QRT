"""A made-up reporting period with the shape of a non-life reinsurer's (heavy retro, USD liabilities, EUR
reporting): for tests and the demo. Every figure here is invented."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from .engine.curves import Curve, pv
from .engine.market import project_bond

AS_AT = date(2026, 12, 31)


def curve_rates(ccy: str) -> list[float]:
    m = np.arange(1, 151)
    base = {"EUR": (0.021, 0.009, 9.0), "USD": (0.037, 0.006, 7.0), "GBP": (0.036, 0.007, 8.0)}[ccy]
    return list(np.round(base[0] + base[1] * (1 - np.exp(-m / base[2])), 6))


def tables() -> tuple[dict, dict[str, pd.DataFrame]]:
    meta = {"period": "2026Q4", "as_at": AS_AT.isoformat(), "entity": "Demo Re SA (synthetic)", "reporting_currency": "EUR",
            "rfr_basis": "no_va", "params": "sf_2015_35",
            "modules": {"mkt": True, "def": True, "life": True, "health": True, "nl": True},
            "prepared_by": "qrt demo", "prepared_on": AS_AT.isoformat(), "notes": "made-up figures"}
    rfr = pd.DataFrame([{"currency": c, "maturity": m, "rate": r, "source": "synthetic curve"}
                        for c in ("EUR", "USD", "GBP") for m, r in zip(range(1, 151), curve_rates(c))])
    curves = {c: Curve(g["maturity"], g["rate"]) for c, g in rfr.groupby("currency")}

    bonds = [  # id, issuer, group, class, ccy, nominal, coupon, maturity, rating, eea, z
        ("DE0001", "Germany", "Germany", "gov_bond", "EUR", 10_000_000, 0.025, "2030-02-15", "AAA", True, 0.000),
        ("BE0002", "Belgium", "Belgium", "gov_bond", "EUR", 6_000_000, 0.030, "2033-06-22", "AA", True, 0.004),
        ("SK0003", "Slovakia", "Slovakia", "gov_bond", "EUR", 4_000_000, 0.0375, "2035-02-23", "A+", True, 0.007),
        ("US0004", "United States", "United States", "gov_bond", "USD", 8_000_000, 0.0425, "2029-11-15", "AA+", False, 0.000),
        ("XS0005", "Alphabet Inc", "Alphabet", "corp_bond", "USD", 3_000_000, 0.037, "2028-11-15", "AA+", False, 0.004),
        ("XS0006", "MetLife Global Funding I", "MetLife", "corp_bond", "EUR", 2_000_000, 0.035, "2029-09-30", "AA-", False, 0.006),
        ("XS0007", "Vodafone Group", "Vodafone", "corp_bond", "EUR", 1_500_000, 0.020, "2030-08-25", "BBB", False, 0.012),
        ("XS0008", "Netflix Inc", "Netflix", "corp_bond", "EUR", 1_500_000, 0.03625, "2031-06-15", "A", False, 0.009),
        ("XS0009", "Temasek Financial", "Temasek", "corp_bond", "EUR", 2_000_000, 0.030, "2032-03-07", "Aaa", False, 0.003),
    ]
    rows, cfs = [], []
    for aid, iss, grp, cls, ccy, nom, cpn, mat, rat, eea, z in bonds:
        r = {"asset_id": aid, "name": f"{iss} {cpn:.3%} {mat[:4]}", "isin": aid + "XX", "issuer": iss, "issuer_group": grp,
             "asset_class": cls, "currency": ccy, "nominal_eur": nom, "coupon_rate": cpn, "coupon_frequency": 1,
             "maturity_date": mat, "rating": rat, "eea_government": eea if cls == "gov_bond" else None,
             "domestic_currency": True if cls == "gov_bond" else None, "source": "synthetic investment list"}
        t, cf = project_bond({**r, "maturity_date": pd.Timestamp(mat)}, AS_AT)
        r["market_value_eur"] = round(pv(t, cf, curves[ccy].rate(t), z), 2)
        rows.append(r)
    rows += [
        {"asset_id": "LN0010", "name": "Unrated private loan", "issuer": "Private Co", "asset_class": "loan", "currency": "EUR",
         "market_value_eur": 500_000.0, "modified_duration": 3.2, "source": "synthetic investment list"},
        {"asset_id": "EQ0011", "name": "Global equity fund (look-through: type 2)", "issuer": "Fund X", "issuer_group": "Fund X",
         "asset_class": "equity_type2", "currency": "EUR", "market_value_eur": 1_200_000.0, "source": "synthetic investment list"},
        {"asset_id": "EQ0012", "name": "Listed EEA equities", "issuer": "Basket", "issuer_group": "Basket",
         "asset_class": "equity_type1", "currency": "EUR", "market_value_eur": 800_000.0, "source": "synthetic investment list"},
        {"asset_id": "MM0013", "name": "Money market fund", "issuer": "MMF Y", "issuer_group": "MMF Y", "rating": "AAA",
         "asset_class": "cash_equivalent", "currency": "EUR", "market_value_eur": 2_000_000.0, "source": "synthetic investment list"},
        {"asset_id": "CASH-EFG", "name": "Cash at EFG", "issuer": "EFG Bank", "asset_class": "cash_at_bank", "currency": "EUR",
         "market_value_eur": 6_000_000.0, "rating": "A", "source": "synthetic bank positions"},
        {"asset_id": "CASH-BIL", "name": "Cash at BIL (USD)", "issuer": "BIL", "asset_class": "cash_at_bank", "currency": "USD",
         "market_value_eur": 4_000_000.0, "rating": "A", "source": "synthetic bank positions"},
    ]
    assets = pd.DataFrame(rows)

    t = np.arange(0.5, 10.5, 1.0)
    pattern = np.exp(-t / 2.2)
    pattern /= pattern.sum()
    lc = []
    for ccy, gross, ret in (("USD", 190_000_000, 0.90), ("EUR", 40_000_000, 0.85)):
        for ti, w in zip(t, pattern):
            lc.append({"currency": ccy, "t_years": ti, "lob": "all", "bel_gross_eur": round(gross * w, 2),
                       "recoverables_eur": round(gross * w * ret, 2), "source": "synthetic TP tool"})
    liab = pd.DataFrame(lc)

    usd_assets = float(assets.loc[assets["currency"] == "USD", "market_value_eur"].sum())
    ccyx = pd.DataFrame([
        {"currency": "EUR", "assets_eur": float(assets.loc[assets["currency"] == "EUR", "market_value_eur"].sum()) + 160_000_000,
         "liabilities_eur": 150_000_000, "source": "synthetic FRBS"},
        {"currency": "USD", "assets_eur": usd_assets + 170_000_000, "liabilities_eur": 205_000_000, "source": "synthetic FRBS"},
        {"currency": "GBP", "assets_eur": 3_000_000, "liabilities_eur": 1_200_000, "source": "synthetic FRBS"},
    ])

    cp = pd.DataFrame([
        {"counterparty_id": "LEI-LLOYDS", "name": "Lloyd's syndicates", "group": "Lloyd's", "kind": "reinsurer", "rating": "A+",
         "recoverables_eur": 45_000_000, "source": "synthetic OS retro recoveries"},
        {"counterparty_id": "LEI-TOKIO", "name": "Tokio Marine", "group": "Tokio Marine", "kind": "reinsurer", "rating": "AA-",
         "recoverables_eur": 18_000_000, "source": "synthetic OS retro recoveries"},
        {"counterparty_id": "LEI-ALKOOT", "name": "Al Koot", "group": "Al Koot", "kind": "reinsurer", "rating": "BBB+",
         "recoverables_eur": 2_500_000, "collateral_eur": 1_000_000, "source": "synthetic OS retro recoveries"},
        {"counterparty_id": "LEI-GROUPQS", "name": "Group internal quota share", "group": "Group", "kind": "reinsurer",
         "solvency_ratio": 1.80, "recoverables_eur": 120_000_000, "source": "synthetic netting tool"},
        {"counterparty_id": "LEI-EFG", "name": "EFG Bank", "group": "EFG", "kind": "bank", "rating": "A", "exposure_eur": 6_000_000,
         "source": "synthetic bank positions"},
        {"counterparty_id": "LEI-BIL", "name": "BIL", "group": "BIL", "kind": "bank", "rating": "A", "exposure_eur": 4_000_000,
         "source": "synthetic bank positions"},
    ])

    rng = np.random.default_rng(7)
    rec = pd.DataFrame([{"receivable_id": f"R{i:03d}", "debtor": f"Broker {i % 7}", "kind": "intermediary",
                         "amount_eur": round(float(rng.uniform(0.2, 4.0)) * 1e6, 2), "overdue_3m": bool(i % 4 == 0),
                         "source": "synthetic aging report"} for i in range(1, 21)])

    vols = []
    for seg, P, Pl, res, ret in (("nl03", 60e6, 55e6, 70e6, 0.88), ("nl04", 45e6, 40e6, 35e6, 0.90),
                                 ("nl05", 12e6, 10e6, 20e6, 0.85), ("nl06", 15e6, 14e6, 18e6, 0.90),
                                 ("nl09", 10e6, 9e6, 12e6, 0.90), ("nl12", 20e6, 18e6, 15e6, 0.92), ("h02", 8e6, 7e6, 6e6, 0.88)):
        for view, k in (("gross", 1.0), ("net", 1 - ret)):
            vols.append({"segment": seg, "view": view, "premium_next12_eur": P * k, "premium_last12_eur": Pl * k,
                         "fp_existing_eur": 0.1 * P * k, "fp_future_eur": 0.05 * P * k, "reserves_eur": res * k,
                         "source": "synthetic TP tool"})
    vols = pd.DataFrame(vols)

    sc = []
    for mod, sub, g, n in (("nl", "lapse", 12e6, 0.6e6),
                           ("life", "mortality", 4.5e6, 0.45e6), ("life", "longevity", 0, 0), ("life", "disability", 1.0e6, 0.1e6),
                           ("life", "lapse_up", 2e6, 0.2e6), ("life", "lapse_down", 0.5e6, 0.05e6), ("life", "lapse_mass", 13e6, 1.1e6),
                           ("life", "expense", 50e3, 5e3), ("life", "revision", 0, 0), ("life", "cat", 33e6, 3.3e6),
                           ("health_slt", "mortality", 0, 0), ("health_nslt", "lapse", 5.5e6, 0.45e6),
                           ("health_cat", "mass_accident", 5e6, 0.5e6), ("health_cat", "accident_concentration", 4e6, 0.4e6),
                           ("health_cat", "pandemic", 2e6, 0.2e6)):
        for view, v in (("gross", g), ("net", n)):
            sc.append({"module": mod, "submodule": sub, "view": view, "loss_eur": v,
                       "source": "synthetic TP tool" if mod != "health_slt" else "no SLT health business"})
    sc = pd.DataFrame(sc)

    cat = []
    for grp, peril, g, n in (("natcat", "windstorm", 90e6, 1.5e6), ("natcat", "earthquake", 110e6, 1.8e6), ("natcat", "flood", 30e6, 0.5e6),
                             ("natcat", "hail", 8e6, 0.1e6), ("np_property", "np_property", 25e6, 0.6e6),
                             ("manmade", "marine", 40e6, 0.8e6), ("manmade", "fire", 35e6, 0.7e6), ("manmade", "liability", 15e6, 0.4e6),
                             ("manmade", "credit_suretyship", 12e6, 0.3e6), ("other", "group1", 6e6, 0.15e6), ("other", "group5", 3e6, 0.1e6)):
        for view, v in (("gross", g), ("net", n)):
            cat.append({"group": grp, "peril": peril, "view": view, "loss_eur": v, "source": "synthetic cat model"})
    cat = pd.DataFrame(cat)

    sc_rows = {
        "equity_symmetric_adjustment": (0.0123, "synthetic EIOPA SA"),
        "intangible_assets_eur": (0.0, "synthetic S.02 R0030"),
        "tax_rate": (0.2494, "synthetic Luxembourg rate"),
        "lac_dt_cap_eur": (6_500_000, "synthetic DTL + recoverable DTA"),
        "op_earn_life_eur": (9e6, "synthetic P&L"), "op_pearn_life_eur": (8.5e6, "synthetic P&L"),
        "op_earn_nl_eur": (165e6, "synthetic P&L"), "op_pearn_nl_eur": (150e6, "synthetic P&L"),
        "op_tp_life_eur": (12e6, "synthetic BEL"), "op_tp_nl_eur": (230e6, "synthetic BEL"),
        "of_tier1_unrestricted_eur": (52_000_000, "synthetic S.23"), "of_tier2_eur": (0.0, "synthetic S.23"),
        "check_bel_gross_eur": (float(sum(pv(liab.loc[liab.currency == c, "t_years"], liab.loc[liab.currency == c, "bel_gross_eur"],
                                             curves[c].rate(liab.loc[liab.currency == c, "t_years"])) for c in ("USD", "EUR"))), "synthetic S.02"),
        "check_total_investments_eur": (float(assets["market_value_eur"].sum()), "synthetic S.02"),
    }
    scal = pd.DataFrame([{"key": k, "value": v, "source": s} for k, (v, s) in sc_rows.items()])
    return meta, {"scalars": scal, "assets": assets, "rfr": rfr, "liability_cashflows": liab, "currency_exposure": ccyx,
                  "counterparties": cp, "receivables": rec, "prem_res_volumes": vols, "uw_scenarios": sc, "nl_cat": cat}


def write_period(folder: Path, with_second_floor: bool = True) -> Path:
    """Write the made-up inputs (and a second-floor file close to them) to folder/inputs."""
    from . import inputs as I
    from .engine import compute

    meta, tabs = tables()
    inp_dir = Path(folder) / "inputs"
    inp_dir.mkdir(parents=True, exist_ok=True)
    (inp_dir / "period.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    for name, df in tabs.items():
        df.to_csv(inp_dir / f"{name}.csv", index=False)
    if with_second_floor:
        res = compute(I.from_tables(meta, tabs))
        sf = []
        for n in res.nodes:
            for view in ("gross", "net"):
                v = n[view]
                if v is None or n["node"].startswith("memo") or n["node"].count(".") > 1:
                    continue
                if n["node"] == "mkt.currency":
                    v = v * 1.002        # a small difference, to show what a mismatch looks like
                if n["node"] == "def.type1" and view == "net":
                    v = v + 25_000.0
                sf.append({"node": n["node"], "view": view, "value_eur": v if n["node"] == "ratio" else round(v, 2),
                           "source": "synthetic second floor"})
        pd.DataFrame(sf).to_csv(inp_dir / "second_floor.csv", index=False)
    return inp_dir
