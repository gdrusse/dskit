# RE-ENTRY - option_mispricing

Updated: 2026-12-16 by Claude Fable 5.2 (created by ADR-0344; carried over from `children/index_options`).
`IO` below means `children/index_options`, the frozen record: code, configs, memos and the full journal stay there.

## Now

- **No tradable edge.** Every option-selling test failed its stated bar (12-13 December); the fill probe closed the selling program. No run is in flight.
- **Cell test (Path A0012):** flags cells where bets finish in the money more or less often than priced. All sell side: 2020 2,477; 2021 1,053; 2022 1,680; 2023 2,259. 2018 and 2019 are scored on the 2020 cells.
- **ITM forecast (Path A0015, locked):** puts = smile market probability; calls = that plus a LightGBM correction. 2018-2022: 4,772,455 rows. 2020-2022 gain over the flat market -0.0053 log loss, p 0.27 over all options; -0.0070, p 0.001 on calls only. Not proven.
- **Joint scenarios (Path A0014, locked):** the Student t copula beats independence on the count every year 2020-2023, and Gaussian in 2020-2022. Count CRPS 52.1, 23.3, 22.7, 9.5. The forecast sits at 13-15% each quarter while 3-27% finish in the money.
- **2023 forecasts exist as inputs only** (587,391 rows), never scored against the market.

## Closed: do not rerun on the same years

| Idea | Result a quarter | Where (`IO/docs/`) |
|---|---|---|
| Flagged puts, cash-secured, 2020-2023 | -0.0105 against cash, p 0.21 | `research/itm-forecast-and-copula-concerns/2026-12-13-capital-angles-results.md` |
| Spreads, SPY hedge, exits, forecast filter | no better than the plain puts | same note |
| Own-stock hedge | -0.0085 against cash, p 0.089 | `.../2026-12-13-hedge-longindex-results.md` |
| Search of 5,292 cell selections | best family-wise p 0.849 | `.../2026-12-13-cell-search-results.md` |
| Flagged far calls at measured fills | +0.00046, p 0.658 | `.../2026-12-13-fill-probe-results.md` |
| SPY puts 2008-2023 | +0.0097, p 0.23; holding SPY +0.0250 | `.../2026-12-13-hedge-longindex-results.md` |
| Three-parameter calibration; 730-day copula window | no better | `memos/2026-12-12-quarter-test-calibration-and-trailing-window.md` |
| Pre-earnings straddles | dead on spreads (median 12% of premium) | `.../2026-12-15-where-next-candidates.md` |

Measured cost: real sales give up 0.683 of the half-spread.

## Next

1. Owner: pick any new idea; its rules are written and approved before data. Nothing is authorized.
2. Open questions of 10 December: month or quarter as the unit; one landing per side; options that pay without crossing; the 125-return rule; the trading-day horizon.
3. Untried for the joint tail: a market-factor model with implied correlation or VIX (new data through onboarding).
4. Code to bring over when next built on: `IO/index_options/joint_runs.py`, `joint_checks.py`, `datafiles.py`; `HorizonTable` and `DailyCloses` could graduate to dskit.
5. Carried backlog: items 5 and 7 of "Next" in `IO/docs/RE-ENTRY.md` (minor review findings; implied-volatility features proposal; vendor volatility check; identity sources for 33 tickers).

## Blocked / owner decisions

- Path rows: drafts in `docs/plans/2026-12-16-path-rows-draft.md`; only the owner adds them. Until then the locked rows in `IO/docs/decisioning/path.csv` bind this lane.
- Opening the sealed 2024-2025 holdout, once, is the owner's call.
- Disk: C: about 6 GiB free on 2026-12-16, reserve 5. Rebuildable: the 22 GB panel, 39 GB of copula runs (deletion needs the owner's yes).

## Where the data is (under `/home/russell/data/index_options/`)

- Dataset `derived/ml-dataset-itm/v20261211/` (598 stocks, 78,776,464 rows); panel `cache/itm-table-panel/v20261211/`.
- Forecasts `runs/itm-forecast/v20261211/`; copula `runs/joint-scenarios/v20261211/` and `v20261212-trailing/`; trade prints `raw/theta-trade-quote-calls/v20261213/`.
- Excluded stocks: `derived/daily-closes/v20261208/excluded-series.csv`. Commands and JSONs: `IO/docs/RE-ENTRY.md`, "JSONs used".

## Read first

- `IO/docs/memos/2026-12-13-flagged-cells-profit-tests.md`
- `IO/docs/memos/2026-12-11-joint-scenarios-accepted-forecast-2020-2023.md`
- `IO/docs/explanations/README.md` (test, forecast and scenario documents)
- `docs/plans/2026-12-16-path-rows-draft.md`

## Do not

- Request, read or decode anything dated 2024 or later; every parquet read takes a date bound at the read call.
- Tune on 2018-2023, score the forecast on 2023, or choose a year's cells from that year's outcomes.
- Use the 17 doubtful stocks: APRN ARNC AYX CHK.1 COG CS CTL CZR DD NRZ REGI SLCA TELL TIF WUBA WLL.1 I.
- Impute a model input, clear an alarmed batch, bypass `storage_guard`, or edit Path rows.
