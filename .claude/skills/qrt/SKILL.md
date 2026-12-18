---
name: qrt
description: Prepare the Solvency II QRT / SCR inputs from the raw files of Finance, EIOPA, UW and actuarial, run the BRE-QRT standard-formula engine, reconcile it with the second floor and explain the differences sub-module by sub-module, and run what-if scenarios or projections of the SCR and solvency ratio. Use when the user mentions the QRT, SCR, solvency ratio, standard formula, a risk module (market, counterparty default, non-life, life, health, operational, LAC DT), the second floor's figures, or asks "what if" on capital.
---

# Solvency II SCR (BRE-QRT)

Repository: `C:\Users\ErikPillon\repos\BRE-QRT` (contract: `CONTRACT.md`). Run commands from there with
`.\qrt.bat <command> --json` or `.venv\Scripts\python.exe -m qrt <command> --json`. Exit codes: 0 done, 2 done with
warnings or second-floor differences, 1 failed. Report every warning and failed check; never hide one.

**The second floor's figures are the final truth.** Ours explain and anticipate them; a difference is something to
explain, never to paper over.

**Every figure you quote comes from a tool output** (`--json`, `results.json`, a CSV the run wrote). Never compute a
capital figure in prose, never type a figure into an input file. Quote the period, run id and as-at date.

## Which command answers what

| Question | Command |
|---|---|
| where do we stand? SCR, ratio, modules | `show <period> --depth 2 --json` (latest run) |
| do we match the second floor? | `reconcile <period> --json` (only the differences; `--all` for every node) |
| why does a sub-module differ? | the run's `details/*.csv` (per asset, currency, name, counterparty, segment) and `results.json` `facts` |
| are the inputs complete and consistent? | `validate <period> --json` |
| compute after a change of inputs | `run <period> --json` (a new immutable run; the old one stays) |
| what if / projection | write a spec (see `templates/scenario_example.json`) then `scenario <period> <spec> --json` |
| which runs exist, who ran them | `runs <period> --json`; integrity: `verify <period>` |
| which columns does a table take | `contract --json`; parameter set status: `params --json` |

## Preparing the inputs (the cleaning step)

The user drops the raw files in `<data>/periods/<period>/raw/` (`qrt init <period> --as-at YYYY-MM-DD` creates the
folders and empty templates). You turn them into `inputs/` following CONTRACT.md section 2. Rules:

1. **Read before writing.** Open each raw file and look at its layout (sheets, header rows, totals) before
   extracting. Raw files are confidential: never send their content anywhere, never copy them into the repository.
2. **Script, never type.** Write one script per source in `<period>/prepare/` (e.g. `prepare_assets.py`) that reads
   the raw file with pandas/openpyxl and writes the input CSV. Keep it: it is the evidence and it re-runs when a
   corrected file arrives. Fill `source` on every row as `file | sheet | cells` (or the EIOPA publication).
3. **Reconcile as you go.** Put the control totals in `scalars.csv` from the same raw files (S.02 investments, BEL,
   recoverables, eligible own funds) so checks I13, R08 and R12 prove the tables add up.
4. **Mappings are decisions, not guesses.** Asset class from the investment category and sector after look-through;
   CQS from the ratings (several: second best); EEA government flag from the issuer; class of business to Solvency II
   segment (`nl01`-`nl12`, `h01`-`h04`) from the TP tool's segmentation. When a mapping is not stated in a source,
   ask the user; record the mapping used in `prepare/` (e.g. `segment_map.csv`) and say so in `period.json` notes.
5. **Unknown is empty, never 0.** A true zero (no SLT health business, no property) is a row with 0 and a source
   saying why. A module the company does not have is `false` in `period.json` `modules`.
6. Run `validate` until there is no `fail`; then `run`. Explain each remaining warning to the user.

Where each table usually comes from (confirm with the user each quarter, names change):

| Table | Usual source |
|---|---|
| `assets` | Finance working paper `QRTs_Finance Working Paper <Q>.xlsx`, sheets `01 Investment ptf`, `02 Bank positions` (no coupon column: ask Finance or the custodian for coupons / cash flows, else give `modified_duration`) |
| `currency_exposure` | `Currency Exposure <Q>.xlsx`, sheet `FRBS` |
| `counterparties` | `OS Retro Recoveries <Q>.xlsx` (`OS Rec by Participants`: FAC, XOL, QS blocks, LEIs), bank positions, ratings |
| `receivables` | `Aging Report <Q>.xlsx` (`All Data_worked`: buckets > 90 days = due more than 3 months, intermediaries = brokers) |
| `rfr`, `equity_symmetric_adjustment` | EIOPA monthly risk-free rate publication at the as-at date (`RFR_spot_no_VA` or `_with_VA`, as `rfr_basis` says), symmetric adjustment publication |
| `liability_cashflows`, `prem_res_volumes`, `uw_scenarios` | the TP tool (Step 3) outputs; P and P_last from Finance |
| `nl_cat` | the cat modelling / second floor's cat sheets, per peril after regional aggregation |
| scalars: op volumes, own funds, LAC DT | Finance (P&L, S.02, S.23, tax) |
| `prem_res_regions` | the TP tool's regional split; or the second floor's `CM20` / `CM19 Geo diversification` sheets (16-qrs) |
| `second_floor` | the second floor's output workbook: map its lines to our nodes (`qrt contract` lists them); their *Undiversified / Diversified* lines are our `undiversified_*` and module values |

To reproduce a second-floor run, build the inputs from its own input tables (the `IT ...` sheets of the 16-qrs
workbook echo exactly what it computed from) and set `ir_asset_valuation` to `rfr` in period.json:
`qrt-data/periods/2026Q3/prepare/build_inputs.py` is the worked example (every cell it reads is named in the
rows' `source`, and it asserts each rebuilt table against the second floor's own totals).

## Explaining a difference with the second floor

Start from `reconcile`. Work from the leaves up: a module that differs because one sub-module differs is one
finding, not two. For the sub-module, use its detail table (`details/mkt_*.csv`, `def_type1.csv`, `nl_prem_res.csv`,
...) to find which asset, currency, counterparty or segment carries the gap, and check the input against the raw
file. Say whether it is an input difference (fix the input with the prepare script, new run) or a method difference
(record it; the contract's open points may already name it, e.g. RM of retro, LAC DT, unrated CQS). Never change an
input to force a match.

## Scenarios and projections

A spec lists changes to the inputs: `remove_rows`, `add_rows`, `set`, `scale`, `set_scalar`, with `where` on any
column. Build it from the user's words; show it to them before running when it encodes a judgement (a new asset's
rating, a growth rate). Report the deltas from `scenario --json` (`delta_net` per node, ratio), and point to the
scenario's `dashboard.html` and `delta.csv`.

## Changing the tool

Work on a branch in the repository. A change to `qrt/params/*.json` or to a formula moves numbers: tests, then a
second person's review before `main`. After changing `qrt/tables.py` or the nodes run `python tools/make_schema.py`.
Never commit data. Never push without the user's OK.
