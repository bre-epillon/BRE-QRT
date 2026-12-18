# Changelog

## 0.2.0 (2026-12-18), contract v0.2 draft

Reproduces the second floor's Q3 2026 baseline run node by node (S.25.01, S.26, S.27).

- Fix: type 1 LGD of a retrocessionaire deducts F × collateral after the 50% rate (DR Art 192); inside the rate only
  for collateralised retro and derivatives (`collateral_in_rate` in the parameter set). Moves numbers.
- Fix: σ reserve of non-proportional health reinsurance 17% (Annex XIV as amended by 2019/981), was 20%. Moves numbers.
- Geographical diversification: new table `prem_res_regions`; DIV computed per segment from it, 1 for the segments of
  Annex III(5) (`geo_div_one`); `geo_div` still wins when given.
- Interest: shocked rates rounded to 5 decimals half-up (`round_shocked_rates`), as EIOPA and the second floor; option
  `ir_asset_valuation = rfr` in period.json (flows at the risk-free curve, as the second floor); liability flows may
  be given net only (`bel_net_eur`).
- Checks I14 liability flows, I15 asset valuation, R14 RM given vs computed, R15 DIV above 1 / regions vs segments.

## 0.1.0 (2026-12-18), contract v0.1 draft

- Standard-formula engine: market (interest by revaluation with z-spreads, equity, property, spread, currency,
  concentration), counterparty default (type 1 with RM of retro, type 2), non-life (premium & reserve, lapse, cat
  aggregation), life and SLT health (scenario aggregation), NSLT health, BSCR, operational risk, LAC DT, own funds,
  solvency ratio; gross and net of retro.
- Input contract (12 tables + period.json), input and result checks, immutable run folders with manifests.
- Reconciliation with the second floor node by node; what-if scenarios with deltas.
- Outputs: results.json / .csv / .xlsx, S.25.01 view, details per sub-module, self-contained dashboard.
- Parameter set `sf_2015_35`, transcribed, not yet verified by a second person.
