"""Standard-formula building blocks against figures worked out by hand (made-up inputs)."""

import math
import unittest
from datetime import date

import numpy as np
import pandas as pd

from qrt import inputs as I
from qrt import params as P
from qrt.engine.agg import aggregate
from qrt.engine.compute import compute, operational, own_funds
from qrt.engine.curves import Curve, pv, round_half_up, z_spread
from qrt.engine.default import type1, type2
from qrt.engine.market import _bands, concentration, currency, equity, interest, spread, spread_class
from qrt.engine.underwriting import cat, lapse_of, prem_res
from qrt.ratings import cqs_from_ratings, cqs_of

PRM = P.load()
META = {"period": "2026Q4", "as_at": "2026-12-31", "reporting_currency": "EUR", "rfr_basis": "no_va",
        "modules": {"mkt": True, "def": True, "life": False, "health": False, "nl": True}}


def inp_of(**tables):
    t = {k: pd.DataFrame(v) for k, v in tables.items()}
    return I.from_tables(META, t)


class TestParams(unittest.TestCase):
    def test_matrices_valid(self):
        self.assertEqual(P.check_all(PRM), [])

    def test_bscr_default_nonlife_is_half(self):
        m = P.matrix(PRM["bscr"]["corr"])
        o = PRM["bscr"]["modules"]
        self.assertEqual(m[o.index("def"), o.index("nl")], 0.5)
        self.assertEqual(m[o.index("life"), o.index("nl")], 0.0)

    def test_market_A(self):
        m = P.matrix(PRM["market"]["corr"], 0.5)
        self.assertEqual(m[0, 1], 0.5)
        self.assertEqual(m[0, 4], 0.25)

    def test_applies_to(self):
        self.assertTrue(P.applies_to(PRM, date(2026, 12, 31)))
        self.assertFalse(P.applies_to(PRM, date(2027, 3, 31)))


class TestAggregation(unittest.TestCase):
    def test_independent(self):
        self.assertAlmostEqual(aggregate([3, 4], np.eye(2)), 5.0)

    def test_full_correlation(self):
        self.assertAlmostEqual(aggregate([3, 4], np.ones((2, 2))), 7.0)


class TestRatings(unittest.TestCase):
    def test_scales(self):
        self.assertEqual(cqs_of("AAA"), 0)
        self.assertEqual(cqs_of("Aaa"), 0)
        self.assertEqual(cqs_of("AA-"), 1)
        self.assertEqual(cqs_of("A+"), 2)
        self.assertEqual(cqs_of("Baa2"), 3)
        self.assertEqual(cqs_of("BB+"), 4)
        self.assertEqual(cqs_of("Caa1"), 6)
        self.assertIsNone(cqs_of("NR"))
        self.assertIsNone(cqs_of(None))

    def test_second_best(self):
        self.assertEqual(cqs_from_ratings("AA", "A", "BBB"), 2)
        self.assertEqual(cqs_from_ratings("AA", "BBB"), 3)


class TestInterestShocks(unittest.TestCase):
    def test_up_minimum_one_point(self):
        c = Curve([10], [0.005]).shocked(PRM["interest"], "up")
        self.assertAlmostEqual(float(c.r[0]), 0.015)

    def test_up_relative(self):
        c = Curve([10], [0.04]).shocked(PRM["interest"], "up")
        self.assertAlmostEqual(float(c.r[0]), 0.04 * 1.42)

    def test_down_relative_and_negative(self):
        c = Curve([10, 2], [0.03, -0.002]).shocked(PRM["interest"], "down")
        self.assertAlmostEqual(float(c.r[1]), 0.03 * (1 - 0.31))
        self.assertAlmostEqual(float(c.r[0]), -0.002)

    def test_interpolated_shock(self):
        c = Curve([50], [0.08]).shocked(PRM["interest"], "up")
        s = 0.26 + (0.20 - 0.26) * 30 / 70
        self.assertAlmostEqual(float(c.r[0]), round(0.08 * (1 + s), 5))  # rounded to 5 decimals like EIOPA's curves

    def test_rounding_as_excel(self):
        # 0.04545 * 1.7 = 0.077265 is stored just below the half: Excel / the second floor give 0.07727
        self.assertEqual(float(round_half_up(0.04545 * 1.7, 5)), 0.07727)
        self.assertEqual(float(round_half_up(-0.0000250, 5)), -0.00003)
        c = Curve([1], [0.04545]).shocked(PRM["interest"], "up")
        self.assertEqual(float(c.r[0]), 0.07727)

    def test_rfr_asset_valuation_and_net_liability_flows(self):
        rfr = [{"currency": "EUR", "maturity": m, "rate": 0.03} for m in range(1, 11)]
        assets = [{"asset_id": "B", "asset_class": "gov_bond", "currency": "EUR", "market_value_eur": 95.0, "cqs": 0}]
        flows = [{"asset_id": "B", "t_years": 2.0, "amount_eur": 100.0}]
        liab = [{"currency": "EUR", "t_years": 1.0, "bel_net_eur": 50.0}]
        inp = I.from_tables(META | {"ir_asset_valuation": "rfr"}, {k: pd.DataFrame(v) for k, v in
                            {"rfr": rfr, "assets": assets, "asset_cashflows": flows, "liability_cashflows": liab}.items()})
        r = interest(inp, PRM)
        d = r["detail"].set_index("item")
        self.assertAlmostEqual(d.loc["B", "base"], 100 / 1.03 ** 2)
        self.assertAlmostEqual(d.loc["B", "up"], 100 / 1.051 ** 2)       # 3% + 70% (2y)
        self.assertAlmostEqual(d.loc["B", "down"], 100 / 1.0105 ** 2)    # 3% - 65%
        self.assertAlmostEqual(d.loc["BEL net EUR", "base"], 50 / 1.03)
        self.assertAlmostEqual(d.loc["BEL net EUR", "down"], 50 / 1.0075)
        up = (100 / 1.03 ** 2 - 100 / 1.051 ** 2) - (50 / 1.03 - 50 / 1.051)
        down = (50 / 1.0075 - 50 / 1.03) - (100 / 1.0105 ** 2 - 100 / 1.03 ** 2)
        self.assertAlmostEqual(r["scr"], max(up, down, 0.0))

    def test_z_spread_prices_back(self):
        t, cf, r = np.array([1.0, 2.0, 3.0]), np.array([3.0, 3.0, 103.0]), np.array([0.02, 0.025, 0.03])
        target = 98.0
        z = z_spread(t, cf, r, target)
        self.assertAlmostEqual(pv(t, cf, r, z), target, places=6)


class TestSpread(unittest.TestCase):
    def test_bands(self):
        sp = PRM["spread"]
        self.assertAlmostEqual(_bands(sp["corporate"]["3"], 7), 0.125 + 0.015 * 2)
        self.assertAlmostEqual(_bands(sp["corporate"]["0"], 4), 0.036)
        self.assertAlmostEqual(_bands(sp["corporate"]["unrated"], 25), 0.355 + 0.005 * 5)
        self.assertAlmostEqual(_bands(sp["corporate"]["5"], 200), 1.0)
        self.assertEqual(_bands(sp["government"]["1"], 12), 0.0)

    def test_classes(self):
        gov = {"asset_class": "gov_bond", "eea_government": True}
        self.assertEqual(spread_class(gov, 0), "exempt")
        self.assertEqual(spread_class({**gov, "domestic_currency": False}, 0), "corporate")
        self.assertEqual(spread_class({"asset_class": "gov_bond", "eea_government": False}, 1), "government")
        self.assertEqual(spread_class({"asset_class": "covered_bond"}, 1), "covered")
        self.assertEqual(spread_class({"asset_class": "covered_bond"}, 2), "corporate")

    def test_duration_floor_and_scr(self):
        inp = inp_of(assets=[
            {"asset_id": "A", "asset_class": "corp_bond", "currency": "EUR", "market_value_eur": 1000.0, "modified_duration": 0.4, "rating": "A"},
            {"asset_id": "B", "asset_class": "corp_bond", "currency": "EUR", "market_value_eur": 1000.0, "modified_duration": 7, "cqs": 3},
        ])
        r = spread(inp, PRM, {})
        self.assertAlmostEqual(r["scr"], 1000 * 0.014 * 1 + 1000 * (0.125 + 0.015 * 2))


class TestEquityCurrencyConcentration(unittest.TestCase):
    def test_equity(self):
        inp = inp_of(assets=[
            {"asset_id": "E1", "asset_class": "equity_type1", "currency": "EUR", "market_value_eur": 1000.0},
            {"asset_id": "E2", "asset_class": "equity_type2", "currency": "EUR", "market_value_eur": 1000.0}],
            scalars=[{"key": "equity_symmetric_adjustment", "value": 0.02, "source": "t"}])
        r = equity(inp, PRM)
        a, b = 410.0, 510.0
        self.assertAlmostEqual(r["scr"], math.sqrt(a * a + b * b + 1.5 * a * b))

    def test_currency(self):
        inp = inp_of(currency_exposure=[
            {"currency": "EUR", "assets_eur": 100.0, "liabilities_eur": 50.0},
            {"currency": "USD", "assets_eur": 40.0, "liabilities_eur": 50.0},
            {"currency": "GBP", "assets_eur": 8.0, "liabilities_eur": 4.0},
            {"currency": "DKK", "assets_eur": 100.0, "liabilities_eur": 0.0}])
        r = currency(inp, PRM)
        self.assertAlmostEqual(r["scr"], 0.25 * 10 + 0.25 * 4 + 0.0039 * 100)
        d = r["detail"].set_index("currency")
        self.assertEqual(d.loc["USD", "binding"], "up")
        self.assertEqual(d.loc["GBP", "binding"], "down")

    def test_concentration(self):
        inp = inp_of(assets=[
            {"asset_id": "G", "asset_class": "gov_bond", "currency": "EUR", "market_value_eur": 800.0, "eea_government": True, "issuer": "Gov"},
            {"asset_id": "X1", "asset_class": "corp_bond", "currency": "EUR", "market_value_eur": 60.0, "issuer": "X", "cqs": 2},
            {"asset_id": "X2", "asset_class": "corp_bond", "currency": "EUR", "market_value_eur": 40.0, "issuer": "X", "cqs": 3},
            {"asset_id": "Y", "asset_class": "corp_bond", "currency": "EUR", "market_value_eur": 100.0, "issuer": "Y"},
            {"asset_id": "C", "asset_class": "cash_at_bank", "currency": "EUR", "market_value_eur": 500.0, "issuer": "Bank"}])
        r = concentration(inp, PRM)
        self.assertAlmostEqual(r["assets_xl"], 1000.0)           # cash at bank is out of Assets_xl
        d = r["detail"].set_index("name")
        self.assertEqual(d.loc["X", "cqs"], "3")                 # ceil(0.6*2 + 0.4*3) = 3
        self.assertAlmostEqual(d.loc["X", "scr"], (100 - 15) * 0.27)
        self.assertAlmostEqual(d.loc["Y", "scr"], (100 - 15) * 0.73)
        self.assertNotIn("Gov", d.index)
        self.assertAlmostEqual(r["scr"], math.hypot(85 * 0.27, 85 * 0.73))


class TestDefault(unittest.TestCase):
    def test_type1_single_reinsurer(self):
        inp = inp_of(counterparties=[{"counterparty_id": "R", "kind": "reinsurer", "cqs": 2, "recoverables_eur": 100.0}])
        r = type1(inp, PRM, rm_total=40.0)
        lgd = 0.5 * (100 + 0.5 * 40)
        p = 0.0005
        v = (p * (1 - p)) ** 2 / (2.5 * p - p * p) * lgd ** 2 + 1.5 * p * (1 - p) / (2.5 - p) * lgd ** 2
        self.assertAlmostEqual(r["sum_lgd"], lgd)
        self.assertAlmostEqual(r["sigma"], math.sqrt(v))
        self.assertAlmostEqual(r["scr"], 5 * math.sqrt(v) if math.sqrt(v) > 0.07 * lgd else 3 * math.sqrt(v))

    def test_type1_band_all_lgd(self):
        inp = inp_of(counterparties=[{"counterparty_id": "R", "kind": "other", "cqs": 6, "exposure_eur": 100.0}])
        r = type1(inp, PRM, 0.0)
        self.assertGreater(r["sigma"], 0.20 * 100)
        self.assertAlmostEqual(r["scr"], 100.0)

    def test_collateral_and_group(self):
        inp = inp_of(counterparties=[
            {"counterparty_id": "A", "group": "G", "kind": "reinsurer", "cqs": 1, "recoverables_eur": 100.0, "collateral_eur": 30.0},
            {"counterparty_id": "B", "group": "G", "kind": "bank", "cqs": 3, "exposure_eur": 50.0}])
        r = type1(inp, PRM, 0.0)
        names = r["names"].set_index("group")
        # DR Art 192(2): the collateral comes off after the 50% loss rate: 0.5 * 100 - 30 = 20
        self.assertAlmostEqual(names.loc["G", "lgd"], 20 + 50)
        self.assertAlmostEqual(names.loc["G", "pd"], (0.0001 * 20 + 0.0024 * 50) / 70)

    def test_collateralised_reinsurer_collateral_inside_rate(self):
        inp = inp_of(counterparties=[{"counterparty_id": "A", "kind": "reinsurer_collateralised", "cqs": 1,
                                      "recoverables_eur": 100.0, "rm_eur": 10.0, "collateral_eur": 30.0}])
        r = type1(inp, PRM, 0.0)
        self.assertAlmostEqual(float(r["detail"]["lgd"].iloc[0]), 0.9 * (100 + 0.5 * 10 - 30))

    def test_type2(self):
        inp = inp_of(receivables=[
            {"receivable_id": "1", "kind": "intermediary", "amount_eur": 100.0, "overdue_3m": True},
            {"receivable_id": "2", "kind": "intermediary", "amount_eur": 100.0, "overdue_3m": False},
            {"receivable_id": "3", "kind": "cedant", "amount_eur": 100.0, "overdue_3m": True}])
        self.assertAlmostEqual(type2(inp, PRM)["scr"], 90 + 15 + 15)


class TestUnderwriting(unittest.TestCase):
    def test_prem_res_one_segment(self):
        inp = inp_of(prem_res_volumes=[{"segment": "nl04", "view": "net", "premium_next12_eur": 100.0, "premium_last12_eur": 80.0,
                                        "fp_existing_eur": 0.0, "fp_future_eur": 0.0, "reserves_eur": 0.0}])
        nl = PRM["nonlife"]
        r = prem_res(inp, "net", nl["segments"], nl["segment_corr"], 3.0, nl["geo_div_weights"])
        self.assertAlmostEqual(r["scr"], 3 * 0.08 * 100)

    def test_prem_res_premium_and_reserves(self):
        inp = inp_of(prem_res_volumes=[{"segment": "nl12", "view": "net", "premium_next12_eur": 50.0, "premium_last12_eur": 60.0,
                                        "fp_existing_eur": 10.0, "fp_future_eur": 5.0, "reserves_eur": 100.0}])
        nl = PRM["nonlife"]
        r = prem_res(inp, "net", nl["segments"], nl["segment_corr"], 3.0, nl["geo_div_weights"])
        vp, vr, sp, sr = 75.0, 100.0, 0.17, 0.20
        sigma = math.sqrt(sp * sp * vp * vp + sp * sr * vp * vr + sr * sr * vr * vr) / (vp + vr)
        self.assertAlmostEqual(r["scr"], 3 * sigma * (vp + vr))

    def test_geo_div_from_regions(self):
        vol = [{"segment": s, "view": "net", "premium_next12_eur": 100.0, "premium_last12_eur": 0.0, "fp_existing_eur": 0.0,
                "fp_future_eur": 0.0, "reserves_eur": 0.0} for s in ("nl04", "nl12")]
        reg = [{"segment": s, "view": "net", "region": g, "premium_next12_eur": 50.0, "premium_last12_eur": 0.0,
                "fp_existing_eur": 0.0, "fp_future_eur": 0.0, "reserves_eur": 0.0} for s in ("nl04", "nl12") for g in ("A", "B")]
        nl = PRM["nonlife"]
        r = prem_res(inp_of(prem_res_volumes=vol, prem_res_regions=reg), "net", nl["segments"], nl["segment_corr"], 3.0,
                     nl["geo_div_weights"], nl["geo_div_one"])
        d = r["detail"].set_index("segment")
        self.assertAlmostEqual(d.loc["nl04", "geo_div"], 0.5)        # (50^2 + 50^2) / 100^2
        self.assertAlmostEqual(d.loc["nl04", "volume"], 100 * (0.75 + 0.25 * 0.5))
        self.assertEqual(d.loc["nl12", "geo_div"], 1.0)              # DR Annex III(5)
        self.assertEqual(d.loc["nl04", "regions_differ"], "")

    def test_geo_div_given_wins(self):
        vol = [{"segment": "nl04", "view": "net", "premium_next12_eur": 100.0, "premium_last12_eur": 0.0, "fp_existing_eur": 0.0,
                "fp_future_eur": 0.0, "reserves_eur": 0.0, "geo_div": 0.8}]
        nl = PRM["nonlife"]
        r = prem_res(inp_of(prem_res_volumes=vol), "net", nl["segments"], nl["segment_corr"], 3.0, nl["geo_div_weights"])
        self.assertAlmostEqual(r["scr"], 3 * 0.08 * 100 * (0.75 + 0.25 * 0.8))

    def test_prem_res_two_segments(self):
        rows = [{"segment": s, "view": "net", "premium_next12_eur": 100.0, "premium_last12_eur": 0.0, "fp_existing_eur": 0.0,
                 "fp_future_eur": 0.0, "reserves_eur": 0.0} for s in ("nl04", "nl12")]
        nl = PRM["nonlife"]
        r = prem_res(inp_of(prem_res_volumes=rows), "net", nl["segments"], nl["segment_corr"], 3.0, nl["geo_div_weights"])
        a, b = 8.0, 17.0
        self.assertAlmostEqual(r["scr"], 3 * math.sqrt(a * a + b * b + 2 * 0.5 * a * b))

    def test_cat_aggregation(self):
        inp = inp_of(nl_cat=[
            {"group": "natcat", "peril": "windstorm", "view": "net", "loss_eur": 3.0},
            {"group": "natcat", "peril": "earthquake", "view": "net", "loss_eur": 4.0},
            {"group": "np_property", "peril": "np_property", "view": "net", "loss_eur": 1.0},
            {"group": "other", "peril": "group1", "view": "net", "loss_eur": 1.0},
            {"group": "other", "peril": "group2", "view": "net", "loss_eur": 1.0}])
        r = cat(inp, "net", PRM)
        self.assertAlmostEqual(r["natcat"], 5.0)
        self.assertAlmostEqual(r["other"], 2.0)
        self.assertAlmostEqual(r["scr"], math.sqrt(36 + 4))

    def test_lapse_is_the_worst_scenario(self):
        self.assertEqual(lapse_of({"lapse_up": 2, "lapse_down": 5, "lapse_mass": 3}), (5.0, "lapse_down"))
        self.assertEqual(lapse_of({"lapse_up": -2}), (0.0, "lapse_down"))


class TestScrTail(unittest.TestCase):
    def test_operational_cap(self):
        inp = inp_of(scalars=[{"key": "op_earn_nl_eur", "value": 1000.0, "source": "t"}, {"key": "op_tp_nl_eur", "value": 2000.0, "source": "t"}])
        op, f = operational(inp, PRM, bscr=100.0)
        self.assertAlmostEqual(f["op_premiums"], 30.0 + 0.03 * 1000)   # no previous year: growth term on the full amount
        self.assertAlmostEqual(f["op_provisions"], 60.0)
        self.assertAlmostEqual(op, 30.0)                                # 30% of BSCR binds

    def test_own_funds_limits(self):
        inp = inp_of(scalars=[{"key": "of_tier1_unrestricted_eur", "value": 100.0, "source": "t"},
                              {"key": "of_tier2_eur", "value": 40.0, "source": "t"},
                              {"key": "of_tier3_eur", "value": 30.0, "source": "t"}])
        of, f = own_funds(inp, PRM, scr=100.0)
        self.assertAlmostEqual(f["tier2_eligible"], 40.0)
        self.assertAlmostEqual(f["tier3_eligible"], 10.0)               # 50% - tier 2, below the 15% limit
        self.assertAlmostEqual(of, 150.0)


class TestComputeTree(unittest.TestCase):
    def test_tree_identity_and_missing(self):
        inp = inp_of(
            assets=[{"asset_id": "E1", "asset_class": "equity_type1", "currency": "EUR", "market_value_eur": 1000.0, "source": "t"}],
            scalars=[{"key": "equity_symmetric_adjustment", "value": 0.0, "source": "t"}, {"key": "lac_dt_eur", "value": -10.0, "source": "t"}],
            receivables=[{"receivable_id": "1", "kind": "other", "amount_eur": 100.0, "overdue_3m": False, "source": "t"}],
            prem_res_volumes=[{"segment": "nl04", "view": v, "premium_next12_eur": p, "premium_last12_eur": 0.0, "fp_existing_eur": 0.0,
                               "fp_future_eur": 0.0, "reserves_eur": 0.0, "source": "t"} for v, p in (("gross", 1000.0), ("net", 100.0))])
        self.assertEqual(I.status_of(inp.checks), "ok")
        res = compute(inp, PRM)
        mk, df, nl = res.value("mkt"), res.value("def"), res.value("nl")
        m = P.matrix(PRM["bscr"]["corr"])
        bscr = aggregate([mk, df, 0, 0, nl], m)
        self.assertAlmostEqual(res.value("bscr"), bscr)
        self.assertAlmostEqual(res.value("scr"), bscr + 0 - 10.0)
        self.assertAlmostEqual(res.node("nl")["gross"], 3 * 0.08 * 1000)
        self.assertAlmostEqual(res.value("memo.rm_reinsurance"), 3 * 0.08 * 900)
        miss = next(c for c in res.checks if c["id"] == "R04_submodules_with_input")
        self.assertEqual(miss["status"], "warn")
        self.assertIn("nl.cat", miss["data"]["missing"])
        self.assertIn("op", miss["data"]["missing"])


if __name__ == "__main__":
    unittest.main()
