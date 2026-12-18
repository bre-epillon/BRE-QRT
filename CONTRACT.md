# BRE-QRT contract: v0.2 draft

Status: **draft**, 18 December 2026. The engine follows the Solvency II standard formula; its regulatory
parameters (`qrt/params/sf_2015_35.json`) are transcribed and **not yet verified by a second person** (check R01
warns on every run until they are). The machine-readable form of this contract is `schema/qrt_contract_v0.2.json`,
generated from the code (`python tools/make_schema.py`); a test fails if the two disagree.

## 1. What this is

Our own, deterministic reproduction of the Solvency II **standard-formula SCR**, module by module and sub-module
by sub-module, for three uses:

1. **Match the second floor.** The second floor's figures are the final truth. Every run compares ours with
   theirs node by node (§6); a difference is something to explain, never something to overwrite.
2. **Analyse.** Every figure is traceable to its inputs: per asset, currency, single name, counterparty, segment.
3. **Project.** What-if scenarios change the inputs in memory and report the change in every node (§7).

Two views run side by side, as in the internal QRT tool:

| View | Meaning |
|---|---|
| `net` | after retro: the regulatory figure (S.25.01) |
| `gross` | before retro: the hypothetical requirement without risk mitigation; used for the risk-mitigating effect (RM) in counterparty default, and to show what retro buys |

Market and counterparty default risk are computed once on the actual balance sheet: their gross and net are
equal. Operational risk, the adjustments, the SCR, own funds and the ratio exist in `net` only (gross is empty).

## 2. Inputs

### Workflow

```
<data>/periods/<period>/raw/        files as received: Finance, EIOPA, UW / actuarial, second floor. Never modified.
<data>/periods/<period>/prepare/    the scripts that turned raw/ into inputs/ (kept as evidence, re-runnable)
<data>/periods/<period>/inputs/     the tables below: what the engine reads
```

The data folder is `QRT_DATA`, else `data_dir` in `qrt.toml`, else `~/qrt-data`. Never in the repository.
Preparing `inputs/` from `raw/` is a cleaning step (done by Claude with the skill, or by a person): every figure
is read from a raw file **by a script** kept in `prepare/`, never typed; every row says in `source` where it comes
from (`file | sheet | cells`). `qrt validate <period>` checks the result against this contract.

Amounts are in the reporting currency (EUR) at the reporting date's rates. Signs: assets and exposures positive;
BEL cash flows positive = paid out by us; recoverables positive = received from retrocessionaires; a scenario loss
positive = a fall in basic own funds. Unknown is empty, never 0. A true zero is a row with 0 and a source saying why.

### period.json

`period`, `as_at`, `entity`, `reporting_currency` (EUR), `rfr_basis` (`no_va` | `with_va`: which EIOPA curve
`rfr.csv` holds), `params` (parameter set, default `sf_2015_35`), `modules` (`mkt`, `def`, `life`, `health`, `nl`:
`false` declares a module not applicable, counted 0), `ir_asset_valuation` (`z_spread`, the default: bonds priced
with a constant spread over the curve fitted to their market value; `rfr`: their cash flows discounted at the
risk-free curve only, as the second floor does), `prepared_by`, `prepared_on`, `notes`.

### Tables (`inputs/<name>.csv`; empty templates in `templates/`; `qrt contract` prints every column)

| Table | Key | From | Used by | Holds |
|---|---|---|---|---|
| `scalars` | key | Finance, EIOPA | mkt, op, LAC, own funds | single figures (list below) |
| `assets` | asset_id | Finance | market, default | investment list after look-through (S.06.02 basis): class, currency, SII value, nominal, coupon, maturity, duration, rating / CQS, EEA government flag, exemption overrides, issuer group |
| `asset_cashflows` | asset_id, t_years | Finance | interest | optional: coupon + redemption flows; without them a bond's flows are projected from its terms |
| `rfr` | currency, maturity | EIOPA | interest | basic risk-free spot rates, maturities 1-150 |
| `liability_cashflows` | currency, t_years, lob | TP tool | interest | undiscounted BEL cash flows by currency: gross and recoverables, or the net alone (`bel_net_eur`) |
| `currency_exposure` | currency | Finance | currency | SII assets and liabilities by currency (FRBS) |
| `counterparties` | counterparty_id | Finance, retro | default type 1 | retrocessionaires (recoverables, collateral, RM), banks (cash), derivatives; rating / CQS / PD rule; single-name group |
| `receivables` | receivable_id | credit control | default type 2 | receivables with kind and whether due more than 3 months (aging report) |
| `prem_res_volumes` | segment, view | TP tool, Finance | NL, NSLT health | P, P_last, FP_existing, FP_future, claims BEL by Solvency II segment (`nl01`-`nl12`, `h01`-`h04`), gross and net; NP factor; DIV when given directly |
| `prem_res_regions` | segment, view, region | TP tool | NL, NSLT health | the same volumes by DR Annex III region: the engine computes each segment's DIV from them |
| `uw_scenarios` | module, submodule, view | TP tool | NL lapse, life, SLT health, NSLT lapse, health cat | loss in own funds under each scenario, gross and net |
| `nl_cat` | group, peril, view | cat modelling, UW | NL cat | requirement per peril after its regional aggregation, gross and net |
| `second_floor` | node, view | second floor | reconciliation | the second floor's figure for any node of §4 |

Scalars: `equity_symmetric_adjustment` (EIOPA, monthly), `intangible_assets_eur`, `lac_tp_eur`, `lac_dt_eur`
(LAC DT as determined by Finance) or `tax_rate` + `lac_dt_cap_eur` (notional LAC DT, capped), `capital_add_on_eur`,
`rm_reinsurance_eur` (override of RM), the operational-risk volumes `op_earn_*`, `op_pearn_*`, `op_tp_*`,
`op_exp_ul_eur`, own funds `of_tier1_unrestricted_eur`, `of_tier1_restricted_eur`, `of_tier2_eur`, `of_tier3_eur`,
`of_eligible_scr_eur` (as reported, control), controls `check_total_investments_eur`, `check_bel_gross_eur`,
`check_recoverables_eur`.

## 3. The calculation

Delegated Regulation (EU) 2015/35 as amended, standard formula, no USP, no simplification other than those named.
Every regulatory figure comes from the parameter set; the code holds none.

| Module | Computed by the engine | Taken as input |
|---|---|---|
| Market: interest | revaluation of every bond and of the net BEL under the up and down curves (Art 166-167, min +1 pt up, no decrease of negative rates; shocked rates rounded to 5 decimals half-up, as EIOPA and the second floor); bonds priced with a constant z-spread fitted to their market value, or at the risk-free curve (`ir_asset_valuation`); risk margin unchanged | curves, flows (or terms, or a duration) |
| Market: equity | type 1 / type 2 / strategic / qualifying infrastructure shocks with the symmetric adjustment; type 2 and infrastructure add up, 0.75 with type 1 | the asset class after look-through |
| Market: property, spread, currency, concentration | 25%; Art 176 / 180 bands by CQS and modified duration (floor 1); ±25% per currency (pegged factor where set), sum of the larger loss; excess over the CQS threshold × g by single name, √Σ² | classes, exemptions (EEA governments by default) |
| Market aggregation | correlation with A = 0 when the up shock binds, 0.5 when the down shock binds | |
| Default type 1 | LGD per counterparty (Art 192: retro 50% × (recoverables + 50% RM) − F × collateral; collateralised retro (Art 192(2)) 90% × (recoverables + 50% RM − F × collateral); derivatives 90% × (exposure + RM − F × collateral); banks and others 100%), single names, PD by CQS or rule, V_inter + V_intra, 3σ / 5σ / ΣLGD bands | RM per counterparty when known |
| Default type 2 | 90% of receivables from intermediaries due > 3 months, 15% of the rest | |
| Non-life | premium & reserve risk 3 σ V with the segment and geographic factors: DIV = Σ V_r² / (Σ V_r)² over the regions (Art 116(5)), 1 for segments 6, 10, 11, 12 and health segment 4 (Annex III(5)); module aggregation | lapse loss; cat per peril; regional volumes |
| NL cat | nat cat √Σ perils², man-made √Σ², other √((g1+g2)² + g3² + g4² + g5²), total √((nat + NP property)² + man-made² + other²) | each peril's requirement |
| Life, SLT health | lapse = max(up, down, mass); correlation matrices | each scenario's loss |
| Health | NSLT premium & reserve as non-life with the health segments; NSLT √(P&R² + lapse²); cat √(MA² + AC² + P²); module aggregation | scenario losses |
| BSCR | module correlation (default–non-life 0.5) + 80% of intangible assets | |
| RM of retro | diversified underwriting modules (life, health, non-life with the BSCR correlations) gross minus net; allocated to retrocessionaires by recoverables (DR Art 107) unless given | `rm_reinsurance_eur`, `rm_eur` |
| Operational | Art 204: max(premium, provision charge), capped at 30% BSCR, + 25% unit-linked expenses | volumes |
| LAC DT | as given by Finance; else − min(tax rate × (BSCR + Op + LAC TP), cap) | the figure or rate and cap |
| Own funds | tiers with the Art 82 limits (tier 3 < 15%, tier 2 + 3 ≤ 50% of SCR), or as reported | tiers |

SCR = BSCR + Op + LAC TP + LAC DT + add-on. Ratio = eligible own funds / SCR.

## 4. Outputs

```
<period>/runs/<run_id>/            one immutable folder per run (a correction is a new run)
    manifest.json        inputs and raw files with sha256, parameter set id + sha256 + who verified it, code commit,
                         who ran it, where, when, checks, sha256 of every output
    results.json         nodes, facts (interest direction, A, RM, σ, LAC DT method, ...), checks, reconciliation
    results.csv          one row per node: node, label, parent, level, gross, net, undiversified_gross /_net,
                         diversification_gross /_net (= undiversified − value), input_missing, note
    s2501.csv            S.25.01 rows R0010-R0220, column C0110, net of retro
    reconciliation.csv   node, view, ours, second_floor, diff (ours − theirs), rel_diff, tolerance, status, source
    details/*.csv        mkt_interest, mkt_spread, mkt_equity, mkt_currency, mkt_concentration, def_type1,
                         def_type1_names, def_type2, nl_prem_res, health_nslt_prem_res
    results.xlsx         the same for review: Summary, Modules (tree beside the second floor), one sheet per detail
    dashboard.html       self-contained: tiles, SCR build-up, tree with second-floor status, a tab per sub-module
<period>/latest/                   copy of the newest successful run
<period>/scenarios/<name>/<run_id>/  a scenario run (same files) + delta.csv + spec.json
<data>/runs.jsonl                   append-only log of runs, scenarios and errors
```

Nodes (`qrt contract` lists them): `scr` > `bscr` > `mkt`, `def`, `life`, `health`, `nl`, `bscr.intangible`;
`scr` > `op`, `lac_tp`, `lac_dt`, `add_on`; then `mkt.interest` ... `mkt.concentration`, `def.type1`, `def.type2`,
`life.mortality` ... `life.cat`, `health.slt[.x]`, `health.nslt.prem_res|lapse`, `health.cat[.x]`, `nl.prem_res`,
`nl.lapse`, `nl.cat.natcat|np_property|manmade|other[.peril]`; outside the tree `own_funds`, `ratio`, `memo.uw`
(diversified underwriting modules) and `memo.rm_reinsurance`.

## 5. Checks

Inputs (a fail stops the run before any calculation):

| Check | Level | Rule |
|---|---|---|
| I01 period.json | fail | present, complete, valid as-at, known modules |
| I02 / I04 / I05 | fail | required columns present; every value of its type; no empty required value |
| I03 | warn | columns outside the contract are ignored |
| I06 keys unique | fail | one row per key in every table |
| I07 allowed values | fail | asset classes, segments, scenarios, perils, scalar keys, CQS 0-6 |
| I08 sources | warn | every row says where it comes from |
| I09 module inputs | fail | a module in scope has inputs (or is declared not applicable) |
| I10 curves | fail | an EIOPA curve for every currency with interest-sensitive flows |
| I11 symmetric adjustment | fail | given when equities are held, within ±10% |
| I12 cash vs banks | warn | cash at bank in `assets` = bank exposures in `counterparties` |
| I13 control totals | warn | investments, recoverables add up to the S.02 controls |
| I14 liability flows | fail | every liability cash flow has its net: `bel_net_eur`, or `bel_gross_eur` and `recoverables_eur` (which agree when all three are given) |
| I15 asset valuation | fail | `ir_asset_valuation` is `z_spread` or `rfr` |

Results: R01 parameters verified (warn); R02 parameter set applies to the as-at date (fail); R03 correlation
matrices symmetric, unit diagonal, PSD (fail); R04 sub-modules in scope without input, counted 0 (warn); R05 no
aggregate above its parts (warn); R06 bonds approximated or not revalued in interest (warn); R07 bonds without a
duration in spread (warn); R08 discounted BEL flows vs the S.02 BEL (warn, 1%); R09 negative volumes set to 0
(warn); R10 negative receivables (warn); R11 SCR = BSCR + Op + adjustments (fail); R12 own funds vs reported
(warn); R13 tier 1 at least 50% of SCR (warn); R14 RM given per counterparty vs gross minus net of the underwriting
modules (warn, 0.1%); R15 a DIV above 1 (negative regional volumes) or regions that do not add up to their segment
(warn).

A run's status is the worst check; it is `warn` too when the second floor differs. Exit codes 0 / 2 / 1.

## 6. The second floor

`inputs/second_floor.csv`: `node, view, value_eur, source`, for any node of §4 the second floor reports (their
output's *Undiversified / Diversified* lines map to our `undiversified_*` and module values). Every row is compared:
`match` within max(1 EUR, 0.01%) (`--abs-tol`, `--rel-tol`; the ratio within 1e-6), else `differs`;
`only_second_floor` when we have no figure, `unknown_node` for a code we do not know; our level 0-1 nodes they do
not give are listed `only_ours`. A difference is explained from the leaves up (the detail tables say which asset,
counterparty or segment moves it), and either the input is corrected (new run) or the method difference is written
down in the period's notes. The second floor is never adjusted to us.

## 7. Scenarios and projections

`qrt scenario <period> spec.json` applies changes to the inputs in memory (`remove_rows`, `add_rows`, `set`,
`scale`, `set_scalar`; see `templates/scenario_example.json`), checks them like real inputs, recomputes, and writes a
scenario run with `delta.csv` (node, view, base, scenario, delta). The base inputs are never written to. A
projection is a scenario on the latest inputs (planned premiums, expected reserves, a new asset mix).

## 8. Interface

- Command line `python -m qrt <command> --json` (or `qrt.bat`): `init`, `validate`, `run`, `show`, `reconcile`,
  `scenario`, `runs`, `periods`, `verify`, `open`, `contract`, `params`, `demo`. One JSON document on stdout; exit
  code 0 done, 2 done with warnings or second-floor differences, 1 failed (`{"ok": false, "error", "hint"}`).
- Python: `from qrt import api` (`inputs`, `compute`, `latest`, `nodes`, `run`, `run_scenarios`, `apply`, `delta`).
- Files: `<period>/latest/results.json`, `results.csv`, `reconciliation.csv`, `dashboard.html` at stable paths.

## 9. Parameters and versioning

A parameter set is a JSON file in `qrt/params/` with the legal source of every table, the as-at window it applies
to and who verified it. A run records the set's id and sha256. Changing a parameter moves numbers: branch, second
person's review, then set `review.verified_by / verified_on` in the same reviewed change.

Contract: major version when a column or node is renamed or removed or changes meaning; minor when one is added.
Runs record the contract and tool versions and the code commit.

## 10. Open points

1. **Verify the parameter set** against the official consolidated text (second person). Least certain, marked
   `verify`: covered-bond spread bands, pegged-currency factors, the type 1 LGD wording and the PD table for unrated
   Solvency II reinsurers, the spread duration floor.
2. **Solvency II review.** The amended Delegated Regulation is expected to apply from 30 January 2027 (to confirm):
   new interest-rate shocks among other changes. `sf_2015_35` stops at 29 January 2027 (R02 fails after), so a new
   set, and the new interest formula, are needed before the Q1 2027 close.
3. **RM of retro.** The second floor takes RM per counterparty as an input (Q3 2026: the internal tool's figure,
   allocated by recoverables). The internal tool caps gross nat cat at 90m where the standard aggregation gives more
   (Q3 2026: 93.2m), so its RM is lower than the engine's (R14). Decide which is right and feed the second floor
   accordingly.
4. **Interest rate inputs.** The Finance investment list has no coupon column: get coupons or cash flows (custodian)
   or durations, otherwise bonds are approximated (R06). Liability cash flows by currency from the TP tool.
5. **Not computed yet** (inputs instead): nat cat regional aggregation and factors, man-made and other cat
   scenarios, life / SLT health / lapse scenarios (TP tool), health cat. MCR, S.23 own-funds detail and the S.26
   templates are not produced; S.25.01 row codes to be checked against the taxonomy in force.
6. **Assumptions to confirm**: an unrated exposure counts as CQS 6 in a single name's average CQS (concentration);
   EEA government bonds in domestic currency are exempt from spread and concentration by default; LAC DT method.
7. **Adapters.** v0.1 relies on per-period preparation scripts (`prepare/`). Once the layouts are stable, move them
   into the tool: FRBS currency exposure, aging report, OS retro recoveries, Finance working paper (investment list,
   S.02, own funds), EIOPA RFR and symmetric adjustment, the second floor's output workbook.
8. The early Streamlit prototype `bre-epillon/QRT-dashboard` is superseded by this tool: to retire once agreed.
9. **Q3 2026 reproduction** (`qrt-data/periods/2026Q3`, built by `prepare/build_inputs.py` from the second floor's
   own input tables): every node of S.25.01, S.26 and S.27 matches the second floor's baseline run of 3 November 2026
   to within 0.0001 EUR. Second-floor conventions found and adopted: asset interest flows are each bond's market value
   at ceil(duration) years discounted at the risk-free curve (`ir_asset_valuation = rfr`); shocked rates rounded to 5
   decimals half-up; currencies without an EIOPA curve take the USD curve; FP_future is 30% of the premiums of
   contracts written in the next 12 months earned after them (to explain); negative regional volumes give a DIV above 1
   (medical expense, net). The SF 2.10 run of the Solvency II review needs a new parameter set.
