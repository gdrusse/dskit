## Archived 2026-12-15: note before the gamma-momentum wrap

# RE-ENTRY - index_options

Updated 2026-12-13 by Claude Opus 5.5 (trade prints pulled for the far-calls book, ADR-0343, and the fill probe run: no lead; earlier the same day Claude Fable 5.2's profit tests; (B) carried unchanged from the 2026-12-05 note). Two workstreams: (A) option-mispricing research (cell test, ITM forecast, copula joint scenarios) and (B) the options-edge build, MIO chain and efficiency corrections (other session).

## Now

- **(A) DUBIOUS DATA, EXCLUDED (owner 2026-12-08):** APRN ARNC AYX CHK.1 COG CS CTL CZR DD NRZ REGI SLCA TELL TIF WUBA WLL.1 I are out of every ITM run, score, cell test and copula input. List and reasons: `/home/russell/data/index_options/derived/daily-closes/v20261208/excluded-series.csv`. Dataset `v20261211` has no member for them; results dated before 2026-12-08 still include them.
- **Direction (Path A0011):** find, confirm and size option mispricing that survives costs: (1) statistical tests flag cells, (2) a forecast, (3) the MIO sizes. Stage 3 is not defined: do not anchor on it.
- **(A) Cells per year (all sell side; Path A0012):** 2020: 2,477; 2021: 1,053; 2022: 1,680; 2023: 2,259. 2018 and 2019 are scored on the 2020 cells.
- **(A) Forecast (Path A0015, locked; A0013 retired):** puts = smile market probability; calls = that plus a LightGBM correction (46 features, `lgbm_tuned`, 671 trees, fit from the flat market's logit on a 15% sample). Document `docs/explanations/itm-forecast.pdf`.
- **(A) Forecast is now pipeline pieces (ADR-0342 amendment 1; 2026-12-11):** `OptionProbabilityColumns`, `OffsetClassifier`, `sample` on `SklearnTableFit`, `carry` and empty `metrics` on `TableBinaryScore`, `PairedBinaryScore`. On 2018-2022 it reproduces the one-off: same 4,772,455 rows, market logits within 2e-13, every yearly score within 0.0003 of `itm-forecast.tex` section 10 (2018 -0.0082 against -0.0084, from the pipeline's own sample). 2020-2022 mean -0.0058 against the flat market (se 0.0020, too small), 5 of 12 quarters lost, worst +0.0283 (2020 Q1). Not proven better than the market.
- **(A) 2023 predictions exist as inputs only:** 587,391 rows, never scored against the market. Do not score or choose on them.
- **(A) Copula rerun on the accepted forecast, 2020-2023 (Path A0014; memo `docs/memos/2026-12-11-joint-scenarios-accepted-forecast-2020-2023.md`):** Student t beats independence on the count every year and Gaussian in 2020-2022. Count CRPS, t: 2020 52.1 (10 December: 45.5), 2021 23.3 (23.7), 2022 22.7, 2023 9.5. Not better than 10 December: the forecast sits at 13-15% every quarter while 3-27% finish in the money. Shrinkage 0 chosen every year (edge of the grid).
- **(A) Close-out of 12 December (memo `docs/memos/2026-12-12-quarter-test-calibration-and-trailing-window.md`; ADR-0342 amendment 2, ADR-0331 amendment 5):** (1) `PairedBinaryScore` reports `quarter_test` (`stats.sign_flip_test`): on twelve quarters the forecast's 2020-2022 gain is -0.0053, t -1.19, p 0.27 over all options (the clustered t -2.94 overstates), but -0.0070, p 0.001 on calls; puts carry the smile alone. (2) A three-parameter calibration of the smile is not better than the rule (calibration minus rule +0.0044, p 0.53; worse on calls, p 0.0005; worst quarter +0.080 against +0.028): A0015 stands. (3) A 730-day trailing window for the copula's rank history changes almost nothing (count CRPS 51.5/23.2/22.6/9.5 against 52.1/23.3/22.7/9.5; joint pairs still over-simulated in 2021-2023): the joint-tail error is not old crash data. Research behind it: `docs/research/itm-forecast-and-copula-concerns/` (four notes).
- **(A) Profit tests of 12-13 December (memo `docs/memos/2026-12-13-flagged-cells-profit-tests.md`; twelve notes in `docs/research/itm-forecast-and-copula-concerns/`):** scratch studies, rules pushed before each run, every result rebuilt by a second agent and recomputed by the lead. Selling every flagged row at the bid lost in 2020-2022 (payoff over premium 1.18). On capital, 2020-2023: plain cash-secured puts -0.0105 a quarter against cash (8 of 16 quarters above), and put spreads, a SPY hedge, an exit at 3 times the premium and a forecast filter on far calls are all no better. Volatility timing and stricter cells are not confirmed; high-volatility stocks help a little. The worst-case level (every put in the money at 90th-percentile depth) holds on 2018-2019 but is 22 to 38 times the premium. By the stated gate an optimizer is not worth designing on this set of cells. Later on 13 December: a search of 5,292 cell selections found no lead (picker -1.319 a quarter on the next year; best selection family-wise p 0.849); realistic fills leave the puts at -0.0091 (below cash even at the mid) and the far calls at +0.0002; SPY puts on the same dates are +0.0041 (p 0.80) and the flagged book is 0.0132 a quarter below them; web research finds the documented premium in index options, not single stocks. A short position in each put's own stock cuts the swings and leaves the book below cash (-0.0085, p 0.089). Monthly SPY puts on 2008-2023 earn +0.0097 a quarter (p 0.23) and are beaten by holding SPY (+0.0250). No book is a lead. Do not rerun these.
- **(A) Trade prints for the far calls (ADR-0343; memo of 13 December, section 5):** C0 is the one book near break-even: +0.0035 a quarter at the mid, breaking even at 78.8% of the half-spread. New `option_trade_quote` stream and `ThetaTradeQuoteExport` (commit `b58bc94b`; Opus build, Sonnet review, the one Major fixed, 2,422 onboarding tests pass). Pulled 2018-01-05 to 2022-12-30: 34,628 units, 336 stocks, 21.26M trades (19.81M under today's tickers plus 1.46M under FB/MYL/GPS/BBT). 229 units have no trades; no alarm; verify OK. Duplicate-key limit off by config: the vendor gives split prints one key. **Fill probe ran (owner's go; `2026-12-13-fill-probe-results.md`): real sales give up E = 0.683 of the half-spread (break-even 0.788); C0 at that fill +0.00046 a quarter, p 0.658: not a lead, so the selling program is closed (rule 3).** Two Sonnet lanes agree; lead recomputed. Every test imposes no lag; a one-day delay is slightly worse (-0.0020 a quarter) and changes nothing.
- **(A) Review state:** every slice RED then GREEN (Claude Opus 5.5), one Sonnet lens each and a final lens on the merged branch `claude/itm-closeout-20261212`; no open Critical or Major. Minor backlog is in the two memos' "Open".
- **(A) Documents:** `docs/explanations/README.md` is the index. Current: `option-miscalibration-test.pdf`, `itm-forecast.pdf`, `joint-scenarios-design.pdf`, `mio-inputs.pdf` (its "Not defined yet" section is open).
- **(A) Symbols and the scenario on paper (`docs/explanations/mio-inputs.pdf`, third edition of 2026-12-11, the owner's notation):** side, type and option in the superscript; stock, session and year in the subscript; one meaning per letter. Its section "Open" was written before this wrap: the forecast's 2023 predictions and the copula scenarios from the forecast now exist (memo of 11 December); the square-root rule across expiries still stands unapplied.
- **(B) Efficiency corrections (ADR-0341), reviewed candidate 22d7884 (GPT-6):** closed; limits unchanged (opt-in POSIX cache; custom preprocessing uncached). Options-edge build (ADR-0336..0340) and MIO chain unchanged; everything synthetic.

## JSONs used (all under `children/index_options/configs/`)

- **Cell test per year:** `stage1-cell-test-w2020.json` .. `-w2023.json`; `python -m dskit.pipeline run configs/stage1-cell-test-w<Y>.json --asof <Y-1>-12-31`.
- **Market probabilities (dataset build):** `option-probability-itm-v20261211.json`; registration `source-store-itm-dataset-v20261211.json` (pin `22b73db6…`).
- **Forecast per year:** `workflow-itm-forecast.json` + `itm-forecast-template.json`, `itm-forecast-args.json`, `itm-forecast-window-2018.json` .. `-2023.json`. Run: `python -m dskit.pipeline workflow workflow-itm-forecast.json --args itm-forecast-args.json --args itm-forecast-window-<Y>.json` (1-2 min, declare 10 GiB).
- **Paired score 2018-2022:** `itm-forecast-score-2018-2022.json`; `python -m dskit.pipeline run configs/itm-forecast-score-2018-2022.json --asof 2022-12-31`.
- **Calibration check 2018-2022 (report only):** `workflow-itm-calibration.json` + `itm-calibration-template.json`, `itm-calibration-args.json` passed after the forecast args and window file; score `itm-calibration-score-2018-2022.json` (its notes hold the recipe for calibration minus rule). Never pass the 2023 window.
- **Copula:** `joint-scenarios-w2020.json` .. `-w2023.json`; `source-store-daily-closes-v20261208.json`, `source-store-itm-forecast-predictions-v20261211.json` (pin `a5eea83d…`). Run: `python -m index_options.joint_runs run configs/joint-scenarios-w<Y>.json --outputs <new folder> --julia /home/russell/.local/bin/julia`. Measured 2026-12-11: 22-76 min, up to 6.4 GB RAM, 2.4-8.8 GB disk a year; a one-fold check is `pilot ... --fold 2019Q4`.
- **Copula with the trailing window:** `joint-scenarios-w2020-trailing.json` .. `-w2023-trailing.json` (`ranks.trailing_days` 730; otherwise equal to the 11 December documents), same command.
- **Older classifier and reselection (outdated, kept):** `itm-ml-*.json`, `workflow-itm-lgbm-*.json`, `decisions/itm-w2020/`, `decisions/itm-w2022/`, `source-store-itm-predictions-v20261207.json`.

## Where the data is

- Dataset `ml-dataset-itm v20261211`: `/home/russell/data/index_options/derived/ml-dataset-itm/v20261211/` (598 stocks, 78,776,464 rows, 5 GB); parent `v20261207` beside it.
- Panel: `/home/russell/data/index_options/cache/itm-table-panel/v20261211/0703e9e6…` (22 GB, rebuildable from the dataset).
- Forecast runs, predictions and paired score: `/home/russell/data/index_options/runs/itm-forecast/v20261211/` (`w<Y>/`, `score/`, onboarding root `ob/`).
- Copula runs: `/home/russell/data/index_options/runs/joint-scenarios/v20261211/w<Y>/run/` (20 GB in all); the 10 December runs stay at `/mnt/d/index_options/runs/joint-scenarios/v20261208/`.
- Close-out runs: calibration `/home/russell/data/index_options/runs/itm-calibration/v20261212/` (`w<Y>/`, `score/`; 0.2 GB); trailing-window copula `/home/russell/data/index_options/runs/joint-scenarios/v20261212-trailing/w<Y>/run/` (19 GB) and `w2022/pilot-2021Q4` (0.3 GB).
- One-off forecast outputs the pipeline was checked against: `/home/russell/data/index_options/runs/itm-lgbm-reselect-w2022/v20261207/`.
- Cell tests: `/mnt/d/survivorship-20261201/ml-plan-20261204/runs/stage1-json/w<Y>/`.
- Trade prints (ADR-0343): `/home/russell/data/index_options/raw/theta-trade-quote-calls/v20261213/` (`parquet/`, `parquet-old-tickers/`, onboarding stores beside them, `empty_units*.log`; 1.6 GB). Sources `configs/source-theta-trade-quote-calls*.json`, export params `configs/export-theta-trade-quote-calls.json`. The Theta terminal starts with the `java -jar` line of `/home/russell/data/thetadata/driver/start_all.sh` (not the chain); run `python -m dskit...` from outside `/home/russell/dskit`, or the main checkout shadows `PYTHONPATH`.

## Next (in order)

1. **Option selling is closed** (fill probe, 13 December: no lead). Owner decides the next direction. Fable research of 13 December (`docs/research/itm-forecast-and-copula-concerns/2026-12-13-thetadata-schemes.md`): nothing clears the bar; options-as-information for stocks fails; least-bad is an SPX end-of-day momentum overlay (+0.007 a quarter, p 0.36); three owner questions open there. On 13 December every test of option selling failed its stated bar: the flagged cells plain, selected, hedged (index, spread, exit, own stock) and at realistic fills, and SPY puts on 2020-2023 and on 2008-2023. The stated consequence is that option selling is closed on these data. Nothing further is authorized. If a book is ever pursued, it needs the capital-weighted baseline as pipeline pieces (not built; decision-log entry first) and one test on the sealed 2024-2025, which was not touched. The existing index put-write documents (`configs/run-theta-h5-index-harvests*.json`) point at an SPX export that is no longer at `/home/russell/data/thetadata/parquet-v2/options-index/theta`.
2. Owner: which scenarios feed the optimizer (11 December, per A0014 as written, or the trailing-window ones; they are nearly the same).
3. Open owner questions from 10 December: month or quarter as the unit; one landing per side; options that pay without crossing; the 125-return rule; the trading-day horizon.
4. Not pursued (research of 12 December): making the probabilities follow each quarter needs a forecast of the market's direction. Options left for the joint tail, untried: a market-factor model with implied correlation or VIX (needs new data through onboarding).
5. Review backlog (Minor, deferred): ADR-0343 export check holds a snapshot's keys in memory, connector memory per unit unbounded, empty guard per batch; `joint_runs` hashes the 22 GB panel on every run; the four 11 December copula documents' `outputs.notes` still mention D:; ADR-0342 items from 2026-12-07 (mask on a text key, time-unit check, optional verify on panel reuse); the sweep tool's text pass times out.
6. Graduation candidates: `HorizonTable` and `DailyCloses` in `index_options/joint_runs.py` use no index_options concept.
7. Deferred, unanswered: implied-volatility features proposal; vendor implied volatility recompute check; identity sources for the 33 tickers in `recon2/identity/needs-hand-entry.csv`.

## Blocked / owner decisions

- Disk (2026-12-13, after the trade pull): C: 26 GiB free, reserve 5. D: 164 GiB free, reserve 150: write nothing new there. Rebuildable or repeatable, deletion is the owner's call: the 22 GB panel, the 19 GB trailing-window copula runs, the 20 GB 11 December copula runs. The 10 December copula runs cannot be rerun without rebuilding their panel (deleted 2026-12-12, owner's yes).
- The guard refuses a launch right after a large run, or beside one, until Windows memory is returned: run `~/.claude/hooks/free-windows-ram.sh`, then retry at the same declared peaks; two copula years side by side fit only at the start.
- `host_reserve_gib` is 5 (owner, 2026-12-04); restore to 10 when C: has room. Holdout 2024-25 stays sealed.
- Alarmed batches stay excluded (never cleared), except a batch whose only alarm is date coverage and that passes on trading sessions (owner).

## Read first

- `docs/decisioning/path.csv` (A0009, A0011, A0012, A0014, A0015); the memos of 11 and 12 December; `docs/explanations/itm-forecast.pdf`
- ADR-0343, ADR-0342 amendments 1 and 2, ADR-0331 amendments 4 and 5 in `docs/architecture/decision-log.md`
- (B) ADR-0341; [Options edge study](research/strategy-economics/2026-12-01-options-edge.md); ADR-0336..0340

## Do not

- Request, read or decode anything dated 2024 or later; every parquet read takes a date bound at the read call.
- Tune features, settings or the rule on 2018-2023, score the forecast on 2023, or choose a year's cells from that year's outcomes.
- Use a rank-selected stock's sessions from before its admission year for entry, testing or the forecast (Path A0009); the copula's dependence estimate is the one exception (A0014).
- Impute, fill or interpolate a model input; clear an alarmed snapshot; overwrite a hashed file.
- Bypass storage_guard or change reserves.
- Edit Path rows or Current Work; treat a flag as a trade; build new modules where a JSON on the existing nodes will do.

## Archived 2026-12-13: note before the trade-print pull wrap

# RE-ENTRY - index_options

Updated 2026-12-13 by Claude Fable 5.2 (profit tests of the flagged cells; quarter test, calibration check, trailing window; (B) carried unchanged from the 2026-12-05 note). Two workstreams: (A) option-mispricing research (cell test, ITM forecast, copula joint scenarios) and (B) the options-edge build, MIO chain and efficiency corrections (other session).

## Now

- **(A) DUBIOUS DATA, EXCLUDED (owner 2026-12-08):** APRN ARNC AYX CHK.1 COG CS CTL CZR DD NRZ REGI SLCA TELL TIF WUBA WLL.1 I are out of every ITM run, score, cell test and copula input. List and reasons: `/home/russell/data/index_options/derived/daily-closes/v20261208/excluded-series.csv`. Dataset `v20261211` has no member for them; results dated before 2026-12-08 still include them.
- **Direction (Path A0011):** find, confirm and size option mispricing that survives costs: (1) statistical tests flag cells, (2) a forecast, (3) the MIO sizes. Stage 3 is not defined: do not anchor on it.
- **(A) Cells per year (all sell side; Path A0012):** 2020: 2,477; 2021: 1,053; 2022: 1,680; 2023: 2,259. 2018 and 2019 are scored on the 2020 cells.
- **(A) Forecast (Path A0015, locked; A0013 retired):** puts = smile market probability; calls = that plus a LightGBM correction (46 features, `lgbm_tuned`, 671 trees, fit from the flat market's logit on a 15% sample). Document `docs/explanations/itm-forecast.pdf`.
- **(A) Forecast is now pipeline pieces (ADR-0342 amendment 1; 2026-12-11):** `OptionProbabilityColumns`, `OffsetClassifier`, `sample` on `SklearnTableFit`, `carry` and empty `metrics` on `TableBinaryScore`, `PairedBinaryScore`. On 2018-2022 it reproduces the one-off: same 4,772,455 rows, market logits within 2e-13, every yearly score within 0.0003 of `itm-forecast.tex` section 10 (2018 -0.0082 against -0.0084, from the pipeline's own sample). 2020-2022 mean -0.0058 against the flat market (se 0.0020, too small), 5 of 12 quarters lost, worst +0.0283 (2020 Q1). Not proven better than the market.
- **(A) 2023 predictions exist as inputs only:** 587,391 rows, never scored against the market. Do not score or choose on them.
- **(A) Copula rerun on the accepted forecast, 2020-2023 (Path A0014; memo `docs/memos/2026-12-11-joint-scenarios-accepted-forecast-2020-2023.md`):** Student t beats independence on the count every year and Gaussian in 2020-2022. Count CRPS, t: 2020 52.1 (10 December: 45.5), 2021 23.3 (23.7), 2022 22.7, 2023 9.5. Not better than 10 December: the forecast sits at 13-15% every quarter while 3-27% finish in the money. Shrinkage 0 chosen every year (edge of the grid).
- **(A) Close-out of 12 December (memo `docs/memos/2026-12-12-quarter-test-calibration-and-trailing-window.md`; ADR-0342 amendment 2, ADR-0331 amendment 5):** (1) `PairedBinaryScore` reports `quarter_test` (`stats.sign_flip_test`): on twelve quarters the forecast's 2020-2022 gain is -0.0053, t -1.19, p 0.27 over all options (the clustered t -2.94 overstates), but -0.0070, p 0.001 on calls; puts carry the smile alone. (2) A three-parameter calibration of the smile is not better than the rule (calibration minus rule +0.0044, p 0.53; worse on calls, p 0.0005; worst quarter +0.080 against +0.028): A0015 stands. (3) A 730-day trailing window for the copula's rank history changes almost nothing (count CRPS 51.5/23.2/22.6/9.5 against 52.1/23.3/22.7/9.5; joint pairs still over-simulated in 2021-2023): the joint-tail error is not old crash data. Research behind it: `docs/research/itm-forecast-and-copula-concerns/` (four notes).
- **(A) Profit tests of 12-13 December (memo `docs/memos/2026-12-13-flagged-cells-profit-tests.md`; twelve notes in `docs/research/itm-forecast-and-copula-concerns/`):** scratch studies, rules pushed before each run, every result rebuilt by a second agent and recomputed by the lead. Selling every flagged row at the bid lost in 2020-2022 (payoff over premium 1.18). On capital, 2020-2023: plain cash-secured puts -0.0105 a quarter against cash (8 of 16 quarters above), and put spreads, a SPY hedge, an exit at 3 times the premium and a forecast filter on far calls are all no better. Volatility timing and stricter cells are not confirmed; high-volatility stocks help a little. The worst-case level (every put in the money at 90th-percentile depth) holds on 2018-2019 but is 22 to 38 times the premium. By the stated gate an optimizer is not worth designing on this set of cells. Later on 13 December: a search of 5,292 cell selections found no lead (picker -1.319 a quarter on the next year; best selection family-wise p 0.849); realistic fills leave the puts at -0.0091 (below cash even at the mid) and the far calls at +0.0002; SPY puts on the same dates are +0.0041 (p 0.80) and the flagged book is 0.0132 a quarter below them; web research finds the documented premium in index options, not single stocks. A short position in each put's own stock cuts the swings and leaves the book below cash (-0.0085, p 0.089). Monthly SPY puts on 2008-2023 earn +0.0097 a quarter (p 0.23) and are beaten by holding SPY (+0.0250). No book is a lead. Do not rerun these.
- **(A) Review state:** every slice RED then GREEN (Claude Opus 5.5), one Sonnet lens each and a final lens on the merged branch `claude/itm-closeout-20261212`; no open Critical or Major. Minor backlog is in the two memos' "Open".
- **(A) Documents:** `docs/explanations/README.md` is the index. Current: `option-miscalibration-test.pdf`, `itm-forecast.pdf`, `joint-scenarios-design.pdf`, `mio-inputs.pdf` (its "Not defined yet" section is open).
- **(A) Symbols and the scenario on paper (`docs/explanations/mio-inputs.pdf`, third edition of 2026-12-11, the owner's notation):** side, type and option in the superscript; stock, session and year in the subscript; one meaning per letter. Its section "Open" was written before this wrap: the forecast's 2023 predictions and the copula scenarios from the forecast now exist (memo of 11 December); the square-root rule across expiries still stands unapplied.
- **(B) Efficiency corrections (ADR-0341), reviewed candidate 22d7884 (GPT-6):** closed; limits unchanged (opt-in POSIX cache; custom preprocessing uncached). Options-edge build (ADR-0336..0340) and MIO chain unchanged; everything synthetic.

## JSONs used (all under `children/index_options/configs/`)

- **Cell test per year:** `stage1-cell-test-w2020.json` .. `-w2023.json`; `python -m dskit.pipeline run configs/stage1-cell-test-w<Y>.json --asof <Y-1>-12-31`.
- **Market probabilities (dataset build):** `option-probability-itm-v20261211.json`; registration `source-store-itm-dataset-v20261211.json` (pin `22b73db6…`).
- **Forecast per year:** `workflow-itm-forecast.json` + `itm-forecast-template.json`, `itm-forecast-args.json`, `itm-forecast-window-2018.json` .. `-2023.json`. Run: `python -m dskit.pipeline workflow workflow-itm-forecast.json --args itm-forecast-args.json --args itm-forecast-window-<Y>.json` (1-2 min, declare 10 GiB).
- **Paired score 2018-2022:** `itm-forecast-score-2018-2022.json`; `python -m dskit.pipeline run configs/itm-forecast-score-2018-2022.json --asof 2022-12-31`.
- **Calibration check 2018-2022 (report only):** `workflow-itm-calibration.json` + `itm-calibration-template.json`, `itm-calibration-args.json` passed after the forecast args and window file; score `itm-calibration-score-2018-2022.json` (its notes hold the recipe for calibration minus rule). Never pass the 2023 window.
- **Copula:** `joint-scenarios-w2020.json` .. `-w2023.json`; `source-store-daily-closes-v20261208.json`, `source-store-itm-forecast-predictions-v20261211.json` (pin `a5eea83d…`). Run: `python -m index_options.joint_runs run configs/joint-scenarios-w<Y>.json --outputs <new folder> --julia /home/russell/.local/bin/julia`. Measured 2026-12-11: 22-76 min, up to 6.4 GB RAM, 2.4-8.8 GB disk a year; a one-fold check is `pilot ... --fold 2019Q4`.
- **Copula with the trailing window:** `joint-scenarios-w2020-trailing.json` .. `-w2023-trailing.json` (`ranks.trailing_days` 730; otherwise equal to the 11 December documents), same command.
- **Older classifier and reselection (outdated, kept):** `itm-ml-*.json`, `workflow-itm-lgbm-*.json`, `decisions/itm-w2020/`, `decisions/itm-w2022/`, `source-store-itm-predictions-v20261207.json`.

## Where the data is

- Dataset `ml-dataset-itm v20261211`: `/home/russell/data/index_options/derived/ml-dataset-itm/v20261211/` (598 stocks, 78,776,464 rows, 5 GB); parent `v20261207` beside it.
- Panel: `/home/russell/data/index_options/cache/itm-table-panel/v20261211/0703e9e6…` (22 GB, rebuildable from the dataset).
- Forecast runs, predictions and paired score: `/home/russell/data/index_options/runs/itm-forecast/v20261211/` (`w<Y>/`, `score/`, onboarding root `ob/`).
- Copula runs: `/home/russell/data/index_options/runs/joint-scenarios/v20261211/w<Y>/run/` (20 GB in all); the 10 December runs stay at `/mnt/d/index_options/runs/joint-scenarios/v20261208/`.
- Close-out runs: calibration `/home/russell/data/index_options/runs/itm-calibration/v20261212/` (`w<Y>/`, `score/`; 0.2 GB); trailing-window copula `/home/russell/data/index_options/runs/joint-scenarios/v20261212-trailing/w<Y>/run/` (19 GB) and `w2022/pilot-2021Q4` (0.3 GB).
- One-off forecast outputs the pipeline was checked against: `/home/russell/data/index_options/runs/itm-lgbm-reselect-w2022/v20261207/`.
- Cell tests: `/mnt/d/survivorship-20261201/ml-plan-20261204/runs/stage1-json/w<Y>/`.

## Next (in order)

1. **Owner decision (13 December results):** every test of option selling failed its stated bar: the flagged cells plain, selected, hedged (index, spread, exit, own stock) and at realistic fills, and SPY puts on 2020-2023 and on 2008-2023. The stated consequence is that option selling is closed on these data. Nothing further is authorized. If a book is ever pursued, it needs the capital-weighted baseline as pipeline pieces (not built; decision-log entry first) and one test on the sealed 2024-2025, which was not touched. The existing index put-write documents (`configs/run-theta-h5-index-harvests*.json`) point at an SPX export that is no longer at `/home/russell/data/thetadata/parquet-v2/options-index/theta`.
2. Owner: which scenarios feed the optimizer (11 December, per A0014 as written, or the trailing-window ones; they are nearly the same).
3. Open owner questions from 10 December: month or quarter as the unit; one landing per side; options that pay without crossing; the 125-return rule; the trading-day horizon.
4. Not pursued (research of 12 December): making the probabilities follow each quarter needs a forecast of the market's direction. Options left for the joint tail, untried: a market-factor model with implied correlation or VIX (needs new data through onboarding).
5. Review backlog (Minor, deferred): `joint_runs` hashes the 22 GB panel on every run; the four 11 December copula documents' `outputs.notes` still mention D:; ADR-0342 items from 2026-12-07 (mask on a text key, time-unit check, optional verify on panel reuse); the sweep tool's text pass times out.
6. Graduation candidates: `HorizonTable` and `DailyCloses` in `index_options/joint_runs.py` use no index_options concept.
7. Deferred, unanswered: implied-volatility features proposal; vendor implied volatility recompute check; identity sources for the 33 tickers in `recon2/identity/needs-hand-entry.csv`.

## Blocked / owner decisions

- Disk (2026-12-12, after the close-out runs): C: 34 GiB free, reserve 5. D: 164 GiB free, reserve 150: write nothing new there. Rebuildable or repeatable, deletion is the owner's call: the 22 GB panel, the 19 GB trailing-window copula runs, the 20 GB 11 December copula runs. The 10 December copula runs cannot be rerun without rebuilding their panel (deleted 2026-12-12, owner's yes).
- The guard refuses a launch right after a large run, or beside one, until Windows memory is returned: run `~/.claude/hooks/free-windows-ram.sh`, then retry at the same declared peaks; two copula years side by side fit only at the start.
- `host_reserve_gib` is 5 (owner, 2026-12-04); restore to 10 when C: has room. Holdout 2024-25 stays sealed.
- Alarmed batches stay excluded (never cleared), except a batch whose only alarm is date coverage and that passes on trading sessions (owner).

## Read first

- `docs/decisioning/path.csv` (A0009, A0011, A0012, A0014, A0015); the memos of 11 and 12 December; `docs/explanations/itm-forecast.pdf`
- ADR-0342 amendments 1 and 2, ADR-0331 amendments 4 and 5 in `docs/architecture/decision-log.md`
- (B) ADR-0341; [Options edge study](research/strategy-economics/2026-12-01-options-edge.md); ADR-0336..0340

## Do not

- Request, read or decode anything dated 2024 or later; every parquet read takes a date bound at the read call.
- Tune features, settings or the rule on 2018-2023, score the forecast on 2023, or choose a year's cells from that year's outcomes.
- Use a rank-selected stock's sessions from before its admission year for entry, testing or the forecast (Path A0009); the copula's dependence estimate is the one exception (A0014).
- Impute, fill or interpolate a model input; clear an alarmed snapshot; overwrite a hashed file.
- Bypass storage_guard or change reserves.
- Edit Path rows or Current Work; treat a flag as a trade; build new modules where a JSON on the existing nodes will do.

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

