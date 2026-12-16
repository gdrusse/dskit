# RE-ENTRY - options_mio

Updated: 2026-12-16 by Claude Fable 5.2 (created by ADR-0344; carried over from `children/index_options`).
`IO` below means `children/index_options`, the frozen record: code, configs, memos and the full journal stay there.

## Now

- **No formulation is defined or locked.** The 5 November test plan (Path A0010) was retired by the owner. Do not anchor forecasts on the optimizer.
- **No book to size yet.** By the gate of 12-13 December an optimizer is not worth designing on the flagged cells: the plain book loses to cash. See `option_mispricing`.
- **The chain is built and only tested on synthetic data:** update chain (ADR-0334), scenario wealth programs with a CVaR cap (ADR-0333), in `julia/DskitChain`, `julia/DskitJuMP` and `IO/julia/MioChain`.
- **The options-edge build (ADR-0336 to 0340) is synthetic only:** dividends and payment dates, cost attribution, optimizer ablation, hedge policies, dispersion cost screen. Efficiency work (ADR-0341) is closed.
- **Goal (owner, 2026-11-20):** positive every quarter or ahead of a benchmark, scored per quarter in % of capital against cash, the S&P 500 and PutWrite.

## What past runs showed (development periods, not evidence of an edge)

| Run | Result | Where (`IO/docs/`) |
|---|---|---|
| Q2-Q4 2021 walk-forward, 3 methods | all three lost on settled Q3 trades; none profitable in every quarter | `memos/2026-11-01-mio-q2-q4-walkforward.md` |
| Q1 2021, 3 methods | -$108, -$3,828, -$208 after fees | `memos/2026-10-30-mio-2021q1-stress-replay.md` |
| 2019, 8 runs with stresses | large profits that stress can reverse: one $42,278 profit became a $15,122 loss | `memos/2026-10-28-mio-execution-expiry-stress-replay.md` |

The 2019 and 2021 runs predate the current forecast (A0015) and the point-in-time universe rule (A0009).

## Next

1. Nothing is authorized. A book that beats cash before optimization comes first.
2. Owner: which scenarios feed the optimizer, the 11 December set (Path A0014 as written) or the trailing-window set. They are nearly the same.
3. Owner: the questions at the end of `IO/docs/research/mio-objective/2026-11-29-synthesis.md` (objective, Kelly form, tail level, allowed tail loss, scenario count).
4. If a book is pursued, its capital-weighted baseline must be pipeline pieces first (not built; decision-log entry first).

## Blocked / owner decisions

- Path rows: drafts in `docs/plans/2026-12-16-path-rows-draft.md`; only the owner adds them. Until then the locked rows in `IO/docs/decisioning/path.csv` bind this lane.
- Code stays in `IO`: `ledger_studies`, `mio_contract`, `observations`, `edge_calibration` and `rl_env` import one another in cycles. Untangling them is a project of its own.
- Disk: C: about 6 GiB free on 2026-12-16, reserve 5.

## Where the data is

- Scenarios: `/home/russell/data/index_options/runs/joint-scenarios/v20261211/w<Y>/run/` and `v20261212-trailing/`.
- Forecasts: `/home/russell/data/index_options/runs/itm-forecast/v20261211/`.
- Reports of past runs: `IO/docs/reports/`.

## Read first

- `IO/docs/explanations/mio-inputs.pdf` (the inputs, symbol by symbol) and `mio-glossary.md`
- `IO/docs/research/mio-objective/2026-11-29-synthesis.md`
- `IO/docs/memos/2026-11-17-mio-formulation.md` (the last weekly formulation)
- `IO/docs/research/strategy-economics/2026-12-01-options-edge.md`
- `docs/plans/2026-12-16-path-rows-draft.md`

## Do not

- Request, read or decode anything dated 2024 or later; every parquet read takes a date bound at the read call.
- Present development-period profit as an edge, or rerun the closed option-selling tests.
- Use the 17 doubtful stocks listed in the `option_mispricing` lane note.
- Impute an input, clear an alarmed batch, bypass `storage_guard`, or edit Path rows.
