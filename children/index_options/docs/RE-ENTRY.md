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

- Disk (2026-12-11): C: 49 GiB free, reserve 5. D: 154.6 GiB free, reserve 150: write nothing new there. The old panel on D: (`/mnt/d/index_options/cache/itm-table-panel-84b3414c/v20261207`, 9.4 GiB) and the 22 GB new panel are rebuildable; deleting either is the owner's call.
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

<!-- keep-both: the other merge side follows — prune at the next /wrap -->

# RE-ENTRY - index_options

Updated 2026-12-11 by Claude Fable 5.2 (ITM proposal; copula part from the 2026-12-10 note by Claude Opus 5.5; (B) carried unchanged from the 2026-12-05 note). Two workstreams: (A) option-mispricing research (cell test, ITM classifier and final rule, copula joint scenarios) and (B) the options-edge build, MIO chain and efficiency corrections (other session).

## Now

- **(A) DUBIOUS DATA, EXCLUDED (owner 2026-12-08):** APRN ARNC AYX CHK.1 COG CS CTL CZR DD NRZ REGI SLCA TELL TIF WUBA WLL.1 I are out of every ITM run, feature selection, score and cell test from 2026-12-08 on. Pass `configs/itm-ml-exclude-dubious-20261208.json`; list and reasons `/home/russell/data/index_options/derived/daily-closes/v20261208/excluded-series.csv`. Every result below dated before 2026-12-08 still includes them.
- **Direction (Path A0011):** find, confirm and size option mispricing that survives costs: (1) statistical tests flag cells, (2) an ML model, (3) the MIO sizes. Stage 3 is not defined: do not anchor on it.
- **(A) Procedure locked by the owner (Path A0012, A0013):** for a scored year Y the cell test runs on bets expiring 2017-01-01 to 31 Dec of Y-1 (sell and buy separate 10% families); the frozen classifier is refitted on all rows up to that date and scored on year Y's rows of those cells.
- **(A) Cells per year (all sell side):** 2020: 2,477; 2021: 1,053; 2022: 1,680; 2023: 2,259. Recomputed independently from the per-test rows, 0 differences.
- **(A) Forecast document (2026-12-11):** `docs/explanations/itm-forecast.pdf`: features, flat and smile market probabilities, the correction model, the rule (proposed and locked), scoring. The earlier classifier (LightGBM `r2_60`, 9 features, chosen on 2017-2019, Path A0013) is outdated; its document is in `docs/explanations/archive/itm-classifier-20261207/`. Path A0013 is retired and A0015 is the forecast (owner 2026-12-11).
- **(A) Yearly result (memo `docs/memos/2026-12-07-itm-classifier-yearly-2020-2023.md`):** log loss / AUC: 2020 0.287 / 0.71; 2021 0.319 / 0.81; 2022 0.330 / 0.84; 2023 0.174 / 0.82. Beats the constant guess every year. Puts under-predicted in 2021 and 2022 (2022: 11.3% said, 20.2% realized). Per-cell table: `docs/memos/data/2026-12-07-itm-walkforward/cells-2020-2023.csv`.
- **(A) Against the market (memo `docs/memos/2026-12-07-itm-classifier-vs-market.md`):** model vs Black-76 N(d2) at mid, paired log loss by expiry week: 2020 −0.019 (t −1.3; Brier t −3.3), 2021 +0.011 (t 0.5), 2022 +0.025 (t 2.2, market better: puts), 2023 −0.008 (t −5.0). Model wins on calls 2020-2022 and puts 2023. Market probability is risk-neutral and skew-free: approximate.
- **(A) Reselection on 2017-2021, scored on 2022 (memo `docs/memos/2026-12-09-itm-reselect-2022.md`, 17 stocks excluded from round 2 on):** 46 features (realized and semi vol kept, chain implied vol and the stock's ITM history dropped), setting `r2_03`. 2022 log loss 0.3495 vs market 0.3050 vs old model 0.3297: worse, all in puts (put shading reversed in 2022). Calls slightly beat the market (−0.0009, t −1.2). Market for puts + model for calls: −0.0003 overall, loses Q2 2022 with `r2_03`; with the start-from-market ad hoc model it won all 12 quarters 2020-2022 (chosen seeing 2022). Decisions `configs/decisions/itm-w2022/`.
- **(A) Copula built, 2020 and 2021 scored (Path A0014, ADR-0331 amendments 2-3; memo `docs/memos/2026-12-10-joint-scenarios-2020-2021.md`):** Student t beats independence on the in-the-money count in both years (2020 CRPS 45.5 vs 56.5, 2021 23.7 vs 25.5) and Gaussian in 2020 only. Not production-ready: it used the older 9-feature classifier, which says about 10% every quarter while 3% to 27% finish in the money. Owner wrapped 2026-12-10: probabilities first. 2022 and 2023 not run.
- **(A) Symbols and the scenario on paper (`docs/explanations/mio-inputs.pdf`, third edition of 2026-12-11, the owner's final draft of the notation):** every contract symbol carries i, j, k in the superscript (side, type, option), stock, session and year in the subscript; a letter always has the same indices and one meaning; no words in superscripts (cases "if j = put"); one definition per line; its section "Symbols" maps every renamed symbol. Section "Open" lists what still changes the numbers (no scenario from the forecast yet; no 2023 prediction; the square-root rule across expiries stands unapplied). Decided 2026-12-11: the overshoot history drops the 16 doubtful stocks from the next run (ADR-0331 amendment, with the `itm-forecast-build` session).
- **(A) Documents:** `docs/explanations/README.md` is the index (the condor is the synthetic S0 example only). Current: `option-miscalibration-test.pdf` (section 15 = the yearly procedure), `itm-forecast.pdf`, `joint-scenarios-design.pdf` (the decided copula), `mio-inputs.pdf` (sets, symbols, inputs, the scenario). Archived 2026-12-08 as older than five days: the t copula implementation write-up of 27 November, now `docs/explanations/archive/t-copula-20261127/` (its publication map and evidence keep the pre-archive paths and hashes). Each PDF is `pdflatex` run three times on the `.tex` beside it.
- **(B) Efficiency corrections (ADR-0341), reviewed candidate 22d7884 (GPT-6):** closed; limits unchanged (opt-in POSIX cache; custom preprocessing uncached). Options-edge build (ADR-0336..0340) and MIO chain unchanged; everything synthetic.

## JSONs used (all under `children/index_options/configs/`)

- **Cell test per year:** `stage1-cell-test-w2020.json` .. `-w2023.json`; registration `source-store-stage1-cell-test.json`. Run: `python -m dskit.pipeline run configs/stage1-cell-test-w<YEAR>.json --asof <YEAR-1>-12-31`.
- **Shared classifier inputs:** `itm-ml-args.json`; per year `itm-ml-window-2020.json` .. `-2023.json`; yearly overlay `itm-ml-walkforward-args.json`; dataset registrations `source-store-itm-dataset.json`, `source-store-itm-dataset-v20261207.json`.
- **Tuning (both rounds):** `workflow-itm-lightgbm-bayes.json` + `itm-lightgbm-bayes-template.json`; round-two points `decisions/itm-w2020/hpo2-points.json`.
- **Feature selection:** `workflow-itm-lgbm-s3a-blocks.json`, `workflow-itm-lgbm-s3b-nested.json`; order `decisions/itm-w2020/choice-order.json`.
- **2017-2021 reselection:** overlays `itm-ml-window-2022.json`, `itm-ml-reselect-w2022-args.json`, `itm-ml-exclude-dubious-20261208.json`; decisions `decisions/itm-w2022/`; runs `/home/russell/data/index_options/runs/itm-lgbm-reselect-w2022/v20261207/` (final fit, fit check, interim, ad hoc, WSL round-2 lanes).
- **Fit check and yearly fit:** `workflow-itm-lgbm-s5-s6-final.json` (steps `check`, `final`) + `itm-lightgbm-check-template.json`, `itm-lightgbm-final-template.json`.
- **Decisions:** `decisions/itm-w2020/choice-features.json` (9 features), `choice-final.json` (frozen setting), `choice-hpo.json`.
- **Yearly command:** `python -m dskit.pipeline workflow workflow-itm-lgbm-s5-s6-final.json --args itm-ml-args.json --args itm-ml-window-<YEAR>.json --args itm-ml-walkforward-args.json --args decisions/itm-w2020/choice-features.json --args decisions/itm-w2020/choice-final.json --only final`; the table-panel code it needs (ADR-0342) is on main since 2026-12-07.
- **Copula:** `joint-scenarios-w2020.json` .. `-w2023.json`; `source-store-daily-closes-v20261208.json`, `source-store-itm-predictions-v20261207.json`. Run: `python -m index_options.joint_runs run configs/joint-scenarios-w<YEAR>.json --outputs <new folder> --julia /home/russell/.local/bin/julia` (about 35 min, 5 GB RAM, 1.3 GB disk).

## Where the data is

- Dataset `ml-dataset-itm v20261207`: `/home/russell/data/index_options/derived/ml-dataset-itm/v20261207/` (pin `df73b450...`); parent `v20261205b` on `/mnt/d/survivorship-20261201/ml-plan-20261204/dataset/itm-v20261205b`.
- Yearly runs (models, predictions): `/home/russell/data/index_options/runs/itm-lgbm-walkforward/v20261207/w<YEAR>/`.
- Cell tests: `/mnt/d/survivorship-20261201/ml-plan-20261204/runs/stage1-json/w<YEAR>/`.
- Copula runs: `/mnt/d/index_options/runs/joint-scenarios/v20261208/w<YEAR>/run/`; the classifier panel they read: `/mnt/d/index_options/cache/itm-table-panel-84b3414c/v20261207` (9.4 GiB, rebuildable in 4 minutes).
- Removed in this wrap: listed in `/mnt/d/survivorship-20261201/ml-plan-20261204/purge-log-20261207.txt`.

## Next (in order)

1. **Copula rerun on the accepted forecast (Path A0014, A0015).** Register the forecast's predictions as a source (they exist only as one-off outputs under `/home/russell/data/index_options/runs/itm-lgbm-reselect-w2022/v20261207/`; 2023 needs its fit and smile probability made the same way, as inputs only), point the four `joint-scenarios-w<Y>.json` at them, rerun 2020-2023. No forecast, the market's included, tracks the quarterly in-the-money rate (predicted 12-16%, realized 3-27%), so that is not a gate; test joint tails and recent-data correlations on earlier years only. Open owner questions are in the copula memo.
2. **ITM forecast ACCEPTED (owner 2026-12-11, Path A0015; A0013 retired):** puts = smile market probability (linear implied-vol fit per chain), calls = that + the start-from-market LightGBM correction (46 features, `sobol_03`). 2020-2022 -0.0058 vs the flat market (9 December rule -0.0038), better in all five years 2018-2022, worst quarter +0.028; chosen on those years among about 35 variants, not proven; never scored on 2023 (the 9 December rule was, once: -0.0026, t -1.6). No tuning on 2018-2023; score once on 2024-2025 when unsealed. Document `docs/explanations/itm-forecast.pdf`; memos `docs/memos/2026-12-11-itm-forecast-final-proposal.md`, `2026-12-09-itm-final-rule-decision.md`; literature `docs/research/stock-options/2026-12-11-itm-premium-instability-literature.md`. The fits are one-off scripts, not pipeline run documents yet.
3. Done 2026-12-09: the Mac copy on D: is tarred (`/mnt/d/Storage/archives/index_options/itm-lgbm-proc-w2022-mac-runs/v20261209/`) and the partial panel `bf2b0509….pending` removed, both with the owner's yes.
4. ADR-0342 review backlog (Sonnet lens 2026-12-07, 0 Critical/Major, merged): refuse a `mask` on a text or date key; optional `mask` on the fit or state the asymmetry; check the time column's unit and that `read_bounds` cover it; optional `verify` on panel reuse and the train cut in the model sidecar; docstring for the once-per-process payload hash in `ParquetStreamRows`.
5. Graduation candidates (review nit): `HorizonTable` and `DailyCloses` in `index_options/joint_runs.py` use no index_options concept; move them into dskit when a second project needs them.
6. Deferred, unanswered: implied-volatility features proposal; vendor implied volatility recompute check; identity sources for the 33 tickers in `recon2/identity/needs-hand-entry.csv`.

## Blocked / owner decisions

- Disk (2026-12-10): C: 116 GiB free, reserve 5: put new run outputs there. D: 154.6 GiB free, reserve 150; a 4 GiB write there is already refused. Holdout 2024-25 (A0003) stays sealed.
- `host_reserve_gib` is 5 (owner, 2026-12-04); restore to 10 when C: has room.
- Alarmed batches stay excluded (never cleared), except a batch whose only alarm is date coverage and that passes on trading sessions (owner).
- `/home/russell/storage-investigation/storage_guard.py.bak-20261206-freephysical` is a leftover backup of an edit that was reverted; owner's call to delete.

## Read first

- `docs/decisioning/path.csv` (A0009, A0011, A0012, A0013, A0014); the memo above; the four documents in `docs/explanations/`
- `/mnt/d/survivorship-20261201/onboard/README.md` (new stocks)
- (B) ADR-0341; [Options edge study](research/strategy-economics/2026-12-01-options-edge.md); ADR-0336..0340

## Do not

- Request, read or decode anything dated 2024 or later; every parquet read takes a date bound at the read call.
- Re-tune the setting or the features per year, or choose a year's cells from that year's outcomes.
- Use a rank-selected stock's sessions from before its admission year for entry, testing or the classifier (Path A0009); the copula's dependence estimate is the one exception (A0014).
- Impute, fill or interpolate a model input; clear an alarmed snapshot; overwrite a hashed file.
- Bypass storage_guard or change reserves.
- Edit Path rows or Current Work; treat a flag as a trade; build new modules where a JSON on the existing nodes will do.
