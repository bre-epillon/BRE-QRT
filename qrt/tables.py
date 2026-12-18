"""The input tables of the contract: names, columns, types, keys, allowed values.

This module is the single source of truth for the inputs. CONTRACT.md describes them in words,
schema/qrt_contract_v<version>.json in machine-readable form (generated from here), templates/ holds an empty
CSV per table. Amounts are in the reporting currency (EUR) at the reporting date's exchange rates.

Sign conventions: assets and exposures positive; BEL cash flows positive = paid out by us; recoverables
positive = received from retrocessionaires; a scenario loss positive = a fall in basic own funds.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Col:
    name: str
    kind: str                 # str | float | int | bool | date
    required: bool
    doc: str
    enum: tuple | None = None


@dataclass(frozen=True)
class Table:
    name: str
    key: tuple
    cols: tuple
    doc: str
    used_by: tuple            # modules that read it
    who: str                  # who provides the source

    @property
    def file(self) -> str:
        return f"{self.name}.csv"

    def col(self, name: str) -> Col:
        return next(c for c in self.cols if c.name == name)


SRC = Col("source", "str", False, "where the row comes from: raw file | sheet | cell range (or EIOPA publication)")

ASSET_CLASSES = ("gov_bond", "corp_bond", "covered_bond", "loan", "equity_type1", "equity_type2",
                 "equity_strategic_type1", "equity_strategic_type2", "equity_qinfra", "equity_qinfra_corp",
                 "property", "cash_equivalent", "cash_at_bank", "other")
BONDS = ("gov_bond", "corp_bond", "covered_bond", "loan")
EQUITIES = ("equity_type1", "equity_type2", "equity_strategic_type1", "equity_strategic_type2", "equity_qinfra",
            "equity_qinfra_corp")
NL_SEGMENTS = tuple(f"nl{i:02d}" for i in range(1, 13))
HEALTH_SEGMENTS = ("h01", "h02", "h03", "h04")
VIEWS = ("gross", "net")
SCENARIO_SUBMODULES = {
    "nl": ("lapse",),
    "life": ("mortality", "longevity", "disability", "lapse_up", "lapse_down", "lapse_mass", "expense", "revision", "cat"),
    "health_slt": ("mortality", "longevity", "disability", "lapse_up", "lapse_down", "lapse_mass", "expense", "revision"),
    "health_nslt": ("lapse",),
    "health_cat": ("mass_accident", "accident_concentration", "pandemic"),
}
CAT_PERILS = {
    "natcat": ("windstorm", "earthquake", "flood", "hail", "subsidence"),
    "np_property": ("np_property",),
    "manmade": ("motor", "marine", "aviation", "fire", "liability", "credit_suretyship"),
    "other": ("group1", "group2", "group3", "group4", "group5"),
}
COUNTERPARTY_KINDS = ("reinsurer", "reinsurer_collateralised", "bank", "derivative", "other")
RECEIVABLE_KINDS = ("intermediary", "cedant", "policyholder", "other")

TABLES: tuple[Table, ...] = (
    Table("scalars", ("key",), (
        Col("key", "str", True, "one of SCALARS"),
        Col("value", "float", True, "the number (decimal for rates: 0.25 = 25%)"),
        SRC), "single figures: EIOPA symmetric adjustment, operational-risk volumes, LAC DT, own funds, control totals",
        ("mkt", "op", "lac_dt", "own_funds"), "Finance, EIOPA"),
    Table("assets", ("asset_id",), (
        Col("asset_id", "str", True, "unique line id (ISIN, or ISIN + custodian when held twice)"),
        Col("name", "str", False, "description"),
        Col("isin", "str", False, "ISIN"),
        Col("issuer", "str", False, "issuer / counterparty name"),
        Col("issuer_group", "str", False, "single name for concentration (ultimate parent); empty = issuer"),
        Col("asset_class", "str", True, "drives the market shocks", ASSET_CLASSES),
        Col("currency", "str", True, "ISO currency of the asset"),
        Col("market_value_eur", "float", True, "Solvency II value incl. accrued interest, EUR"),
        Col("nominal_eur", "float", False, "par amount in EUR (to project a bond's cash flows)"),
        Col("coupon_rate", "float", False, "annual coupon, decimal (0.035 = 3.5%)"),
        Col("coupon_frequency", "int", False, "coupons per year (1, 2, 4, 12); empty = 1"),
        Col("maturity_date", "date", False, "maturity (bonds)"),
        Col("modified_duration", "float", False, "modified duration in years; empty = computed from cash flows"),
        Col("rating", "str", False, "ECAI rating(s); several separated by ';' (second best is used)"),
        Col("cqs", "int", False, "credit quality step 0-6; empty = from rating; both empty = unrated"),
        Col("eea_government", "bool", False, "central government / central bank of an EEA state, ECB, MDB or international organisation exempt under DR Art 180(2)"),
        Col("domestic_currency", "bool", False, "government bond denominated and funded in the issuer's domestic currency; empty = true"),
        Col("spread_exempt", "bool", False, "override the spread exemption (empty = rule of the contract)"),
        Col("conc_exempt", "bool", False, "override the concentration exemption (empty = rule of the contract)"),
        Col("in_conc_base", "bool", False, "counts in Assets_xl for concentration; empty = true"),
        SRC), "investment list after look-through, one row per line (S.06.02 basis)", ("mkt", "def"), "Finance"),
    Table("asset_cashflows", ("asset_id", "t_years"), (
        Col("asset_id", "str", True, "assets.asset_id"),
        Col("t_years", "float", True, "time from the reporting date, years"),
        Col("amount_eur", "float", True, "coupon + redemption, EUR"),
        SRC), "optional: cash flows of interest-sensitive assets; without them a bond's flows are projected from its terms",
        ("mkt",), "Finance"),
    Table("rfr", ("currency", "maturity"), (
        Col("currency", "str", True, "ISO currency"),
        Col("maturity", "int", True, "years, 1 to 150"),
        Col("rate", "float", True, "basic risk-free spot rate, annual compounding, decimal"),
        SRC), "EIOPA risk-free term structures at the reporting date (with or without VA as period.json says)",
        ("mkt",), "EIOPA"),
    Table("liability_cashflows", ("currency", "t_years", "lob"), (
        Col("currency", "str", True, "ISO currency"),
        Col("t_years", "float", True, "time from the reporting date, years (mid-period convention as in the TP tool)"),
        Col("lob", "str", False, "line of business / segment (information)"),
        Col("bel_gross_eur", "float", False, "best-estimate cash flow, gross of retro, EUR, positive = outflow"),
        Col("recoverables_eur", "float", False, "retro recoverable cash flow, EUR, positive = inflow"),
        Col("bel_net_eur", "float", False, "net cash flow (gross - recoverables) when only the net is known; "
            "each row has bel_net_eur or both bel_gross_eur and recoverables_eur"),
        SRC), "undiscounted best-estimate cash flows by currency, from the TP tool", ("mkt",), "Actuarial (TP tool)"),
    Table("currency_exposure", ("currency",), (
        Col("currency", "str", True, "ISO currency"),
        Col("assets_eur", "float", True, "Solvency II assets in that currency, EUR"),
        Col("liabilities_eur", "float", True, "Solvency II liabilities in that currency (TP net of recoverables + other), EUR"),
        SRC), "Solvency II balance sheet by currency", ("mkt",), "Finance"),
    Table("counterparties", ("counterparty_id",), (
        Col("counterparty_id", "str", True, "unique id (LEI when known)"),
        Col("name", "str", False, "name"),
        Col("group", "str", False, "single name (group) the exposure is aggregated under; empty = counterparty_id"),
        Col("kind", "str", True, "LGD rule", COUNTERPARTY_KINDS),
        Col("rating", "str", False, "ECAI rating(s), ';' separated"),
        Col("cqs", "int", False, "credit quality step; empty = from rating"),
        Col("pd_override", "float", False, "probability of default when set by rule outside the CQS table"),
        Col("solvency_ratio", "float", False, "unrated Solvency II (re)insurer: its SII ratio (1.75 = 175%)"),
        Col("exposure_eur", "float", False, "bank: cash at bank; derivative / other: value of the exposure"),
        Col("recoverables_eur", "float", False, "reinsurer: best-estimate recoverables (+ receivables from it)"),
        Col("rm_eur", "float", False, "risk-mitigating effect of its contract; empty = allocated by recoverables"),
        Col("collateral_eur", "float", False, "collateral held, risk-adjusted value"),
        Col("collateral_factor", "float", False, "F: 1 when the collateral meets DR Art 214, else as the contract says; empty = 1"),
        Col("lei", "str", False, "LEI"),
        SRC), "type 1 exposures: retrocessionaires, banks, derivatives", ("def",), "Finance, Retro"),
    Table("receivables", ("receivable_id",), (
        Col("receivable_id", "str", True, "unique id (policy / account / bucket)"),
        Col("debtor", "str", False, "broker, cedant, ..."),
        Col("kind", "str", True, "type of debtor", RECEIVABLE_KINDS),
        Col("amount_eur", "float", True, "amount due, EUR"),
        Col("overdue_3m", "bool", True, "due for more than 3 months"),
        SRC), "type 2 exposures: receivables (aging report)", ("def",), "Finance (credit control)"),
    Table("prem_res_volumes", ("segment", "view"), (
        Col("segment", "str", True, "Solvency II segment", NL_SEGMENTS + HEALTH_SEGMENTS),
        Col("view", "str", True, "gross (before retro) or net (after retro)", VIEWS),
        Col("premium_next12_eur", "float", True, "P: premiums to be earned in the next 12 months"),
        Col("premium_last12_eur", "float", True, "P_last: premiums earned in the last 12 months"),
        Col("fp_existing_eur", "float", True, "FP_existing: premiums to be earned after 12 months, existing contracts"),
        Col("fp_future_eur", "float", True, "FP_future: premiums to be earned, contracts in the next 12 months"),
        Col("reserves_eur", "float", True, "best estimate of claims outstanding, in the view"),
        Col("geo_div", "float", False, "geographical diversification factor DIV, when given directly; empty = computed "
            "from prem_res_regions, else 1 (always 1 for the segments of DR Annex III(5))"),
        Col("np_factor", "float", False, "adjustment for non-proportional retro on sigma_prem; empty = 1"),
        SRC), "volume measures by segment (non-life and NSLT health premium & reserve risk)", ("nl", "health"),
        "Actuarial (TP tool), Finance"),
    Table("prem_res_regions", ("segment", "view", "region"), (
        Col("segment", "str", True, "Solvency II segment", NL_SEGMENTS + HEALTH_SEGMENTS),
        Col("view", "str", True, "gross / net", VIEWS),
        Col("region", "str", True, "geographical region of DR Annex III"),
        Col("premium_next12_eur", "float", True, "P of the region"),
        Col("premium_last12_eur", "float", True, "P_last of the region"),
        Col("fp_existing_eur", "float", True, "FP_existing of the region"),
        Col("fp_future_eur", "float", True, "FP_future of the region"),
        Col("reserves_eur", "float", True, "best estimate of claims outstanding of the region"),
        SRC), "volume measures by region: the engine computes each segment's geographical diversification factor DIV "
        "from them (DR Art 116(5), Annex III); they add up to prem_res_volumes", ("nl", "health"),
        "Actuarial (TP tool, regional split)"),
    Table("uw_scenarios", ("module", "submodule", "view"), (
        Col("module", "str", True, "module", tuple(SCENARIO_SUBMODULES)),
        Col("submodule", "str", True, "scenario: see SCENARIO_SUBMODULES"),
        Col("view", "str", True, "gross / net", VIEWS),
        Col("loss_eur", "float", True, "fall in basic own funds under the scenario, EUR (negative = gain)"),
        SRC), "scenario results computed by the TP tool: lapse, life, SLT health, health cat", ("nl", "life", "health"),
        "Actuarial (TP tool)"),
    Table("nl_cat", ("group", "peril", "view"), (
        Col("group", "str", True, "cat sub-module", tuple(CAT_PERILS)),
        Col("peril", "str", True, "peril / scenario: see CAT_PERILS"),
        Col("view", "str", True, "gross / net", VIEWS),
        Col("loss_eur", "float", True, "capital requirement of the peril after its regional aggregation, EUR"),
        SRC), "non-life catastrophe by peril", ("nl",), "Actuarial / cat modelling, UW"),
    Table("second_floor", ("node", "view"), (
        Col("node", "str", True, "result node code (qrt contract nodes)"),
        Col("view", "str", True, "gross / net", VIEWS),
        Col("value_eur", "float", True, "the second floor's figure"),
        SRC), "the second floor's official results, node by node: the reference truth", ("reconcile",), "Second floor"),
)
TABLE_BY_NAME = {t.name: t for t in TABLES}

# scalars.key: (doc, used_by)
SCALARS: dict[str, tuple[str, str]] = {
    "equity_symmetric_adjustment": ("EIOPA equity symmetric adjustment at the reporting date, decimal", "mkt.equity"),
    "intangible_assets_eur": ("intangible assets recognised in the SII balance sheet", "bscr.intangible"),
    "lac_tp_eur": ("adjustment for the loss-absorbing capacity of technical provisions (<= 0); empty = 0", "scr"),
    "lac_dt_eur": ("LAC DT as determined by Finance (<= 0); when set it is used as given", "scr.lac_dt"),
    "tax_rate": ("tax rate for the notional LAC DT when lac_dt_eur is empty", "scr.lac_dt"),
    "lac_dt_cap_eur": ("cap of the notional LAC DT: net DTL + recoverable DTA justified by Finance", "scr.lac_dt"),
    "capital_add_on_eur": ("capital add-on set by the supervisor; empty = 0", "scr"),
    "rm_reinsurance_eur": ("override of the total risk-mitigating effect of retro used in type 1", "def.type1"),
    "op_earn_life_eur": ("gross earned premiums, life (incl. SLT health), last 12 months", "op"),
    "op_earn_life_ul_eur": ("of which unit-linked", "op"),
    "op_pearn_life_eur": ("same, the 12 months before", "op"),
    "op_pearn_life_ul_eur": ("of which unit-linked, the 12 months before", "op"),
    "op_earn_nl_eur": ("gross earned premiums, non-life (incl. NSLT health), last 12 months", "op"),
    "op_pearn_nl_eur": ("same, the 12 months before", "op"),
    "op_tp_life_eur": ("gross TP without risk margin, life (incl. SLT health)", "op"),
    "op_tp_life_ul_eur": ("of which unit-linked", "op"),
    "op_tp_nl_eur": ("gross TP without risk margin, non-life (incl. NSLT health)", "op"),
    "op_exp_ul_eur": ("expenses on unit-linked business, last 12 months", "op"),
    "of_tier1_unrestricted_eur": ("basic own funds, tier 1 unrestricted", "own_funds"),
    "of_tier1_restricted_eur": ("tier 1 restricted (already within the 20% limit)", "own_funds"),
    "of_tier2_eur": ("tier 2", "own_funds"),
    "of_tier3_eur": ("tier 3", "own_funds"),
    "of_eligible_scr_eur": ("eligible own funds to meet the SCR as reported by Finance (S.23.01 R0540), control", "own_funds"),
    "check_total_investments_eur": ("control: investments + cash in the SII balance sheet", "check"),
    "check_bel_gross_eur": ("control: gross BEL (S.02), to compare with the discounted cash flows", "check"),
    "check_recoverables_eur": ("control: recoverables from retro (S.02)", "check"),
}

PERIOD_FIELDS = {
    "period": "period name, e.g. 2026Q4",
    "as_at": "reporting date, YYYY-MM-DD",
    "entity": "legal entity",
    "reporting_currency": "EUR",
    "rfr_basis": "no_va | with_va: which EIOPA curve rfr.csv holds",
    "params": "regulatory parameter set (qrt/params/<id>.json), default sf_2015_35",
    "modules": "{mkt, def, life, health, nl}: true = in scope; false = declared not applicable (0)",
    "ir_asset_valuation": "z_spread (default): bonds revalued with a constant spread over the curve, priced to their "
                          "market value | rfr: cash flows discounted at the risk-free curve only (as the second floor)",
    "prepared_by": "who prepared inputs/",
    "prepared_on": "when",
    "notes": "free text",
}
MODULES = ("mkt", "def", "life", "health", "nl")
