## Archived 2026-12-12: note before the quarter test, calibration check and trailing window wrap

# RE-ENTRY - index_options

Updated 2026-12-11 by Claude Fable 5.2 (forecast pipeline and copula rerun; (B) carried unchanged from the 2026-12-05 note). Two workstreams: (A) option-mispricing research (cell test, ITM forecast, copula joint scenarios) and (B) the options-edge build, MIO chain and efficiency corrections (other session).

## Now

- **(A) DUBIOUS DATA, EXCLUDED (owner 2026-12-08):** APRN ARNC AYX CHK.1 COG CS CTL CZR DD NRZ REGI SLCA TELL TIF WUBA WLL.1 I are out of every ITM run, score, cell test and copula input. List and reasons: `/home/russell/data/index_options/derived/daily-closes/v20261208/excluded-series.csv`. Dataset `v20261211` has no member for them; results dated before 2026-12-08 still include them.
- **Direction (Path A0011):** find, confirm and size option mispricing that survives costs: (1) statistical tests flag cells, (2) a forecast, (3) the MIO sizes. Stage 3 is not defined: do not anchor on it.
- **(A) Cells per year (all sell side; Path A0012):** 2020: 2,477; 2021: 1,053; 2022: 1,680; 2023: 2,259. 2018 and 2019 are scored on the 2020 cells.
- **(A) Forecast (Path A0015, locked; A0013 retired):** puts = smile market probability; calls = that plus a LightGBM correction (46 features, `lgbm_tuned`, 671 trees, fit from the flat market's logit on a 15% sample). Document `docs/explanations/itm-forecast.pdf`.
- **(A) Forecast is now pipeline pieces (ADR-0342 amendment 1; 2026-12-11):** `OptionProbabilityColumns`, `OffsetClassifier`, `sample` on `SklearnTableFit`, `carry` and empty `metrics` on `TableBinaryScore`, `PairedBinaryScore`. On 2018-2022 it reproduces the one-off: same 4,772,455 rows, market logits within 2e-13, every yearly score within 0.0003 of `itm-forecast.tex` section 10 (2018 -0.0082 against -0.0084, from the pipeline's own sample). 2020-2022 mean -0.0058 against the flat market (se 0.0020, too small), 5 of 12 quarters lost, worst +0.0283 (2020 Q1). Not proven better than the market.
- **(A) 2023 predictions exist as inputs only:** 587,391 rows, never scored against the market. Do not score or choose on them.
- **(A) Copula rerun on the accepted forecast, 2020-2023 (Path A0014; memo `docs/memos/2026-12-11-joint-scenarios-accepted-forecast-2020-2023.md`):** Student t beats independence on the count every year and Gaussian in 2020-2022. Count CRPS, t: 2020 52.1 (10 December: 45.5), 2021 23.3 (23.7), 2022 22.7, 2023 9.5. Not better than 10 December: the forecast sits at 13-15% every quarter while 3-27% finish in the money. Shrinkage 0 chosen every year (edge of the grid).
- **(A) Review state:** every slice RED then GREEN (Claude Opus 5.5) with Sonnet lenses; no open Critical or Major at branch `claude/itm-pipeline-20261211`. Minor backlog is in the memo's "Open".
- **(A) Documents:** `docs/explanations/README.md` is the index. Current: `option-miscalibration-test.pdf`, `itm-forecast.pdf`, `joint-scenarios-design.pdf`, `mio-inputs.pdf` (its "Not defined yet" section is open).
- **(A) Symbols and the scenario on paper (`docs/explanations/mio-inputs.pdf`, third edition of 2026-12-11, the owner's notation):** side, type and option in the superscript; stock, session and year in the subscript; one meaning per letter. Its section "Open" was written before this wrap: the forecast's 2023 predictions and the copula scenarios from the forecast now exist (memo of 11 December); the square-root rule across expiries still stands unapplied.
- **(B) Efficiency corrections (ADR-0341), reviewed candidate 22d7884 (GPT-6):** closed; limits unchanged (opt-in POSIX cache; custom preprocessing uncached). Options-edge build (ADR-0336..0340) and MIO chain unchanged; everything synthetic.

## JSONs used (all under `children/index_options/configs/`)

- **Cell test per year:** `stage1-cell-test-w2020.json` .. `-w2023.json`; `python -m dskit.pipeline run configs/stage1-cell-test-w<Y>.json --asof <Y-1>-12-31`.
- **Market probabilities (dataset build):** `option-probability-itm-v20261211.json`; registration `source-store-itm-dataset-v20261211.json` (pin `22b73db6…`).
- **Forecast per year:** `workflow-itm-forecast.json` + `itm-forecast-template.json`, `itm-forecast-args.json`, `itm-forecast-window-2018.json` .. `-2023.json`. Run: `python -m dskit.pipeline workflow workflow-itm-forecast.json --args itm-forecast-args.json --args itm-forecast-window-<Y>.json` (1-2 min, declare 10 GiB).
- **Paired score 2018-2022:** `itm-forecast-score-2018-2022.json`; `python -m dskit.pipeline run configs/itm-forecast-score-2018-2022.json --asof 2022-12-31`.
- **Copula:** `joint-scenarios-w2020.json` .. `-w2023.json`; `source-store-daily-closes-v20261208.json`, `source-store-itm-forecast-predictions-v20261211.json` (pin `a5eea83d…`). Run: `python -m index_options.joint_runs run configs/joint-scenarios-w<Y>.json --outputs <new folder> --julia /home/russell/.local/bin/julia`. Measured 2026-12-11: 22-76 min, up to 6.4 GB RAM, 2.4-8.8 GB disk a year; a one-fold check is `pilot ... --fold 2019Q4`.
- **Older classifier and reselection (outdated, kept):** `itm-ml-*.json`, `workflow-itm-lgbm-*.json`, `decisions/itm-w2020/`, `decisions/itm-w2022/`, `source-store-itm-predictions-v20261207.json`.

## Where the data is

- Dataset `ml-dataset-itm v20261211`: `/home/russell/data/index_options/derived/ml-dataset-itm/v20261211/` (598 stocks, 78,776,464 rows, 5 GB); parent `v20261207` beside it.
- Panel: `/home/russell/data/index_options/cache/itm-table-panel/v20261211/0703e9e6…` (22 GB, rebuildable from the dataset).
- Forecast runs, predictions and paired score: `/home/russell/data/index_options/runs/itm-forecast/v20261211/` (`w<Y>/`, `score/`, onboarding root `ob/`).
- Copula runs: `/home/russell/data/index_options/runs/joint-scenarios/v20261211/w<Y>/run/` (20 GB in all); the 10 December runs stay at `/mnt/d/index_options/runs/joint-scenarios/v20261208/`.
- One-off forecast outputs the pipeline was checked against: `/home/russell/data/index_options/runs/itm-lgbm-reselect-w2022/v20261207/`.
- Cell tests: `/mnt/d/survivorship-20261201/ml-plan-20261204/runs/stage1-json/w<Y>/`.

## Next (in order)

1. **Owner: what to do about probabilities that do not follow the quarters.** Neither the forecast nor the market tracks the quarterly in-the-money rate, and the copula cannot repair that. No tuning on 2018-2023; the forecast is scored once on 2024-2025 when unsealed (A0003).
2. Copula ideas, on earlier years only: correlations from recent data, fatter joint tails, a wider shrinkage grid (0 was chosen every year). No clean copula test year is left.
3. Open owner questions from 10 December: month or quarter as the unit; one landing per side; options that pay without crossing; the 125-return rule; the trading-day horizon.
4. Review backlog (Minor, deferred): `joint_runs` hashes the 22 GB panel on every run; the four copula documents' `outputs.notes` still mention D:; clustered errors understate with few periods (documented in `PairedBinaryScore`); ADR-0342 items from 2026-12-07 (mask on a text key, time-unit check, optional verify on panel reuse).
5. Graduation candidates: `HorizonTable` and `DailyCloses` in `index_options/joint_runs.py` use no index_options concept.
6. Deferred, unanswered: implied-volatility features proposal; vendor implied volatility recompute check; identity sources for the 33 tickers in `recon2/identity/needs-hand-entry.csv`.

## Blocked / owner decisions

- Disk (2026-12-12): C: 49 GiB free, reserve 5. D: 164 GiB free, reserve 150: write nothing new there. The old panel on D: (`itm-table-panel-84b3414c/v20261207`) and the w2020 pilot folder were deleted on 2026-12-12 (owner's yes); the 10 December copula runs cannot be rerun without rebuilding that panel. The 22 GB new panel is rebuildable; deleting it is the owner's call.
- The guard refuses a launch right after a large run until Windows memory is returned: run `~/.claude/hooks/free-windows-ram.sh`, then retry at the same declared peaks.
- `host_reserve_gib` is 5 (owner, 2026-12-04); restore to 10 when C: has room. Holdout 2024-25 stays sealed.
- Alarmed batches stay excluded (never cleared), except a batch whose only alarm is date coverage and that passes on trading sessions (owner).

## Read first

- `docs/decisioning/path.csv` (A0009, A0011, A0012, A0014, A0015); the 11 December memo; `docs/explanations/itm-forecast.pdf`
- ADR-0342 amendment 1 and ADR-0331 amendment 4 in `docs/architecture/decision-log.md`
- (B) ADR-0341; [Options edge study](research/strategy-economics/2026-12-01-options-edge.md); ADR-0336..0340

## Do not

- Request, read or decode anything dated 2024 or later; every parquet read takes a date bound at the read call.
- Tune features, settings or the rule on 2018-2023, score the forecast on 2023, or choose a year's cells from that year's outcomes.
- Use a rank-selected stock's sessions from before its admission year for entry, testing or the forecast (Path A0009); the copula's dependence estimate is the one exception (A0014).
- Impute, fill or interpolate a model input; clear an alarmed snapshot; overwrite a hashed file.
- Bypass storage_guard or change reserves.
- Edit Path rows or Current Work; treat a flag as a trade; build new modules where a JSON on the existing nodes will do.

