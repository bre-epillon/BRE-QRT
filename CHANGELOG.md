# Changelog

## 0.1.0 (2026-12-18), contract v0.1 draft

- Standard-formula engine: market (interest by revaluation with z-spreads, equity, property, spread, currency,
  concentration), counterparty default (type 1 with RM of retro, type 2), non-life (premium & reserve, lapse, cat
  aggregation), life and SLT health (scenario aggregation), NSLT health, BSCR, operational risk, LAC DT, own funds,
  solvency ratio; gross and net of retro.
- Input contract (12 tables + period.json), input and result checks, immutable run folders with manifests.
- Reconciliation with the second floor node by node; what-if scenarios with deltas.
- Outputs: results.json / .csv / .xlsx, S.25.01 view, details per sub-module, self-contained dashboard.
- Parameter set `sf_2015_35`, transcribed, not yet verified by a second person.
