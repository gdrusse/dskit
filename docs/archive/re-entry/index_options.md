## Archived 2026-12-11: note before the forecast pipeline and copula rerun wrap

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
- **(A) Scenario on paper (2026-12-08, `docs/explanations/mio-inputs.pdf`):** symbols for every quantity and an 8-step scenario from the classifier and the copula; its section "Not defined yet" is open. Review of that documents session: 0 unresolved Critical/Major (candidate `4ee533c7`).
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

## Archived 2026-12-10: note before the copula test wrap

# RE-ENTRY - index_options

Updated 2026-12-10 by Claude Opus 5.5 ((B) carried unchanged from the 2026-12-05 note). Two workstreams share this lane: (A) option-mispricing research, now with the cell test run per scored year and the ITM classifier scored 2020-2023, and (B) the options-edge build, MIO chain and efficiency corrections (other session).

## Now

- **(A) DUBIOUS DATA, EXCLUDED (owner 2026-12-08):** APRN ARNC AYX CHK.1 COG CS CTL CZR DD NRZ REGI SLCA TELL TIF WUBA WLL.1 I are out of every ITM run, feature selection, score and cell test from 2026-12-08 on. Pass `configs/itm-ml-exclude-dubious-20261208.json`; list and reasons `/home/russell/data/index_options/derived/daily-closes/v20261208/excluded-series.csv`. Every result below dated before 2026-12-08 still includes them.
- **Direction (Path A0011):** find, confirm and size option mispricing that survives costs: (1) statistical tests flag cells, (2) an ML model, (3) the MIO sizes. Stage 3 is not defined: do not anchor on it.
- **(A) Procedure locked by the owner (Path A0012, A0013):** for a scored year Y the cell test runs on bets expiring 2017-01-01 to 31 Dec of Y-1 (sell and buy separate 10% families); the frozen classifier is refitted on all rows up to that date and scored on year Y's rows of those cells.
- **(A) Cells per year (all sell side):** 2020: 2,477; 2021: 1,053; 2022: 1,680; 2023: 2,259. Recomputed independently from the per-test rows, 0 differences.
- **(A) Classifier:** LightGBM, setting `r2_60`, 9 features, both chosen on 2017-2019 only (17 + 65 tuning settings, feature selection 49 -> 9, fit check). Document: `docs/explanations/itm-classifier-training.pdf`.
- **(A) Yearly result (memo `docs/memos/2026-12-07-itm-classifier-yearly-2020-2023.md`):** log loss / AUC: 2020 0.287 / 0.71; 2021 0.319 / 0.81; 2022 0.330 / 0.84; 2023 0.174 / 0.82. Beats the constant guess every year. Puts under-predicted in 2021 and 2022 (2022: 11.3% said, 20.2% realized). Per-cell table: `docs/memos/data/2026-12-07-itm-walkforward/cells-2020-2023.csv`.
- **(A) Against the market (memo `docs/memos/2026-12-07-itm-classifier-vs-market.md`):** model vs Black-76 N(d2) at mid, paired log loss by expiry week: 2020 −0.019 (t −1.3; Brier t −3.3), 2021 +0.011 (t 0.5), 2022 +0.025 (t 2.2, market better: puts), 2023 −0.008 (t −5.0). Model wins on calls 2020-2022 and puts 2023. Market probability is risk-neutral and skew-free: approximate.
- **(A) Reselection on 2017-2021, scored on 2022 (memo `docs/memos/2026-12-09-itm-reselect-2022.md`, 17 stocks excluded from round 2 on):** 46 features (realized and semi vol kept, chain implied vol and the stock's ITM history dropped), setting `r2_03`. 2022 log loss 0.3495 vs market 0.3050 vs old model 0.3297: worse, all in puts (put shading reversed in 2022). Calls slightly beat the market (−0.0009, t −1.2). Market for puts + model for calls: −0.0003 overall, loses Q2 2022 with `r2_03`; with the start-from-market ad hoc model it won all 12 quarters 2020-2022 (chosen seeing 2022). Decisions `configs/decisions/itm-w2022/`.
- **(A) Copula decided by the owner (Path A0014, document `joint-scenarios-design.pdf`):** Student t from `julia/DskitCopulas` on daily returns 2017..Y-1 (all of a stock's sessions, dependence only), 125-day minimum, shrinkage and nu by forward quarterly holdout, sqrt(shorter/longer) across expiries, crossing from the classifier on flagged options, depth from pooled overshoot history; checks per days-to-expiry range on 2020-2023. Nothing built or run.
- **(A) Scenario on paper (2026-12-08, `docs/explanations/mio-inputs.pdf`):** symbols for every quantity and an 8-step scenario from the classifier and the copula; its section "Not defined yet" is open. Review of that documents session: 0 unresolved Critical/Major (candidate `4ee533c7`).
- **(A) Build plan (read-only check, two independent Opus inventories + a gap-refuting pass):** `/mnt/d/survivorship-20261201/ml-plan-20261204/copula-build-plan-20261207/plan.json` (inventories in `workflow-results.json`). Fit and holdout scoring reuse DskitChain `copula_terms` by JSON; the checks reuse `Crps`/`ThresholdWeightedCrps`. New: a rank-record writer (dskit `libs/copula.py`), a fit-and-draw task (DskitChain), one child module for join/snapshots/overshoot/checks, per-year JSONs, a daily-close registration. Needs an ADR-0331 amendment first. Compute unmeasured (arithmetic up to ~44 h single-thread for 2023): pilot one fold first.
- **(A) Documents:** `docs/explanations/README.md` is the index (the condor is the synthetic S0 example only). Current: `option-miscalibration-test.pdf` (section 15 = the yearly procedure), `itm-classifier-training.pdf`, `joint-scenarios-design.pdf` (the decided copula), `mio-inputs.pdf` (sets, symbols, inputs, the scenario). Archived 2026-12-08 as older than five days: the t copula implementation write-up of 27 November, now `docs/explanations/archive/t-copula-20261127/` (its publication map and evidence keep the pre-archive paths and hashes). Each PDF is `pdflatex` run three times on the `.tex` beside it.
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

## Where the data is

- Dataset `ml-dataset-itm v20261207`: `/home/russell/data/index_options/derived/ml-dataset-itm/v20261207/` (pin `df73b450...`); parent `v20261205b` on `/mnt/d/survivorship-20261201/ml-plan-20261204/dataset/itm-v20261205b`.
- Yearly runs (models, predictions): `/home/russell/data/index_options/runs/itm-lgbm-walkforward/v20261207/w<YEAR>/`.
- Cell tests: `/mnt/d/survivorship-20261201/ml-plan-20261204/runs/stage1-json/w<YEAR>/`.
- Removed in this wrap: listed in `/mnt/d/survivorship-20261201/ml-plan-20261204/purge-log-20261207.txt`.

## Next (in order)

1. Owner: answer the copula design's open questions (2: pre-admission history; 3: classifier probabilities on unflagged strikes, which unblocks the calibration gate; 4: validation lead). Question 1 is answered: Student t copula first, existing `julia/DskitCopulas`.
2. **Owner, ITM final rule** (memo `docs/memos/2026-12-09-itm-final-rule-decision.md`): logit p = logit p_mkt + a·f(x), a_call 1.0, a_put 0.2, validation finished. 2023 scored once (2026-12-10): rule 0.1794, market 0.1820 (-0.0026, t -1.6), recalibrated market 0.1785 (+0.0009, t 1.3); calls even, puts better than the market. Not proven better than the market; 2023 is spent. 20 other methods run on 2018-2022 (2026-12-10): none beats the rule on 2020-2022 (-0.0038), none beats the market in 2022; recommendation: keep the rule. Path row text in the memo, owner to approve.
3. Owner: tar the Mac copy on D: (`/mnt/d/survivorship-20261201/ml-plan-20261204/runs/itm-lgbm-proc/w2022/mac/runs`, 10,446 small files, frees about 10 GB), and remove the partial panel `bf2b0509….pending` (3.8 GB). The Mac staging (`~/Compute/itm-w2022`) is no longer needed and already approved for deletion. Nothing deleted yet.
4. ADR-0342 review backlog (Sonnet lens 2026-12-07, 0 Critical/Major, merged): refuse a `mask` on a text or date key; optional `mask` on the fit or state the asymmetry; check the time column's unit and that `read_bounds` cover it; optional `verify` on panel reuse and the train cut in the model sidecar; docstring for the once-per-process payload hash in `ParquetStreamRows`.
5. Copula design continues in its own session (worktree `/home/russell/wt/fable-copula-design-20261207`, branch `fable/copula-design-20261207`).
6. Deferred, unanswered: implied-volatility features proposal; vendor implied volatility recompute check; identity sources for the 33 tickers in `recon2/identity/needs-hand-entry.csv`.

## Blocked / owner decisions

- Disk (2026-12-10, after the owner's WSL disk compaction): C: 116 GiB free, reserve 5; D: 156 GiB free, reserve 150, shrinking. Holdout 2024-25 (A0003) stays sealed.
- `host_reserve_gib` is 5 (owner, 2026-12-04); restore to 10 when C: has room.
- Alarmed batches stay excluded (never cleared), except a batch whose only alarm is date coverage and that passes on trading sessions (owner).
- `/home/russell/storage-investigation/storage_guard.py.bak-20261206-freephysical` is a leftover backup of an edit that was reverted; owner's call to delete.

## Read first

- `docs/decisioning/path.csv` (A0009, A0011, A0012, A0013); the memo above; the four documents in `docs/explanations/`
- `/mnt/d/survivorship-20261201/onboard/README.md` (new stocks)
- (B) ADR-0341; [Options edge study](research/strategy-economics/2026-12-01-options-edge.md); ADR-0336..0340

## Do not

- Request, read or decode anything dated 2024 or later; every parquet read takes a date bound at the read call.
- Re-tune the setting or the features per year, or choose a year's cells from that year's outcomes.
- Use a rank-selected stock's sessions from before its admission year (Path A0009).
- Impute, fill or interpolate a model input; clear an alarmed snapshot; overwrite a hashed file.
- Bypass storage_guard or change reserves.
- Edit Path rows or Current Work; treat a flag as a trade; build new modules where a JSON on the existing nodes will do.

## Archived 2026-12-10: note of 2026-12-09 (final rule decided, before the share check)

# RE-ENTRY - index_options

Updated 2026-12-09 by Claude Opus 5.5 ((B) carried unchanged from the 2026-12-05 note). Two workstreams share this lane: (A) option-mispricing research, now with the cell test run per scored year and the ITM classifier scored 2020-2023, and (B) the options-edge build, MIO chain and efficiency corrections (other session).

## Now

- **(A) DUBIOUS DATA, EXCLUDED (owner 2026-12-08):** APRN ARNC AYX CHK.1 COG CS CTL CZR DD NRZ REGI SLCA TELL TIF WUBA WLL.1 I are out of every ITM run, feature selection, score and cell test from 2026-12-08 on. Pass `configs/itm-ml-exclude-dubious-20261208.json`; list and reasons `/home/russell/data/index_options/derived/daily-closes/v20261208/excluded-series.csv`. Every result below dated before 2026-12-08 still includes them.
- **Direction (Path A0011):** find, confirm and size option mispricing that survives costs: (1) statistical tests flag cells, (2) an ML model, (3) the MIO sizes. Stage 3 is not defined: do not anchor on it.
- **(A) Procedure locked by the owner (Path A0012, A0013):** for a scored year Y the cell test runs on bets expiring 2017-01-01 to 31 Dec of Y-1 (sell and buy separate 10% families); the frozen classifier is refitted on all rows up to that date and scored on year Y's rows of those cells.
- **(A) Cells per year (all sell side):** 2020: 2,477; 2021: 1,053; 2022: 1,680; 2023: 2,259. Recomputed independently from the per-test rows, 0 differences.
- **(A) Classifier:** LightGBM, setting `r2_60`, 9 features, both chosen on 2017-2019 only (17 + 65 tuning settings, feature selection 49 -> 9, fit check). Document: `docs/explanations/itm-classifier-training.pdf`.
- **(A) Yearly result (memo `docs/memos/2026-12-07-itm-classifier-yearly-2020-2023.md`):** log loss / AUC: 2020 0.287 / 0.71; 2021 0.319 / 0.81; 2022 0.330 / 0.84; 2023 0.174 / 0.82. Beats the constant guess every year. Puts under-predicted in 2021 and 2022 (2022: 11.3% said, 20.2% realized). Per-cell table: `docs/memos/data/2026-12-07-itm-walkforward/cells-2020-2023.csv`.
- **(A) Against the market (memo `docs/memos/2026-12-07-itm-classifier-vs-market.md`):** model vs Black-76 N(d2) at mid, paired log loss by expiry week: 2020 −0.019 (t −1.3; Brier t −3.3), 2021 +0.011 (t 0.5), 2022 +0.025 (t 2.2, market better: puts), 2023 −0.008 (t −5.0). Model wins on calls 2020-2022 and puts 2023. Market probability is risk-neutral and skew-free: approximate.
- **(A) Reselection on 2017-2021, scored on 2022 (memo `docs/memos/2026-12-09-itm-reselect-2022.md`, 17 stocks excluded from round 2 on):** 46 features (realized and semi vol kept, chain implied vol and the stock's ITM history dropped), setting `r2_03`. 2022 log loss 0.3495 vs market 0.3050 vs old model 0.3297: worse, all in puts (put shading reversed in 2022). Calls slightly beat the market (−0.0009, t −1.2). Market for puts + model for calls: −0.0003 overall, loses Q2 2022 with `r2_03`; with the start-from-market ad hoc model it won all 12 quarters 2020-2022 (chosen seeing 2022). Decisions `configs/decisions/itm-w2022/`.
- **(A) Copula decided by the owner (Path A0014, document `joint-scenarios-design.pdf`):** Student t from `julia/DskitCopulas` on daily returns 2017..Y-1 (all of a stock's sessions, dependence only), 125-day minimum, shrinkage and nu by forward quarterly holdout, sqrt(shorter/longer) across expiries, crossing from the classifier on flagged options, depth from pooled overshoot history; checks per days-to-expiry range on 2020-2023. Nothing built or run.
- **(A) Scenario on paper (2026-12-08, `docs/explanations/mio-inputs.pdf`):** symbols for every quantity and an 8-step scenario from the classifier and the copula; its section "Not defined yet" is open. Review of that documents session: 0 unresolved Critical/Major (candidate `4ee533c7`).
- **(A) Build plan (read-only check, two independent Opus inventories + a gap-refuting pass):** `/mnt/d/survivorship-20261201/ml-plan-20261204/copula-build-plan-20261207/plan.json` (inventories in `workflow-results.json`). Fit and holdout scoring reuse DskitChain `copula_terms` by JSON; the checks reuse `Crps`/`ThresholdWeightedCrps`. New: a rank-record writer (dskit `libs/copula.py`), a fit-and-draw task (DskitChain), one child module for join/snapshots/overshoot/checks, per-year JSONs, a daily-close registration. Needs an ADR-0331 amendment first. Compute unmeasured (arithmetic up to ~44 h single-thread for 2023): pilot one fold first.
- **(A) Documents:** `docs/explanations/README.md` is the index (the condor is the synthetic S0 example only). Current: `option-miscalibration-test.pdf` (section 15 = the yearly procedure), `itm-classifier-training.pdf`, `joint-scenarios-design.pdf` (the decided copula), `mio-inputs.pdf` (sets, symbols, inputs, the scenario). Archived 2026-12-08 as older than five days: the t copula implementation write-up of 27 November, now `docs/explanations/archive/t-copula-20261127/` (its publication map and evidence keep the pre-archive paths and hashes). Each PDF is `pdflatex` run three times on the `.tex` beside it.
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

## Where the data is

- Dataset `ml-dataset-itm v20261207`: `/home/russell/data/index_options/derived/ml-dataset-itm/v20261207/` (pin `df73b450...`); parent `v20261205b` on `/mnt/d/survivorship-20261201/ml-plan-20261204/dataset/itm-v20261205b`.
- Yearly runs (models, predictions): `/home/russell/data/index_options/runs/itm-lgbm-walkforward/v20261207/w<YEAR>/`.
- Cell tests: `/mnt/d/survivorship-20261201/ml-plan-20261204/runs/stage1-json/w<YEAR>/`.
- Removed in this wrap: listed in `/mnt/d/survivorship-20261201/ml-plan-20261204/purge-log-20261207.txt`.

## Next (in order)

1. Owner: answer the copula design's open questions (2: pre-admission history; 3: classifier probabilities on unflagged strikes, which unblocks the calibration gate; 4: validation lead). Question 1 is answered: Student t copula first, existing `julia/DskitCopulas`.
2. **Final rule DECIDED (owner 2026-12-09, memo `docs/memos/2026-12-09-itm-final-rule-decision.md`):** logit p = logit p_mkt + a·f(x), f = start-from-market LightGBM on 46 features, a_call 1.0, a_put 0.2; quarters may be lost to the market for a higher average. Next: its validation plan (freeze variant, confirm shares on 2018-2022 by year-equal mean + one-SE rule, score 2023 once vs market and recalibrated market) once disk allows. Path row text proposed in the memo, owner to approve.
3. Owner: D: is 2 GiB under its reserve after pulling the Mac's results to `/mnt/d/survivorship-20261201/ml-plan-20261204/runs/itm-lgbm-proc/w2022/mac/runs` (3.8 GB of data takes 14 GB on exFAT, 10,446 small files). Proposal: tar it into one file and remove the loose copy, then delete the Mac staging (`~/Compute/itm-w2022`, already approved). Nothing deleted yet.
4. ADR-0342 review backlog (Sonnet lens 2026-12-07, 0 Critical/Major, merged): refuse a `mask` on a text or date key; optional `mask` on the fit or state the asymmetry; check the time column's unit and that `read_bounds` cover it; optional `verify` on panel reuse and the train cut in the model sidecar; docstring for the once-per-process payload hash in `ParquetStreamRows`.
5. Copula design continues in its own session (worktree `/home/russell/wt/fable-copula-design-20261207`, branch `fable/copula-design-20261207`).
6. Deferred, unanswered: implied-volatility features proposal; vendor implied volatility recompute check; identity sources for the 33 tickers in `recon2/identity/needs-hand-entry.csv`.

## Blocked / owner decisions

- Disk: C: about 11 GiB free against a 5 GiB reserve; D: about 3 GiB above its 150 GiB reserve before the purge. Holdout 2024-25 (A0003) stays sealed.
- `host_reserve_gib` is 5 (owner, 2026-12-04); restore to 10 when C: has room.
- Alarmed batches stay excluded (never cleared), except a batch whose only alarm is date coverage and that passes on trading sessions (owner).
- `/home/russell/storage-investigation/storage_guard.py.bak-20261206-freephysical` is a leftover backup of an edit that was reverted; owner's call to delete.

## Read first

- `docs/decisioning/path.csv` (A0009, A0011, A0012, A0013); the memo above; the four documents in `docs/explanations/`
- `/mnt/d/survivorship-20261201/onboard/README.md` (new stocks)
- (B) ADR-0341; [Options edge study](research/strategy-economics/2026-12-01-options-edge.md); ADR-0336..0340

## Do not

- Request, read or decode anything dated 2024 or later; every parquet read takes a date bound at the read call.
- Re-tune the setting or the features per year, or choose a year's cells from that year's outcomes.
- Use a rank-selected stock's sessions from before its admission year (Path A0009).
- Impute, fill or interpolate a model input; clear an alarmed snapshot; overwrite a hashed file.
- Bypass storage_guard or change reserves.
- Edit Path rows or Current Work; treat a flag as a trade; build new modules where a JSON on the existing nodes will do.

## Archived 2026-12-09: documents-session note (main, 2026-12-08), merged into the reselection note

# RE-ENTRY - index_options

Updated 2026-12-08 by Claude Fable 5.2 (documents session in a cloud container: no data read, nothing run; the (A) results and (B) are carried unchanged from the 2026-12-07 note). Two workstreams share this lane: (A) option-mispricing research: cell test per scored year, ITM classifier scored 2020-2023, copula decided and a scenario defined on paper (nothing built); and (B) the options-edge build, MIO chain and efficiency corrections (other session).

## Now

- **Direction (Path A0011):** find, confirm and size option mispricing that survives costs: (1) statistical tests flag cells, (2) an ML model, (3) the MIO sizes. Stage 3 is not defined: do not anchor on it.
- **(A) Procedure locked by the owner (Path A0012, A0013):** for a scored year Y the cell test runs on bets expiring 2017-01-01 to 31 Dec of Y-1 (sell and buy separate 10% families); the frozen classifier is refitted on all rows up to that date and scored on year Y's rows of those cells.
- **(A) Cells per year (all sell side):** 2020: 2,477; 2021: 1,053; 2022: 1,680; 2023: 2,259. Recomputed independently from the per-test rows, 0 differences.
- **(A) Classifier:** LightGBM, setting `r2_60`, 9 features, both chosen on 2017-2019 only (17 + 65 tuning settings, feature selection 49 -> 9, fit check). Document: `docs/explanations/itm-classifier-training.pdf`.
- **(A) Yearly result (memo `docs/memos/2026-12-07-itm-classifier-yearly-2020-2023.md`):** log loss / AUC: 2020 0.287 / 0.71; 2021 0.319 / 0.81; 2022 0.330 / 0.84; 2023 0.174 / 0.82. Beats the constant guess every year. Puts under-predicted in 2021 and 2022 (2022: 11.3% said, 20.2% realized). Per-cell table: `docs/memos/data/2026-12-07-itm-walkforward/cells-2020-2023.csv`.
- **(A) Against the market (memo `docs/memos/2026-12-07-itm-classifier-vs-market.md`):** model vs Black-76 N(d2) at mid, paired log loss by expiry week: 2020 −0.019 (t −1.3; Brier t −3.3), 2021 +0.011 (t 0.5), 2022 +0.025 (t 2.2, market better: puts), 2023 −0.008 (t −5.0). Model wins on calls 2020-2022 and puts 2023. Market probability is risk-neutral and skew-free: approximate.
- **(A) Copula decided by the owner (Path A0014, document `joint-scenarios-design.pdf`):** Student t from `julia/DskitCopulas` on daily returns 2017..Y-1 (all of a stock's sessions, dependence only), 125-day minimum, shrinkage and nu by forward quarterly holdout, sqrt(shorter/longer) across expiries, crossing from the classifier on flagged options, depth from pooled overshoot history; checks per days-to-expiry range on 2020-2023. Nothing built or run.
- **(A) Scenario defined on paper (2026-12-08, `docs/explanations/mio-inputs.pdf`):** the document owns the symbols (every quantity is a letter; a table maps each to the words the other three documents still write). It defines a classifier scenario (one contract, in the money with probability π = f_u(ξ)), a copula scenario (one rank vector q(ω) over the flagged (stock, expiry) pairs, from the t copula with matrix R_d) and the scenario (crossing χ, position η, overshoot ζ from the pooled history Q, landing price, payoff φ), in 8 steps. The correlation is written as `julia/DskitCopulas` computes it (settings γ: fewest shared days, pseudocount, eigenvalue floor, clip bound; applied shrinkage δ⁺). What is still open is its section "Not defined yet".
- **(A) Review of the documents session (candidate `4ee533c7`, base `4a13ff97`):** four passes, each by two independent lenses (correctness; integration): rounds 1 and 2 by Claude Fable 5.2, round 3 and the check of the last delta by Opus (owner's instruction). 0 unresolved Critical or Major; every Minor resolved. Deferred Nits: whether the classifier's dataset keeps a call at z = 0 exactly is unconfirmed (the cell test does; the dataset's column statistics show 0 < |z|); "the design states the depth rule for a put only" understates it slightly (the design splits the history by put or call and writes the direction in put terms); the "Parameters and inputs" table starts with one row at the foot of page 2. Checks: `tests/docs` 4 passed, the chain document tests 67 passed; the rest of the child suite needs packages the cloud container lacks (same failures on main). The reviewer reports are in the session named by the commits' `Claude-Session` trailer.
- **(A) Build plan (read-only check, two independent Opus inventories + a gap-refuting pass):** `/mnt/d/survivorship-20261201/ml-plan-20261204/copula-build-plan-20261207/plan.json` (inventories in `workflow-results.json`). Fit and holdout scoring reuse DskitChain `copula_terms` by JSON; the checks reuse `Crps`/`ThresholdWeightedCrps`. New: a rank-record writer (dskit `libs/copula.py`), a fit-and-draw task (DskitChain), one child module for join/snapshots/overshoot/checks, per-year JSONs, a daily-close registration. Needs an ADR-0331 amendment first. Compute unmeasured (arithmetic up to ~44 h single-thread for 2023): pilot one fold first.
- **(A) Documents:** `docs/explanations/README.md` is the index (the condor is the synthetic S0 example only). Current: `option-miscalibration-test.pdf` (section 15 = the yearly procedure), `itm-classifier-training.pdf`, `joint-scenarios-design.pdf` (the decided copula), `mio-inputs.pdf` (sets, symbols, inputs, the scenario). Archived 2026-12-08 as older than five days: the t copula implementation write-up of 27 November, now `docs/explanations/archive/t-copula-20261127/` (its publication map and evidence keep the pre-archive paths and hashes). Each PDF is `pdflatex` run three times on the `.tex` beside it.
- **(B) Efficiency corrections (ADR-0341), reviewed candidate 22d7884 (GPT-6):** closed; limits unchanged (opt-in POSIX cache; custom preprocessing uncached). Options-edge build (ADR-0336..0340) and MIO chain unchanged; everything synthetic.

## JSONs used (all under `children/index_options/configs/`)

- **Cell test per year:** `stage1-cell-test-w2020.json` .. `-w2023.json`; registration `source-store-stage1-cell-test.json`. Run: `python -m dskit.pipeline run configs/stage1-cell-test-w<YEAR>.json --asof <YEAR-1>-12-31`.
- **Shared classifier inputs:** `itm-ml-args.json`; per year `itm-ml-window-2020.json` .. `-2023.json`; yearly overlay `itm-ml-walkforward-args.json`; dataset registrations `source-store-itm-dataset.json`, `source-store-itm-dataset-v20261207.json`.
- **Tuning (both rounds):** `workflow-itm-lightgbm-bayes.json` + `itm-lightgbm-bayes-template.json`; round-two points `decisions/itm-w2020/hpo2-points.json`.
- **Feature selection:** `workflow-itm-lgbm-s3a-blocks.json`, `workflow-itm-lgbm-s3b-nested.json`; order `decisions/itm-w2020/choice-order.json`.
- **Fit check and yearly fit:** `workflow-itm-lgbm-s5-s6-final.json` (steps `check`, `final`) + `itm-lightgbm-check-template.json`, `itm-lightgbm-final-template.json`.
- **Decisions:** `decisions/itm-w2020/choice-features.json` (9 features), `choice-final.json` (frozen setting), `choice-hpo.json`.
- **Yearly command:** `python -m dskit.pipeline workflow workflow-itm-lgbm-s5-s6-final.json --args itm-ml-args.json --args itm-ml-window-<YEAR>.json --args itm-ml-walkforward-args.json --args decisions/itm-w2020/choice-features.json --args decisions/itm-w2020/choice-final.json --only final`; the table-panel code it needs (ADR-0342) is on main since 2026-12-07.

## Where the data is

- Dataset `ml-dataset-itm v20261207`: `/home/russell/data/index_options/derived/ml-dataset-itm/v20261207/` (pin `df73b450...`); parent `v20261205b` on `/mnt/d/survivorship-20261201/ml-plan-20261204/dataset/itm-v20261205b`.
- Yearly runs (models, predictions): `/home/russell/data/index_options/runs/itm-lgbm-walkforward/v20261207/w<YEAR>/`.
- Cell tests: `/mnt/d/survivorship-20261201/ml-plan-20261204/runs/stage1-json/w<YEAR>/`.
- Removed in the 2026-12-07 wrap: listed in `/mnt/d/survivorship-20261201/ml-plan-20261204/purge-log-20261207.txt`.

## Next (in order)

1. Owner: confirm or correct the two readings in `mio-inputs.pdf` (the overshoot is taken per row at that row's scale; the call depth rule mirrors the put), and say whether the other three documents move to the same symbols. Before a build, also settle whether the classifier's rows keep a call at z = 0 exactly.
2. Owner: approve the copula build (ADR-0331 amendment for the rank-record writer and fit-and-draw task; the four child files) and answer the plan's questions: held-out ranks against the fold's training days or all earlier days; the 125-day rule per fold; holdout stocks (flagged only or all alive); one landing point for several strikes on one stock and expiry; rho groups (terciles or fixed); year of a snapshot near the year boundary; pair check per stock or per option; the 15 rebuilt price series with >0.5% close disagreement; shrinkage grid (proposed 0, 0.05, 0.1, 0.2, 0.3). Added by the scenario definition: the number of scenarios per session (a finite set matches a contract's probability only on average); the package settings γ; what is done when a stock or a scored pair has fewer shared days than the minimum in a fit window (the package refuses the whole fit); that several flagged strikes on one (stock, expiry) can disagree on crossing as well as on the landing point (the classifier has no monotone constraint, so a lower put can cross while a higher one does not); the conventions a run's JSON must declare (price series, rank ties, horizon count and calendar, overshoot quantile rule, coordinate order, seed). In the pilot fold, measure whether the eigenvalue floor rather than the holdout sets the applied shrinkage: the archived synthetic package benchmark applied 0.43 at 1,328 coordinates and 1,070 origins, against the declared 0.2 at 8 coordinates. Then: ADR, build test-first with two skeptic lenses, one-fold pilot, the 2020-2023 run on D:.
3. Owner: decide what follows the put shortfall of 2021-2022 (nothing is authorized).
4. ADR-0342 review backlog (Sonnet lens 2026-12-07, 0 Critical/Major, merged): refuse a `mask` on a text or date key; optional `mask` on the fit or state the asymmetry; check the time column's unit and that `read_bounds` cover it; optional `verify` on panel reuse and the train cut in the model sidecar; docstring for the once-per-process payload hash in `ParquetStreamRows`.
5. Deferred, unanswered: implied-volatility features proposal; vendor implied volatility recompute check; identity sources for the 33 tickers in `recon2/identity/needs-hand-entry.csv`.

## Blocked / owner decisions

- Path clauses that read as outdated (owner-only; reported 2026-12-08, not edited): A0004 (the 2019 warm-up fold and quarterly promotion refits, against A0013's five folds on 2017-2019 and yearly refits); A0006 (only "found on 2017-2020 and confirmed on 2021-2023 ... chance null", against A0012; the cell geometry stands); A0008 (quarterly retrains, "no recipe is locked" and the retired recipe files, against A0013); A0009 (the rule stands; its files are still the retired 166-name list and `ticker_lock.py`); A0011 (the direction stands; "finding so far" is the 2 December snapshot, and `studies/market-calibration/PREREGISTRATION.md` is not in the repository); A0003 (the windows stand; the early-stop wording is the old recipe's).
- The 28 November synthesis note had five links repointed to the archive (journal row A1844); its hash no longer matches the archived `publication-map.json`, which keeps pre-archive paths and hashes on purpose. `docs/research/mio-objective/2026-11-29-synthesis.md` line 34 still names the chain document's old path: dated history, left as it is.
- Disk (2026-12-08, carried from the previous note; not rechecked from the cloud container): C: about 8.9 GiB free against a 5 GiB reserve; D: about 18 GiB above its 150 GiB reserve. Copula outputs go to D:. Holdout 2024-25 (A0003) stays sealed.
- `host_reserve_gib` is 5 (owner, 2026-12-04); restore to 10 when C: has room.
- Alarmed batches stay excluded (never cleared), except a batch whose only alarm is date coverage and that passes on trading sessions (owner).
- `/home/russell/storage-investigation/storage_guard.py.bak-20261206-freephysical` is a leftover backup of an edit that was reverted; owner's call to delete.

## Read first

- `docs/decisioning/path.csv` (A0009, A0011, A0012, A0013, A0014); the memos above; `docs/explanations/README.md` and the four documents it lists
- `/mnt/d/survivorship-20261201/onboard/README.md` (new stocks)
- (B) ADR-0341; [Options edge study](research/strategy-economics/2026-12-01-options-edge.md); ADR-0336..0340

## Do not

- Request, read or decode anything dated 2024 or later; every parquet read takes a date bound at the read call.
- Re-tune the setting or the features per year, or choose a year's cells from that year's outcomes.
- Use a rank-selected stock's sessions from before its admission year for entry, testing or the classifier (Path A0009); the copula's dependence estimate is the one exception (A0014).
- Impute, fill or interpolate a model input; clear an alarmed snapshot; overwrite a hashed file.
- Bypass storage_guard or change reserves.
- Edit Path rows or Current Work; treat a flag as a trade; build new modules where a JSON on the existing nodes will do.
- Write a quantity as a spelled-out word in `mio-inputs`, or change a symbol there without its row in the mapping table; treat an item of its "Not defined yet" as decided; edit anything under `docs/explanations/archive/`.

## Archived 2026-12-09: note before the 2017-2021 reselection wrap
## Archived 2026-12-08: note before the documents wrap

# RE-ENTRY - index_options

Updated 2026-12-07 by Claude Opus 5.5 (copula design session, begun on Claude Fable 5.2; (B) carried unchanged from the 2026-12-05 note). Two workstreams share this lane: (A) option-mispricing research: cell test per scored year, ITM classifier scored 2020-2023, copula design decided (nothing built); and (B) the options-edge build, MIO chain and efficiency corrections (other session).

## Now

- **Direction (Path A0011):** find, confirm and size option mispricing that survives costs: (1) statistical tests flag cells, (2) an ML model, (3) the MIO sizes. Stage 3 is not defined: do not anchor on it.
- **(A) Procedure locked by the owner (Path A0012, A0013):** for a scored year Y the cell test runs on bets expiring 2017-01-01 to 31 Dec of Y-1 (sell and buy separate 10% families); the frozen classifier is refitted on all rows up to that date and scored on year Y's rows of those cells.
- **(A) Cells per year (all sell side):** 2020: 2,477; 2021: 1,053; 2022: 1,680; 2023: 2,259. Recomputed independently from the per-test rows, 0 differences.
- **(A) Classifier:** LightGBM, setting `r2_60`, 9 features, both chosen on 2017-2019 only (17 + 65 tuning settings, feature selection 49 -> 9, fit check). Document: `docs/explanations/itm-classifier-training.pdf`.
- **(A) Yearly result (memo `docs/memos/2026-12-07-itm-classifier-yearly-2020-2023.md`):** log loss / AUC: 2020 0.287 / 0.71; 2021 0.319 / 0.81; 2022 0.330 / 0.84; 2023 0.174 / 0.82. Beats the constant guess every year. Puts under-predicted in 2021 and 2022 (2022: 11.3% said, 20.2% realized). Per-cell table: `docs/memos/data/2026-12-07-itm-walkforward/cells-2020-2023.csv`.
- **(A) Against the market (memo `docs/memos/2026-12-07-itm-classifier-vs-market.md`):** model vs Black-76 N(d2) at mid, paired log loss by expiry week: 2020 −0.019 (t −1.3; Brier t −3.3), 2021 +0.011 (t 0.5), 2022 +0.025 (t 2.2, market better: puts), 2023 −0.008 (t −5.0). Model wins on calls 2020-2022 and puts 2023. Market probability is risk-neutral and skew-free: approximate.
- **(A) Copula decided by the owner (Path A0014, document `joint-scenarios-design.pdf`):** Student t from `julia/DskitCopulas` on daily returns 2017..Y-1 (all of a stock's sessions, dependence only), 125-day minimum, shrinkage and nu by forward quarterly holdout, sqrt(shorter/longer) across expiries, crossing from the classifier on flagged options, depth from pooled overshoot history; checks per days-to-expiry range on 2020-2023. Nothing built or run.
- **(A) Build plan (read-only check, two independent Opus inventories + a gap-refuting pass):** `/mnt/d/survivorship-20261201/ml-plan-20261204/copula-build-plan-20261207/plan.json` (inventories in `workflow-results.json`). Fit and holdout scoring reuse DskitChain `copula_terms` by JSON; the checks reuse `Crps`/`ThresholdWeightedCrps`. New: a rank-record writer (dskit `libs/copula.py`), a fit-and-draw task (DskitChain), one child module for join/snapshots/overshoot/checks, per-year JSONs, a daily-close registration. Needs an ADR-0331 amendment first. Compute unmeasured (arithmetic up to ~44 h single-thread for 2023): pilot one fold first.
- **(A) Documents:** `option-miscalibration-test.pdf` (section 15 = the yearly procedure), `itm-classifier-training.pdf`, `mio-inputs.pdf` (sets and inputs only), `joint-scenarios-design.pdf` (the decided copula), all in `docs/explanations/`.
- **(B) Efficiency corrections (ADR-0341), reviewed candidate 22d7884 (GPT-6):** closed; limits unchanged (opt-in POSIX cache; custom preprocessing uncached). Options-edge build (ADR-0336..0340) and MIO chain unchanged; everything synthetic.

## JSONs used (all under `children/index_options/configs/`)

- **Cell test per year:** `stage1-cell-test-w2020.json` .. `-w2023.json`; registration `source-store-stage1-cell-test.json`. Run: `python -m dskit.pipeline run configs/stage1-cell-test-w<YEAR>.json --asof <YEAR-1>-12-31`.
- **Shared classifier inputs:** `itm-ml-args.json`; per year `itm-ml-window-2020.json` .. `-2023.json`; yearly overlay `itm-ml-walkforward-args.json`; dataset registrations `source-store-itm-dataset.json`, `source-store-itm-dataset-v20261207.json`.
- **Tuning (both rounds):** `workflow-itm-lightgbm-bayes.json` + `itm-lightgbm-bayes-template.json`; round-two points `decisions/itm-w2020/hpo2-points.json`.
- **Feature selection:** `workflow-itm-lgbm-s3a-blocks.json`, `workflow-itm-lgbm-s3b-nested.json`; order `decisions/itm-w2020/choice-order.json`.
- **Fit check and yearly fit:** `workflow-itm-lgbm-s5-s6-final.json` (steps `check`, `final`) + `itm-lightgbm-check-template.json`, `itm-lightgbm-final-template.json`.
- **Decisions:** `decisions/itm-w2020/choice-features.json` (9 features), `choice-final.json` (frozen setting), `choice-hpo.json`.
- **Yearly command:** `python -m dskit.pipeline workflow workflow-itm-lgbm-s5-s6-final.json --args itm-ml-args.json --args itm-ml-window-<YEAR>.json --args itm-ml-walkforward-args.json --args decisions/itm-w2020/choice-features.json --args decisions/itm-w2020/choice-final.json --only final`; the table-panel code it needs (ADR-0342) is on main since 2026-12-07.

## Where the data is

- Dataset `ml-dataset-itm v20261207`: `/home/russell/data/index_options/derived/ml-dataset-itm/v20261207/` (pin `df73b450...`); parent `v20261205b` on `/mnt/d/survivorship-20261201/ml-plan-20261204/dataset/itm-v20261205b`.
- Yearly runs (models, predictions): `/home/russell/data/index_options/runs/itm-lgbm-walkforward/v20261207/w<YEAR>/`.
- Cell tests: `/mnt/d/survivorship-20261201/ml-plan-20261204/runs/stage1-json/w<YEAR>/`.
- Removed in this wrap: listed in `/mnt/d/survivorship-20261201/ml-plan-20261204/purge-log-20261207.txt`.

## Next (in order)

1. Owner: approve the copula build (ADR-0331 amendment for the rank-record writer and fit-and-draw task; the four child files) and answer the plan's questions: held-out ranks against the fold's training days or all earlier days; the 125-day rule per fold; holdout stocks (flagged only or all alive); one landing point for several strikes on one stock and expiry; rho groups (terciles or fixed); year of a snapshot near the year boundary; pair check per stock or per option; the 15 rebuilt price series with >0.5% close disagreement; shrinkage grid (proposed 0, 0.05, 0.1, 0.2, 0.3). Then: ADR, build test-first with two skeptic lenses, one-fold pilot, the 2020-2023 run on D:.
2. Owner: decide what follows the put shortfall of 2021-2022 (nothing is authorized).
3. ADR-0342 review backlog (Sonnet lens 2026-12-07, 0 Critical/Major, merged): refuse a `mask` on a text or date key; optional `mask` on the fit or state the asymmetry; check the time column's unit and that `read_bounds` cover it; optional `verify` on panel reuse and the train cut in the model sidecar; docstring for the once-per-process payload hash in `ParquetStreamRows`.
4. Deferred, unanswered: implied-volatility features proposal; vendor implied volatility recompute check; identity sources for the 33 tickers in `recon2/identity/needs-hand-entry.csv`.

## Blocked / owner decisions

- Disk (2026-12-08): C: about 8.9 GiB free against a 5 GiB reserve; D: about 18 GiB above its 150 GiB reserve. Copula outputs go to D:. Holdout 2024-25 (A0003) stays sealed.
- `host_reserve_gib` is 5 (owner, 2026-12-04); restore to 10 when C: has room.
- Alarmed batches stay excluded (never cleared), except a batch whose only alarm is date coverage and that passes on trading sessions (owner).
- `/home/russell/storage-investigation/storage_guard.py.bak-20261206-freephysical` is a leftover backup of an edit that was reverted; owner's call to delete.

## Read first

- `docs/decisioning/path.csv` (A0009, A0011, A0012, A0013, A0014); the memos above; the four documents in `docs/explanations/`
- `/mnt/d/survivorship-20261201/onboard/README.md` (new stocks)
- (B) ADR-0341; [Options edge study](research/strategy-economics/2026-12-01-options-edge.md); ADR-0336..0340

## Do not

- Request, read or decode anything dated 2024 or later; every parquet read takes a date bound at the read call.
- Re-tune the setting or the features per year, or choose a year's cells from that year's outcomes.
- Use a rank-selected stock's sessions from before its admission year for entry, testing or the classifier (Path A0009); the copula's dependence estimate is the one exception (A0014).
- Impute, fill or interpolate a model input; clear an alarmed snapshot; overwrite a hashed file.
- Bypass storage_guard or change reserves.
- Edit Path rows or Current Work; treat a flag as a trade; build new modules where a JSON on the existing nodes will do.

## Archived 2026-12-07: note before the copula design wrap

# RE-ENTRY - index_options

Updated 2026-12-07 by Claude Fable 5.2 ((B) carried unchanged from the 2026-12-05 note). Two workstreams share this lane: (A) option-mispricing research, now with the cell test run per scored year and the ITM classifier scored 2020-2023, and (B) the options-edge build, MIO chain and efficiency corrections (other session).

## Now

- **(A) DUBIOUS DATA, EXCLUDED (owner 2026-12-08):** APRN ARNC AYX CHK.1 COG CS CTL CZR DD NRZ REGI SLCA TELL TIF WUBA WLL.1 I are out of every ITM run, feature selection, score and cell test from 2026-12-08 on. Pass `configs/itm-ml-exclude-dubious-20261208.json`; list and reasons `/home/russell/data/index_options/derived/daily-closes/v20261208/excluded-series.csv`. Every result below dated before 2026-12-08 still includes them.
- **Direction (Path A0011):** find, confirm and size option mispricing that survives costs: (1) statistical tests flag cells, (2) an ML model, (3) the MIO sizes. Stage 3 is not defined: do not anchor on it.
- **(A) Procedure locked by the owner (Path A0012, A0013):** for a scored year Y the cell test runs on bets expiring 2017-01-01 to 31 Dec of Y-1 (sell and buy separate 10% families); the frozen classifier is refitted on all rows up to that date and scored on year Y's rows of those cells.
- **(A) Cells per year (all sell side):** 2020: 2,477; 2021: 1,053; 2022: 1,680; 2023: 2,259. Recomputed independently from the per-test rows, 0 differences.
- **(A) Classifier:** LightGBM, setting `r2_60`, 9 features, both chosen on 2017-2019 only (17 + 65 tuning settings, feature selection 49 -> 9, fit check). Document: `docs/explanations/itm-classifier-training.pdf`.
- **(A) Yearly result (memo `docs/memos/2026-12-07-itm-classifier-yearly-2020-2023.md`):** log loss / AUC: 2020 0.287 / 0.71; 2021 0.319 / 0.81; 2022 0.330 / 0.84; 2023 0.174 / 0.82. Beats the constant guess every year. Puts under-predicted in 2021 and 2022 (2022: 11.3% said, 20.2% realized). Per-cell table: `docs/memos/data/2026-12-07-itm-walkforward/cells-2020-2023.csv`.
- **(A) Against the market (memo `docs/memos/2026-12-07-itm-classifier-vs-market.md`):** model vs Black-76 N(d2) at mid, paired log loss by expiry week: 2020 −0.019 (t −1.3; Brier t −3.3), 2021 +0.011 (t 0.5), 2022 +0.025 (t 2.2, market better: puts), 2023 −0.008 (t −5.0). Model wins on calls 2020-2022 and puts 2023. Market probability is risk-neutral and skew-free: approximate.
- **(A) Documents:** `option-miscalibration-test.pdf` (section 15 = the yearly procedure), `itm-classifier-training.pdf`, `mio-inputs.pdf` (sets and inputs only), `joint-scenarios-design.pdf` (proposed copula design, nothing built), all in `docs/explanations/`.
- **(B) Efficiency corrections (ADR-0341), reviewed candidate 22d7884 (GPT-6):** closed; limits unchanged (opt-in POSIX cache; custom preprocessing uncached). Options-edge build (ADR-0336..0340) and MIO chain unchanged; everything synthetic.

## JSONs used (all under `children/index_options/configs/`)

- **Cell test per year:** `stage1-cell-test-w2020.json` .. `-w2023.json`; registration `source-store-stage1-cell-test.json`. Run: `python -m dskit.pipeline run configs/stage1-cell-test-w<YEAR>.json --asof <YEAR-1>-12-31`.
- **Shared classifier inputs:** `itm-ml-args.json`; per year `itm-ml-window-2020.json` .. `-2023.json`; yearly overlay `itm-ml-walkforward-args.json`; dataset registrations `source-store-itm-dataset.json`, `source-store-itm-dataset-v20261207.json`.
- **Tuning (both rounds):** `workflow-itm-lightgbm-bayes.json` + `itm-lightgbm-bayes-template.json`; round-two points `decisions/itm-w2020/hpo2-points.json`.
- **Feature selection:** `workflow-itm-lgbm-s3a-blocks.json`, `workflow-itm-lgbm-s3b-nested.json`; order `decisions/itm-w2020/choice-order.json`.
- **Fit check and yearly fit:** `workflow-itm-lgbm-s5-s6-final.json` (steps `check`, `final`) + `itm-lightgbm-check-template.json`, `itm-lightgbm-final-template.json`.
- **Decisions:** `decisions/itm-w2020/choice-features.json` (9 features), `choice-final.json` (frozen setting), `choice-hpo.json`.
- **Yearly command:** `python -m dskit.pipeline workflow workflow-itm-lgbm-s5-s6-final.json --args itm-ml-args.json --args itm-ml-window-<YEAR>.json --args itm-ml-walkforward-args.json --args decisions/itm-w2020/choice-features.json --args decisions/itm-w2020/choice-final.json --only final`; the table-panel code it needs (ADR-0342) is on main since 2026-12-07.

## Where the data is

- Dataset `ml-dataset-itm v20261207`: `/home/russell/data/index_options/derived/ml-dataset-itm/v20261207/` (pin `df73b450...`); parent `v20261205b` on `/mnt/d/survivorship-20261201/ml-plan-20261204/dataset/itm-v20261205b`.
- Yearly runs (models, predictions): `/home/russell/data/index_options/runs/itm-lgbm-walkforward/v20261207/w<YEAR>/`.
- Cell tests: `/mnt/d/survivorship-20261201/ml-plan-20261204/runs/stage1-json/w<YEAR>/`.
- Removed in this wrap: listed in `/mnt/d/survivorship-20261201/ml-plan-20261204/purge-log-20261207.txt`.

## Next (in order)

1. Owner: answer the copula design's open questions (2: pre-admission history; 3: classifier probabilities on unflagged strikes, which unblocks the calibration gate; 4: validation lead). Question 1 is answered: Student t copula first, existing `julia/DskitCopulas`.
2. Owner: decide what follows the put shortfall of 2021-2022 (nothing is authorized).
3. ADR-0342 review backlog (Sonnet lens 2026-12-07, 0 Critical/Major, merged): refuse a `mask` on a text or date key; optional `mask` on the fit or state the asymmetry; check the time column's unit and that `read_bounds` cover it; optional `verify` on panel reuse and the train cut in the model sidecar; docstring for the once-per-process payload hash in `ParquetStreamRows`.
4. Copula design continues in its own session (worktree `/home/russell/wt/fable-copula-design-20261207`, branch `fable/copula-design-20261207`).
5. Deferred, unanswered: implied-volatility features proposal; vendor implied volatility recompute check; identity sources for the 33 tickers in `recon2/identity/needs-hand-entry.csv`.

## Blocked / owner decisions

- Disk: C: about 11 GiB free against a 5 GiB reserve; D: about 3 GiB above its 150 GiB reserve before the purge. Holdout 2024-25 (A0003) stays sealed.
- `host_reserve_gib` is 5 (owner, 2026-12-04); restore to 10 when C: has room.
- Alarmed batches stay excluded (never cleared), except a batch whose only alarm is date coverage and that passes on trading sessions (owner).
- `/home/russell/storage-investigation/storage_guard.py.bak-20261206-freephysical` is a leftover backup of an edit that was reverted; owner's call to delete.

## Read first

- `docs/decisioning/path.csv` (A0009, A0011, A0012, A0013); the memo above; the four documents in `docs/explanations/`
- `/mnt/d/survivorship-20261201/onboard/README.md` (new stocks)
- (B) ADR-0341; [Options edge study](research/strategy-economics/2026-12-01-options-edge.md); ADR-0336..0340

## Do not

- Request, read or decode anything dated 2024 or later; every parquet read takes a date bound at the read call.
- Re-tune the setting or the features per year, or choose a year's cells from that year's outcomes.
- Use a rank-selected stock's sessions from before its admission year (Path A0009).
- Impute, fill or interpolate a model input; clear an alarmed snapshot; overwrite a hashed file.
- Bypass storage_guard or change reserves.
- Edit Path rows or Current Work; treat a flag as a trade; build new modules where a JSON on the existing nodes will do.

## Archived 2026-12-07: note before the ITM classifier wrap

# RE-ENTRY - index_options

Updated 2026-12-05 by Claude Fable 5.2 ((B) carried unchanged from the 2026-12-03 note). Two workstreams share this lane: (A) option-mispricing research, now with stage 1 (the statistical test) run on every validated stock, and (B) the options-edge build, MIO chain and their efficiency corrections (other session).

## Now

- **Direction (Path A0011, owner 2026-12-02):** find, confirm and size option mispricing that survives costs. Owner's three stages: (1) statistical tests flag miscalibrated cells, (2) an ML model, mainly for risk, (3) the MIO sizes. Stage 3 is not defined: do not anchor on it.
- **(A) Stage 1 is defined and run.** Definition, standalone: `docs/explanations/option-miscalibration-test.pdf` (section 0 = raw data to rows; section 14 = stocks and result). Cell = stock x days to expiry (8-14, 15-21, 22-35, 36-60) x distance bin (0.5 wide, 0 to 3, out of the money) x put/call: 48 per stock, each tested sell at the bid and buy at the ask, 2017-2022, weekly mark-to-market standard error, block bootstrap, one Benjamini-Hochberg 10% family over all stocks.
- **(A) Result (research note A1668):** 614 securities, 24,996 cells, 49,992 tests; 1,960 flagged (1,959 sell, 1 buy) in 428 securities; 1,748 at 5%; 80% of flags with 2023 bets keep their sign. 48% of flagged sell cells never had a losing expiry: a flag is not a trade.
- **(A) Stocks:** 750 securities passed validation; 727 have rows from their admission year (Path A0009); 614 have a testable cell. Out by the owner's decision: 56 incomplete coverage, 33 unsettled identity. Lists and results: `/mnt/d/survivorship-20261201/test-results-20261204/` (`*-admitted.csv`; files without that suffix are superseded).
- **(A) Standard procedure for new stocks:** `/mnt/d/survivorship-20261201/onboard/` (`README.md`; `onboard.sh PULL select|pull|validate|list|test-inputs`, then `test.sh`). It is the third pull's scripts with one config per pull. Automatic: batch alarms, identity, prices, coverage on trading sessions, audit, admission years, and a distribution check (nulls, interpolated rows, stale or free-money quotes refuse a stock; volatility outside 3-500% is reported, owner 2026-12-05). When stocks are added, everything is re-run together (owner).
- **(A) ML stage:** planned in another session (brief `/mnt/d/survivorship-20261201/ml-plan-20261204/BRIEF.md`); it has the tested-stock list.
- **(B) Efficiency corrections (ADR-0341), reviewed candidate 22d7884 (GPT-6):** two fresh Terra lenses with zero findings; stable sparse Berkowitz updates, captured cache operations, full-batch prediction restores the original arithmetic. Julia suites reported green on 1.13.4 (3,174 assertions); not rerun here.
- **(B) Limits:** opt-in POSIX cache; custom preprocessing uncached; Python 3.11/MPS and power-loss untested; tiny cache hits slower. Options-edge build (ADR-0336..0340) and MIO chain unchanged; everything synthetic.

## Next (in order)

1. Run `onboard/test.sh` once end to end (measured: about 1h20 for the test step) when C: is back above its reserve. It should give the 1,960 result except for SHEL, which enters from 2018 by the company rule.
2. ML stage (owner, other session): target, feature selection, then architecture.
3. Owner: restore `host_reserve_gib` to 10 (now 5, owner 2026-12-04) once C: has room; the WSL disk file needs compaction to give space back.
4. Deferred: Amendment 6 rewrite around the design; vendor implied volatility recompute check; whole-life coverage on the 200 securities examined first; identity sources for the 33 tickers in `recon2/identity/needs-hand-entry.csv`.
5. (B) Efficiency correction closed. Measure further benefit only on a separately approved workload.

## Blocked / owner decisions

- C: 3.5 GiB free against a 5 GiB reserve on 2026-12-05: the storage guard refuses every guarded job until space is freed. Holdout 2024-25 (A0003) stays sealed.
- The larger intake-framework proposal (branch `opus/stock-onboarding-20261204`, ADR-0342 PROPOSED, never merged) was deleted on 2026-12-05 at the owner's word; the standardized scripts in `onboard/` replace it. Per-expiry bets and weekly sums of the run: `test-results-20261204/{bets,weekly}-admitted.parquet`.
- Alarmed batches stay excluded (never cleared). The one exception, by the owner: a batch whose only alarm is date coverage and that passes on trading sessions.
- Recorders `pmquant-poly-updown-wss` and `crypto-polymarket-recorder` are stopped but still enabled; owner's call.

## Read first

- `docs/decisioning/path.csv`; the test document; research note `docs/research/volatility-zoo/2026-12-05-pooled-cell-test.md`
- `/mnt/d/survivorship-20261201/onboard/README.md`
- (B) ADR-0341 (reviewed candidate 22d7884); [Options edge study](research/strategy-economics/2026-12-01-options-edge.md); ADR-0336..0340

## Do not

- Request, read or decode anything dated 2024 or later; every parquet read takes a date bound at the read call (row groups straddle 2024).
- Use a rank-selected stock's sessions from before its admission year (Path A0009).
- Impute, fill, interpolate a volatility, or clear an alarmed snapshot; overwrite a hashed file.
- Bypass storage_guard or change reserves; put data, TMPDIR or scratch on the WSL disk.
- Edit Path rows or Current Work; treat a flag as a trade.

## Archived 2026-12-05: note before the pooled cell test wrap

# RE-ENTRY - index_options

Updated 2026-12-03 by Claude Opus 5.5 (merged with GPT-6's same-day (B) note). Two workstreams share this lane: (A) option-mispricing research (zoo, pre-registered mispricing battery, now the untouched name sets and the test design) and (B) the options-edge build, MIO chain and their efficiency corrections (other session).

## Now

- **Direction (Path A0011, owner 2026-12-02):** find, confirm and size option mispricing that survives costs, pre-registered, inside the A0003 windows.
- **(A) Test design (owner, 2026-12-03; decisions, not results):** three stages (statistical tests find the strategy; tail-only ML model for risk; MIO sizes). Single options, per-cell decisions, first flag at mid and final check at the traded price, buy and sell both open, no ATM IV interpolation (no strike in band = row dropped), vendor IV subject to a recompute check.
- **(A) Untouched check sets** (`/mnt/d/survivorship-20261201/`): next-100 96 of 100 kept; recon (top 250 single stocks by a later December's volume, 2017-2022) 306 of 355 roots, admission years recorded. Re-pull of 36 alarmed windows: 35 alarmed again with identical content; only RHT came back clean, so recon is now 307 kept (lists v2 in `gap-repair-20261203/lists/`). Post hoc coverage addendum flags 4 next-100 and 52 recon names (kept, not dropped): 92 and 255 are kept and complete.
- **(A) Not untouched:** AVGO, BIDU, PANW, PYPL, UAL (next-100) and NOW (recon) already have original-32 T6 results. Untouched lists: `review-fixes-20261203/out/*-final-kept-untouched-v3.csv` (91 and 306).
- **(A) Clean rerun** (191 names, `clean-rerun-20261203/`): no sign change and no lost confirmation in five combos. Dead-name support falls from 16 to 5 confirmed cells once CHK and WLL are split at bankruptcy. Excluding bad-quote days moves the 63-name edge from 0.068 to 0.089% of spot.
- **(A) Earlier result unchanged:** selling far-OTM wings held to expiry at the bid is the one after-cost edge, but it is short-tail (COVID took back 42-60%). The zoo shows no volatility skill.
- **(A) Notes:** `docs/research/volatility-zoo/2026-12-03-next100-recon-validation.md` and `2026-12-03-clean-rerun.md` (A1666-A1667); earlier notes A1656-A1665.
- **(B) Efficiency corrections (ADR-0341), reviewed candidate 22d7884 (GPT-6):** two fresh Terra lenses with zero findings; stable sparse Berkowitz updates, captured cache operations, full-batch prediction restores the original arithmetic. ADR-0341 reports the Julia suites green on 1.13.4 (3,174 assertions); not rerun here.
- **(B) Limits:** opt-in POSIX cache; custom preprocessing uncached; Python 3.11/MPS and power-loss untested; tiny cache hits slower (2.726 vs 0.750 ms). Options-edge build (ADR-0336..0340) and MIO chain unchanged; everything synthetic.

## Next (in order)

1. Owner decides the open test items: standard errors and the multiple-testing rule (a research agent proposed empirical-Bayes shrinkage, all expiries with dependence-robust errors, full history including 2020 as primary, then 2021-2023 confirmation with FDR). Then rewrite Amendment 6 around the design; the draft and its v2 are not filed.
2. Owner decides on the six studied names (drop them, or report the result with and without them) and on the holiday-counting alarm (8 of 21 windows pass on sessions; snapshots stay excluded until then).
3. Run a targeted V6 audit on RHT before it counts as kept. Query NBR1/NBR2 (NBR 2021-06..11 is not verified). Explain the ESSC 2022-07..10 gap.
4. Collect and record the 2016 chain, dividends/SOFR and feature re-audit results (`y2016/out/` exists; nothing recorded yet). Then restore `host_reserve_gib` to 10 (owner).
5. (B) Efficiency correction closed. Measure further benefit only on a separately approved workload; register/admit persistent caches and refresh source pins before a real study.
6. Signed order flow pilot (ADR draft from wf_1cc796b7-3f2), sizing study and option momentum: later, after the design is set.

## Blocked / owner decisions

- 35 re-alarmed holes stay excluded (an alarmed snapshot is never cleared). Identical re-pulls show the pull is deterministic, not that Theta lacks the data.
- C: about 16 GiB free; `host_reserve_gib` is still 6 (owner lowered it for the 2016 pulls). Holdout 2024-25 (A0003) stays sealed.
- Deferred Minor findings (research note A1666): 2022-10-21 route asymmetry (14 dead-route names lose 2022-09-09..16), Yahoo-route ST vs chain spot (at most 0.95%), RHT post hoc reversal, 217 hand identity calls on model knowledge (DVMT not mapped to DELL), DD/SE own_from.
- Recorders `pmquant-poly-updown-wss` and `crypto-polymarket-recorder` are stopped but still enabled; owner's call.

## Read first

- `docs/decisioning/path.csv`; the two 2026-12-03 research notes; the pre-registration `/mnt/d/volatility-zoo-wf-20261130/studies/market-calibration/PREREGISTRATION.md`
- `/mnt/d/survivorship-20261201/review-fixes-20261203/CORRECTIONS.md`, `gap-repair-20261203/README.md`, `clean-rerun-20261203/AMENDMENT-6-DRAFT-v2.md`
- (B) ADR-0341 (reviewed candidate 22d7884); [Options edge study](research/strategy-economics/2026-12-01-options-edge.md); ADR-0336..0340

## Do not

- Request, read or decode anything dated 2024 or later; every parquet read takes a date bound at the read call (row groups straddle 2024).
- Compute T6, edge or any study result on next-100 or recon names before the owner settles the design.
- Impute, fill, or clear an alarmed snapshot; overwrite a hashed file (write versioned files beside it).
- Bypass storage_guard or change reserves; put data, TMPDIR or scratch on the WSL disk.
- Edit Path rows or Current Work; treat synthetic fixture timings as solver/HPO speed or as evidence of profit.

## Archived 2026-12-03: combined note before the next-100/recon wrap
## 2026-12-03 — preceding efficiency handoff

# RE-ENTRY - index_options

Updated 2026-12-02 (late) by GPT-6; research status carried forward from the evening note. Two workstreams share this lane: (A) option-mispricing research (walk-forward zoo, then pre-registered mispricing battery; Path updated by the owner) and (B) the options-edge build, MIO chain and their performance pass (other session, carried over; full note archived 2026-12-02).

## Now

- **Direction (Path A0011, owner 2026-12-02):** find, confirm and size option mispricing that survives costs, pre-registered, inside the A0003 windows. Path rows A0001-A0009 reworded, A0010 (MIO test plan) retired.
- **(A) Walk-forward zoo:** 33 cells on 2020-2023, listed-strike Brier vs market°; best about +0.56%, none passes A0007; the edge is a bullish skew lean, no direction-free volatility skill. HPO not run. Configs `configs/volatility-zoo-walkforward/`; outputs `/mnt/d/volatility-zoo-wf-20261130/`.
- **(A) Mispricing result** (pre-registration `/mnt/d/volatility-zoo-wf-20261130/studies/market-calibration/PREREGISTRATION.md`, Amendments 1-4): far out-of-the-money wings are overpriced broadly; selling them held to expiry at the bid earns after costs out of sample on the original 32, 63 rule-chosen names, recovered dead names, 72 high-trait and 25 large-cap names (+0.06 to +0.24% of spot per option). Short-tail: the COVID window took back 42-60% of the gains; takeovers hurt the call side. Traits (high IV, wide spread, low price) raise overpricing at mid only.
- **(A) Not tradeable after costs:** delta-hedged volatility premium, surface rich/cheap, weekend effect, five cross-sectional predictors, earnings.
- **(A) Notes:** `docs/research/volatility-zoo/2026-12-01-*`, `2026-12-02-*` (ledger A1656-A1665). Validated data on D: `/mnt/d/survivorship-20261201/` (100 names by Dec-2016 option volume; `next94/` characteristic names; dead names via Alpaca).
- **(A) Code:** evaluator speed fixes in `dskit/pipeline/libs/cdf_metrics.py` (Berkowitz and R1 jackknives vectorised, same values; Opus-reviewed, zero Critical/Major).
- **(B) Efficiency follow-up (ADR-0341), candidate `b6731dd4`:** cached lag moments/prepared arrays, bounded copula factors/prediction batches, and exact MIO shortcuts. Both fresh final skeptic lenses passed: zero Critical, Major, Minor or Nit findings.
- **(B) Validation:** 1,668 Python checks passed, two optional NeuralForecast checks skipped; 3,174 Julia assertions passed on Julia 1.13.4. Synthetic fixture speedups: statistics 35.6x, verified cache hits 3.21x, greedy positive book 45.8x. GPU memory fell 64x, while large-call latency rose 7.3 to 41.6 ms at batch512.
- **(B) Cache:** opt-in POSIX path; actual loaded code/dependencies, input snapshots, atomic publication and schema checks. Custom private preprocessing stays uncached. Frozen configs/source pins and the research methods remain unchanged.

- **(A) Data jobs running (started 2026-12-02 ~19:30 UTC, owner-approved, D: only):** an Opus agent pulls and validates 2016 option chains (Options Standard starts 2016; 2012-2015 unavailable) for the 191 names into `/mnt/d/survivorship-20261201/y2016/`, plus dividends and SOFR 2016-2023; 2016 carries survivor bias (names chosen by Dec-2016 volume). A second Opus agent re-audits the existing feature columns read-only. Neither result is recorded yet.
- **(A) Fable review of the evidence plan (2026-12-02):** before more pulls, test the rule in real time on 2017-2023 (trailing-window choice, deaths and COVID in, scored on margin); the holdout needs 2024-25 chains for 159 of 191 names first; fill pilot (trade_quote) before older history; dividends/SOFR do not touch T6. Amendment 5 required before any of it is analysed. Owner: holdout not yet; focus on data acquisition and clean features.

## Next (in order)

1. Collect the two agents' results; validate, record with `python -m dskit.journal research`; then restore `host_reserve_gib` to 10 (backup `storage-policy.json.before-owner-reserve6-20261202`). Then about 100 new names by a fixed point-in-time rule (owner asked, if helpful), same validation.
2. (B) Measure inference batch sizing on the next separately approved workload. Register/admit any persistent cache and refresh approved source pins before a real study.
3. Small Theta pulls: dividends and SOFR (fix the T1 dividend artifact and the approximate rates); (B) also wants dividend declaration dates.
4. Signed option order flow (Theta `option/history/trade_quote`): ADR draft and two reviews from workflow run wf_1cc796b7-3f2 (owner pre-approved); enter in the decision log, then pilot.
5. Sizing study for the sell-wing trade (crash hedge, takeover screen) if the holdout holds; option momentum and sorts on the 191 validated names.
6. (B) Owner's economic protocol for study card 1; synthetic boundary-table writer for the ADR-0338 configs; MIO chain on real inputs only after the owner names the window. Zoo HPO is parked, not pending.

## Blocked / owner decisions

- C: latest guard measured 13.7 GiB free (prior note: 7.6 GiB). The owner's 6 GiB reserve override is for the ongoing pulls only. Existing compaction decisions remain with the owner. Holdout (A0003) stays sealed.
- Theta stock tier is FREE (no stock history); dead tickers use the option chain's underlying cross-checked against Alpaca.
- (B) Infeasible size scaling and risk-increasing greedy candidates retain the exact existing searches. Dividend vendor, point-in-time index weights and unbuilt items still need their own approvals; see the archived performance-pass note.
- Recorders `pmquant-poly-updown-wss` and `crypto-polymarket-recorder` stopped 2026-12-02 but still enabled, so they restart at the next WSL boot; owner's call.

## Read first

- `docs/decisioning/path.csv` (2026-12-02); the pre-registration and research notes above
- `/mnt/d/survivorship-20261201/RESUME-AFTER-COMPACTION.md` (pull layout, drivers, validation steps)
- (B) Review and benchmark evidence: commits `132a2c7d`, `b6731dd4` and ADR-0341; final reports retained in the closure commit.
- (B) [Options edge study](research/strategy-economics/2026-12-01-options-edge.md); ADR-0336..0340 in `docs/architecture/decision-log.md`

## Do not

- Read anything dated 2024 or later, sealed data, or the locked quarterly forecasts before the owner opens the holdout; 2026 sealed forever.
- Impute a model input; clear an alarmed snapshot; use new data before the fifth-panel validation.
- Bypass storage_guard; change reserves without the owner's explicit approval.
- Edit Path rows, Current Work or the ticker universe without the owner's explicit approval of the exact text.
- Treat synthetic fixture timings as end-to-end HPO/solver speed or as evidence of profit; bypass source pins for an unchanged frozen config.
- Post a dividend already inside a ledger hedge's P&L as an account dividend line (double count).

## Archived 2026-12-02 by GPT-6 — efficiency follow-up

# RE-ENTRY - index_options

Updated 2026-12-02 (evening) by Claude Opus 5.5. Two workstreams share this lane: (A) option-mispricing research (walk-forward zoo, then pre-registered mispricing battery; Path updated by the owner) and (B) the options-edge build, MIO chain and their performance pass (other session, carried over; full note archived 2026-12-02).

## Now

- **Direction (Path A0011, owner 2026-12-02):** find, confirm and size option mispricing that survives costs, pre-registered, inside the A0003 windows. Path rows A0001-A0009 reworded, A0010 (MIO test plan) retired.
- **(A) Walk-forward zoo:** 33 cells on 2020-2023, listed-strike Brier vs market°; best about +0.56%, none passes A0007; the edge is a bullish skew lean, no direction-free volatility skill. HPO not run. Configs `configs/volatility-zoo-walkforward/`; outputs `/mnt/d/volatility-zoo-wf-20261130/`.
- **(A) Mispricing result** (pre-registration `/mnt/d/volatility-zoo-wf-20261130/studies/market-calibration/PREREGISTRATION.md`, Amendments 1-4): far out-of-the-money wings are overpriced broadly; selling them held to expiry at the bid earns after costs out of sample on the original 32, 63 rule-chosen names, recovered dead names, 72 high-trait and 25 large-cap names (+0.06 to +0.24% of spot per option). Short-tail: the COVID window took back 42-60% of the gains; takeovers hurt the call side. Traits (high IV, wide spread, low price) raise overpricing at mid only.
- **(A) Not tradeable after costs:** delta-hedged volatility premium, surface rich/cheap, weekend effect, five cross-sectional predictors, earnings.
- **(A) Notes:** `docs/research/volatility-zoo/2026-12-01-*`, `2026-12-02-*` (ledger A1656-A1665). Validated data on D: `/mnt/d/survivorship-20261201/` (100 names by Dec-2016 option volume; `next94/` characteristic names; dead names via Alpaca).
- **(A) Code:** evaluator speed fixes in `dskit/pipeline/libs/cdf_metrics.py` (Berkowitz and R1 jackknives vectorised, same values; Opus-reviewed, zero Critical/Major).
- **(B) Performance pass merged:** Python hot paths measured faster with equal outputs (Sonnet lenses, zero Critical/Major). **Julia changes (`baaf72fb`, `44efdce9`) were never run.** Options-edge build (ADR-0336..0340), MIO chain (ADR-0333/0334 addendum 1) unchanged; everything synthetic.

- **(A) Data jobs running (started 2026-12-02 ~19:30 UTC, owner-approved, D: only):** an Opus agent pulls and validates 2016 option chains (Options Standard starts 2016; 2012-2015 unavailable) for the 191 names into `/mnt/d/survivorship-20261201/y2016/`, plus dividends and SOFR 2016-2023; 2016 carries survivor bias (names chosen by Dec-2016 volume). A second Opus agent re-audits the existing feature columns read-only. Neither result is recorded yet.
- **(A) Fable review of the evidence plan (2026-12-02):** before more pulls, test the rule in real time on 2017-2023 (trailing-window choice, deaths and COVID in, scored on margin); the holdout needs 2024-25 chains for 159 of 191 names first; fill pilot (trade_quote) before older history; dividends/SOFR do not touch T6. Amendment 5 required before any of it is analysed. Owner: holdout not yet; focus on data acquisition and clean features.

## Next (in order)

1. Collect the two agents' results; validate, record with `python -m dskit.journal research`; then restore `host_reserve_gib` to 10 (backup `storage-policy.json.before-owner-reserve6-20261202`). Then about 100 new names by a fixed point-in-time rule (owner asked, if helpful), same validation.
2. (B) Run the Julia suites (DskitJuMP, DskitCopulas, DskitChain, MioChain) on Julia 1.13.4; revert the two Julia commits if they cannot be made green.
3. Small Theta pulls: dividends and SOFR (fix the T1 dividend artifact and the approximate rates); (B) also wants dividend declaration dates.
4. Signed option order flow (Theta `option/history/trade_quote`): ADR draft and two reviews from workflow run wf_1cc796b7-3f2 (owner pre-approved); enter in the decision log, then pilot.
5. Sizing study for the sell-wing trade (crash hedge, takeover screen) if the holdout holds; option momentum and sorts on the 191 validated names.
6. (B) Owner's economic protocol for study card 1; synthetic boundary-table writer for the ADR-0338 configs; MIO chain on real inputs only after the owner names the window. Zoo HPO is parked, not pending.

## Blocked / owner decisions

- C: 7.6 GiB free; reserve lowered by the owner to 6 GiB for the running pulls only. Compact WSL at the PC (`D:\wsl-compact\orchestrate.ps1`, UAC) to restore headroom. Holdout (A0003) stays sealed (owner: not yet).
- Theta stock tier is FREE (no stock history); dead tickers use the option chain's underlying cross-checked against Alpaca.
- (B) Deferred Julia and Python performance items, dividend vendor, point-in-time index weights, unbuilt items needing approval: see the archived performance-pass note.
- Recorders `pmquant-poly-updown-wss` and `crypto-polymarket-recorder` stopped 2026-12-02 but still enabled, so they restart at the next WSL boot; owner's call.

## Read first

- `docs/decisioning/path.csv` (2026-12-02); the pre-registration and research notes above
- `/mnt/d/survivorship-20261201/RESUME-AFTER-COMPACTION.md` (pull layout, drivers, validation steps)
- (B) [Options edge study](research/strategy-economics/2026-12-01-options-edge.md); ADR-0336..0340 in `docs/architecture/decision-log.md`

## Do not

- Read anything dated 2024 or later, sealed data, or the locked quarterly forecasts before the owner opens the holdout; 2026 sealed forever.
- Impute a model input; clear an alarmed snapshot; use new data before the fifth-panel validation.
- Bypass storage_guard; change reserves without the owner's explicit approval.
- Edit Path rows, Current Work or the ticker universe without the owner's explicit approval of the exact text.
- Rely on the Julia performance changes before their suites run; treat synthetic runs as evidence of profit.
- Post a dividend already inside a ledger hedge's P&L as an account dividend line (double count).

## Archived 2026-12-02 (evening): combined note before the 2016/dividends/SOFR pulls

# RE-ENTRY - index_options

Updated 2026-12-02 by Claude Opus 5.5. Two workstreams share this lane: (A) option-mispricing research (walk-forward zoo, then pre-registered mispricing battery; Path updated by the owner) and (B) the options-edge build, MIO chain and their performance pass (other session, carried over; full note archived 2026-12-02).

## Now

- **Direction (Path A0011, owner 2026-12-02):** find, confirm and size option mispricing that survives costs, pre-registered, inside the A0003 windows. Path rows A0001-A0009 reworded, A0010 (MIO test plan) retired.
- **(A) Walk-forward zoo:** 33 cells on 2020-2023, listed-strike Brier vs market°; best about +0.56%, none passes A0007; the edge is a bullish skew lean, no direction-free volatility skill. HPO not run. Configs `configs/volatility-zoo-walkforward/`; outputs `/mnt/d/volatility-zoo-wf-20261130/`.
- **(A) Mispricing result** (pre-registration `/mnt/d/volatility-zoo-wf-20261130/studies/market-calibration/PREREGISTRATION.md`, Amendments 1-4): far out-of-the-money wings are overpriced broadly; selling them held to expiry at the bid earns after costs out of sample on the original 32, 63 rule-chosen names, recovered dead names, 72 high-trait and 25 large-cap names (+0.06 to +0.24% of spot per option). Short-tail: the COVID window took back 42-60% of the gains; takeovers hurt the call side. Traits (high IV, wide spread, low price) raise overpricing at mid only.
- **(A) Not tradeable after costs:** delta-hedged volatility premium, surface rich/cheap, weekend effect, five cross-sectional predictors, earnings.
- **(A) Notes:** `docs/research/volatility-zoo/2026-12-01-*`, `2026-12-02-*` (ledger A1656-A1665). Validated data on D: `/mnt/d/survivorship-20261201/` (100 names by Dec-2016 option volume; `next94/` characteristic names; dead names via Alpaca).
- **(A) Code:** evaluator speed fixes in `dskit/pipeline/libs/cdf_metrics.py` (Berkowitz and R1 jackknives vectorised, same values; Opus-reviewed, zero Critical/Major).
- **(B) Performance pass merged:** Python hot paths measured faster with equal outputs (Sonnet lenses, zero Critical/Major). **Julia changes (`baaf72fb`, `44efdce9`) were never run.** Options-edge build (ADR-0336..0340), MIO chain (ADR-0333/0334 addendum 1) unchanged; everything synthetic.

## Next (in order)

1. Owner: open the sealed 2024-2025 holdout once for the sell-wing finding (A0003), or not yet.
2. (B) Run the Julia suites (DskitJuMP, DskitCopulas, DskitChain, MioChain) on Julia 1.13.4; revert the two Julia commits if they cannot be made green.
3. Small Theta pulls: dividends and SOFR (fix the T1 dividend artifact and the approximate rates); (B) also wants dividend declaration dates.
4. Signed option order flow (Theta `option/history/trade_quote`): ADR draft and two reviews from workflow run wf_1cc796b7-3f2 (owner pre-approved); enter in the decision log, then pilot.
5. Sizing study for the sell-wing trade (crash hedge, takeover screen) if the holdout holds; option momentum and sorts on the 191 validated names.
6. (B) Owner's economic protocol for study card 1; synthetic boundary-table writer for the ADR-0338 configs; MIO chain on real inputs only after the owner names the window. Zoo HPO is parked, not pending.

## Blocked / owner decisions

- C: below its 10 GiB reserve (9.4 GiB, 2026-12-02): the guard refuses new jobs until the WSL disk is compacted (`D:\wsl-compact\orchestrate.ps1`, owner at the PC for UAC).
- Theta stock tier is FREE (no stock history); dead tickers use the option chain's underlying cross-checked against Alpaca.
- (B) Deferred Julia and Python performance items, dividend vendor, point-in-time index weights, unbuilt items needing approval: see the archived performance-pass note.
- Recorders `pmquant-poly-updown-wss` and `crypto-polymarket-recorder` run at boot (the latter crash-loops); owner's call.

## Read first

- `docs/decisioning/path.csv` (2026-12-02); the pre-registration and research notes above
- `/mnt/d/survivorship-20261201/RESUME-AFTER-COMPACTION.md` (pull layout, drivers, validation steps)
- (B) [Options edge study](research/strategy-economics/2026-12-01-options-edge.md); ADR-0336..0340 in `docs/architecture/decision-log.md`

## Do not

- Read anything dated 2024 or later, sealed data, or the locked quarterly forecasts before the owner opens the holdout; 2026 sealed forever.
- Impute a model input; clear an alarmed snapshot; use new data before the fifth-panel validation.
- Bypass storage_guard; change reserves without the owner's explicit approval.
- Edit Path rows, Current Work or the ticker universe without the owner's explicit approval of the exact text.
- Rely on the Julia performance changes before their suites run; treat synthetic runs as evidence of profit.
- Post a dividend already inside a ledger hedge's P&L as an account dividend line (double count).

## Archived 2026-12-02: performance-pass note (options-edge build, MIO chain), merged into the combined note

# RE-ENTRY - index_options

Updated 2026-12-02 by Claude Fable 5.2 (performance pass over the options-edge Python and the MIO Julia chain: audited by Fable, built by Claude Opus 5.5, reviewed and fixed by Claude Sonnet 5.5). The options-edge, MIO chain and zoo state below is carried over unchanged.

## Now

- **Performance pass, merged. Python measured; Julia NEVER RUN.** Behavior-preserving: outputs, refusals and their order equal base `fe030b93`. Two Sonnet lenses per side, zero Critical/Major; every Minor fixed.
  - Python (`82556b7f`, fixes `e537701e`): `HedgePolicyComparison` reads its intake once for all arms (1.73 s to 0.55 s); `DividendSchedule` validates the calendar once (0.72 s to 0.017 s at 212 names x 756 sessions); `DailyStockHedge` re-sums gross only after a fill, one cost model, forward settlement walk, set intake (5.28 s to 1.71 s at 756 x 212); `SynthSmileChain` hoists per-record work and uses the new `VolIndexSmileQuotes.quote_pair` (0.73 s to 0.58 s). The charge-window slice has one owner, `contracts._charge_index`/`_charge_slice` (nodes and mio_greeks call it). Timings are this container's, synthetic inputs.
  - Python evidence: several thousand base-versus-new differential runs equal; 48 mutants, every behavior-changing one killed; the `DailyStockHedge` sha256 pin reproduces on base. Touched test files, docs and purity gates: 948 passed, 6 skipped. Full suites: no new failures versus base (base failures are missing scipy, pyomo, exchange_calendars and owner-machine paths).
  - Julia (`baaf72fb`, fixes `44efdce9`), written without a runtime: `scenario_outcome` split into `scenario_inputs`/`units_wealth`/`wealth_cvar` with `scenario_cvar` for greedy and `scale_to_cvar` (no logs per candidate); one Cholesky per observed pattern in `_origin_terms`; `contract_matrix` typed kernel `contract_row!`; `rows_by_session` groups book rows once; `mixture_quantile` bounds without allocation. New equivalence tests are in the four Julia test files.
- **Options-edge build (ADR-0336..0340), MIO chain (ADR-0333/0334 addendum 1), volatility zoo (ADR-0335):** unchanged; everything synthetic; zoo HPO halted.

## Next (in order)

1. **Run the Julia suites** (DskitJuMP, DskitCopulas, DskitChain, MioChain) on a machine with Julia 1.13.4. Until they pass, treat the Julia changes as unverified; revert `baaf72fb` and `44efdce9` if they cannot be made green.
2. Time the Julia changes there. Greedy is only a constant factor faster: the O(N)-per-candidate incremental wealth update was left out because it is not bit-identical and could flip a near-tie. Owner decides whether to accept that.
3. Owner: the economic protocol for study card 1, then survival accounting on real quotes.
4. A writer for synthetic boundary tables so the ADR-0338 ablation and placebo configs run end to end.
5. Resume zoo HPO as archived (`docs/archive/re-entry/index_options.md`, entry "replaced by the MIO Julia chain wrap", Next 1-3).
6. MIO chain on real inputs only after the owner names the window and stage C's standing.

## Blocked / owner decisions

- Deferred Julia performance items (audit only, not built): `ChainEnv` function barriers and `centre!` re-bucketing, checkpoint and index rewrite per cutoff, search rounds re-fixing every variable, `binding_row` reads, model `update!` and warm starts for the scenario programs, threading.
- Deferred Python items: per (order, day) implied-vol cache across hedged arms; `FundedOptionAccount.remaining`/`admit` list scans; `SynthSmileChain` per-call validation (the remaining cost, kept because it owns the refusals).
- Dividend declaration dates: synthetic or assumed until the owner names a vendor (ADR-0336 question a).
- Dispersion: point-in-time index weights are not onboarded (ADR-0265 B6); screen is synthetic only.
- Not built (need approval): forecast-panel dividend flags, rate/dividend terms in the Julia chain, robust Julia arm, broker margin, simulated assignment.
- Carried over: two recorders enabled at boot (owner's word to stop); zoo source pins skip; load-sensitive `test_uncertainty_set` end-to-end.

## Read first

- [Options edge study](research/strategy-economics/2026-12-01-options-edge.md)
- ADR-0336 to ADR-0340 (with amendments) at the end of `docs/architecture/decision-log.md`
- [Locked Path](decisioning/path.csv)
- `dskit/pipeline/README.md` "What ships"; `julia/DskitChain/README.md`

## Do not

- Rely on the Julia performance changes before their suites have run.
- Read anything dated 2024 or later, sealed data, or the locked quarterly forecasts and their scores. Impute a model input.
- Tune or rank on twCRPS. Use profit, prices or costs to select a forecast (A0002).
- Treat any synthetic run here as evidence of profit, or run these studies on real data before the owner's economic protocol.
- Post a dividend already inside a ledger hedge's P&L as an account dividend line (double count).
- Edit a Path row, the locked ticker list or Current Work; hand-edit generated LaTeX/Julia or decisioning READMEs.

## Archived 2026-12-02: replaced by the performance pass wrap (Python and Julia hot paths)

# RE-ENTRY - index_options

Updated 2026-12-02 by Claude Opus 5.5 (options-edge build: ADR-0336..0340 designed by Claude Fable 5.2, built by Opus, reviewed and fixed by Sonnet, merged to main). The MIO chain and volatility-zoo state below is carried over unchanged.

## Now

- **Options-edge build, merged, synthetic only.** From the [options edge study](research/strategy-economics/2026-12-01-options-edge.md). Each ADR passed two Sonnet skeptic lenses; every deferred Minor/Nit was then fixed and re-reviewed; the integrated branch passed two more lenses plus a final delta review: zero open Critical/Major.
  - ADR-0336 dividends: `dskit/pipeline/dividends.py` (DividendEvent, DividendSchedule with point-in-time `known_at`, discrete-dividend forward); `FundedOptionAccount` cash interest, premium/exercise settlement lags, dated lines, daily reconciliation; `contracts.american_call_dividend`/`dividends_paid` read the schedule (`session_dividends`).
  - ADR-0337 survival accounting: per-trade `execution_cost_usd`; six-part `ImplementationAttribution` (premium, payout, fees, execution, financing, hedge); `control_arms.ControlArms` (cash, fixed, CVaR-matched, capital-matched). Run A1622.
  - ADR-0338 Julia arms (cash, equal-risk, greedy, e_cvar, e_cvar_scaled) on one profit matrix, `scale_to_cvar`, pricing-law placebo (both clauses allow z standard errors). Configs are launcher templates; no end-to-end run.
  - ADR-0339 `band_delta` hedge, full stock-hedge costs (one owner `StaticDeltaHedge.one_way_trade_cost`), `SynthGbmPaths`/`SynthSmileChain`, `HedgePolicyComparison`. Run A1621.
  - ADR-0340 `dispersion.ImpliedCorrelation` (H6 delegates) and `DispersionCostBreakEven`. Run A1620.
- **Checks at merge:** see the merge commit message on main (core, child and Julia suites versus origin/main a50c720a; no new failures). This container lacks scipy, pyomo and exchange_calendars, so paths needing them (weekly portfolio study, `cdf_study` caller of the dividend charge) are unverified here.
- **MIO chain (ADR-0333/0334 addendum 1) and volatility zoo (ADR-0335):** unchanged from the 2026-11-30 notes; everything synthetic; zoo HPO halted.

## Next (in order)

1. Owner: write the economic protocol for study card 1 (structure family, window through 2023 as development evidence only, one primary metric, cost assumptions, variants, stop thresholds), then run survival accounting on real quotes.
2. A writer that produces synthetic boundary tables so the ADR-0338 ablation and placebo configs run end to end.
3. Resume zoo HPO as archived (`docs/archive/re-entry/index_options.md`, entry "replaced by the MIO Julia chain wrap", Next 1-3).
4. MIO chain on real inputs only after the owner names the window and stage C's standing.

## Blocked / owner decisions

- Dividend declaration dates: synthetic or assumed (`assume_known_sessions_before_ex`) until the owner names a vendor (ADR-0336 question a).
- Dispersion: point-in-time index weights are not onboarded (ADR-0265 B6); screen is synthetic only.
- Not built (non-goals needing approval): forecast-panel dividend flags, rate/dividend terms in the Julia chain, robust Julia arm, broker margin, simulated assignment.
- Carried over: two recorders enabled at boot (owner's word to stop); zoo source pins skip; load-sensitive `test_uncertainty_set` end-to-end.

## Read first

- [Options edge study](research/strategy-economics/2026-12-01-options-edge.md)
- ADR-0336 to ADR-0340 (with amendments) at the end of `docs/architecture/decision-log.md`
- [Locked Path](decisioning/path.csv)
- `dskit/pipeline/README.md` "What ships"; `julia/DskitChain/README.md`

## Do not

- Read anything dated 2024 or later, sealed data, or the locked quarterly forecasts and their scores. Impute a model input.
- Tune or rank on twCRPS. Use profit, prices or costs to select a forecast (A0002).
- Treat any synthetic run here as evidence of profit, or run these studies on real data before the owner's economic protocol.
- Post a dividend already inside a ledger hedge's P&L as an account dividend line (double count).
- Edit a Path row, the locked ticker list or Current Work; hand-edit generated LaTeX/Julia or decisioning READMEs.

## Archived 2026-12-02: replaced by the options-edge build wrap (ADR-0336..0340)

# RE-ENTRY - index_options

Updated 2026-11-30 by GPT-6 (options economic literature study; research-only). MIO and zoo status below is preserved from the preceding wrap; no empirical work ran in this study.

## Now

- **Economic research:** [Options edge beyond forecasting](research/strategy-economics/2026-12-01-options-edge.md), journal A1617-A1619; reviewed `1f6fd16c` (two lenses, zero Critical/Major; CVaR notation Minor corrected), 4 scoped docs checks passed. Compares risk compensation, relative value, execution and optimization. Five falsifiable study proposals; no demonstrated profit or new run authorization. Evidence through 2023; the report discloses and excludes accidental later-period exposure in an older project note.
- **MIO chain, merged (main f95e956a, then the test-fix commit):** ADR-0333 (E/K scenario wealth programs with CVaR, Julia), ADR-0328 amendment 2 (launcher), ADR-0329 v2 (declaration grammar; `dskit.pipeline.formulation_build` writes the LaTeX and the Julia), ADR-0331 amendment 1, ADR-0332 (copula validation: strength and nominating screens, feasibility gate, confirmation ladder, centring check) and ADR-0334 addendum 1 (DskitChain solve-time kernels, the child's `mio_chain.py` with OptionBook, generic boundary writers `dskit/pipeline/libs/boundary_writer.py`, the combined document `docs/explanations/mio-forecast-to-scenarios.tex` reading the generated fragments, PDF rebuilt). Ten design units, each built by Opus and reviewed by two Sonnet lenses, then a two-lens whole-branch review: zero open Critical/Major.
- **Checks at merge:** DskitChain, DskitJuMP and DskitCopulas Julia tests pass; `formulation_build check examples/pipeline/formulation-chain-tiny.json` exits 0; `tests/pipeline` 0 failures after the test fixes (seal pins at the owner's 2024-01-01 cap, the formulation examples accounted for in the hash test, parquet reads manifests through the onboarding read seam).
- **Everything synthetic.** No chain run has touched real data; the 2020-2023 confirmation (ADR-0332 stage C) is weakened because those scores have been read once (owner point).
- **Volatility zoo (ADR-0335, merged earlier):** 25 cells on 2019, no cell passes G3; QLIKE leaders s1-i0-lc/la tied; HPO on QLIKE vs market° halted at the zoo wrap; quarterly retrain not run. Outputs `/mnt/d/volatility-zoo-20261129/`. Purpose: improve the volatility forecast, never twCRPS.

## Next (in order)

1. Resume zoo HPO as the archived zoo note says (`docs/archive/re-entry/index_options.md`, section "Archived 2026-11-30: replaced by the MIO Julia chain wrap", Next 1-3).
2. MIO chain on real inputs: only after the owner names the window and confirms stage C's standing; the run configs are `configs/mio-chain*.json`, the launcher is ADR-0328 amendment 2's.
3. Minor backlog worth doing first: narrow `refit_copula!`'s ArgumentError catch to data-support errors; pin the scenario RNG stream in a test; run one committed test through the full solve path (real kernels, OptionBook, log_envelope); OptionBook should refuse quotes with no scenario values or bid > ask; tie the committed PDF to its .tex.

4. For the new economic direction, agree a separate small implementation-survival/optimizer-ablation protocol before any empirical work; forecast selection remains statistical-only.

## Blocked / owner decisions

- **Zoo source pins (owner, 2026-11-30: skip, retire):** the 5 zoo tests that regenerate documents now skip while `source_pins.root` (`/home/russell/wt/fable-volatility-zoo-20261129`, deleted) is missing (`zoo_source_root` fixture in `tests/conftest.py`); the child's exact file-manifest test is retired, the CLAUDE/AGENTS parity check kept.
- `tests/pipeline/test_uncertainty_set.py` end-to-end failed once under a 17-minute combined run and passed twice alone and in the full suite: likely load-sensitive.
- Two recorders still enabled at boot (from the zoo note); stopping them needs the owner's word.
- Full Minor backlog (about 35 items): `/home/russell/mnt/mio-ls-runs/projects/index_options/scratch/mio-julia-chain/handoff/workflow-3-result.json` (`units[].minor`, `finalMinor`); design: `design-r5-final.json` in the same directory.

## Read first

- [Economic mechanisms, optimization sketch and proposed study cards](research/strategy-economics/2026-12-01-options-edge.md)
- ADR-0334 addendum 1, ADR-0332, ADR-0333 and ADR-0335 in `docs/architecture/decision-log.md`
- `docs/explanations/mio-forecast-to-scenarios.tex` (and its PDF) and the [locked Path](decisioning/path.csv)
- `julia/DskitChain/README.md`

## Do not

- Read anything dated 2024 or later, sealed data, or the locked quarterly forecasts and their scores. Impute a model input.
- Tune or rank on twCRPS. Use profit, prices or costs to select a forecast.
- Edit the generated LaTeX/Julia by hand: change the declaration and rerun `formulation_build`.
- Edit a Path row, the locked ticker list or Current Work; restart or stop a recorder without the owner's word.
- Run the child's tests without the worktree on `PYTHONPATH`: the shared venv's editable install points at another worktree.

## Archived 2026-11-30: replaced by the options economic research wrap

# RE-ENTRY - index_options

Updated 2026-11-30 by Claude Opus 5.5 (MIO Julia chain: built, reviewed, merged to main). The volatility-zoo state below is carried over unchanged from the zoo wrap of the same day.

## Now

- **MIO chain, merged (main f95e956a, then the test-fix commit):** ADR-0333 (E/K scenario wealth programs with CVaR, Julia), ADR-0328 amendment 2 (launcher), ADR-0329 v2 (declaration grammar; `dskit.pipeline.formulation_build` writes the LaTeX and the Julia), ADR-0331 amendment 1, ADR-0332 (copula validation: strength and nominating screens, feasibility gate, confirmation ladder, centring check) and ADR-0334 addendum 1 (DskitChain solve-time kernels, the child's `mio_chain.py` with OptionBook, generic boundary writers `dskit/pipeline/libs/boundary_writer.py`, the combined document `docs/explanations/mio-forecast-to-scenarios.tex` reading the generated fragments, PDF rebuilt). Ten design units, each built by Opus and reviewed by two Sonnet lenses, then a two-lens whole-branch review: zero open Critical/Major.
- **Checks at merge:** DskitChain, DskitJuMP and DskitCopulas Julia tests pass; `formulation_build check examples/pipeline/formulation-chain-tiny.json` exits 0; `tests/pipeline` 0 failures after the test fixes (seal pins at the owner's 2024-01-01 cap, the formulation examples accounted for in the hash test, parquet reads manifests through the onboarding read seam).
- **Everything synthetic.** No chain run has touched real data; the 2020-2023 confirmation (ADR-0332 stage C) is weakened because those scores have been read once (owner point).
- **Volatility zoo (ADR-0335, merged earlier):** 25 cells on 2019, no cell passes G3; QLIKE leaders s1-i0-lc/la tied; HPO on QLIKE vs market° halted at the zoo wrap; quarterly retrain not run. Outputs `/mnt/d/volatility-zoo-20261129/`. Purpose: improve the volatility forecast, never twCRPS.

## Next (in order)

1. Resume zoo HPO as the archived zoo note says (`docs/archive/re-entry/index_options.md`, top entry, Next 1-3).
2. MIO chain on real inputs: only after the owner names the window and confirms stage C's standing; the run configs are `configs/mio-chain*.json`, the launcher is ADR-0328 amendment 2's.
3. Minor backlog worth doing first: narrow `refit_copula!`'s ArgumentError catch to data-support errors; pin the scenario RNG stream in a test; run one committed test through the full solve path (real kernels, OptionBook, log_envelope); OptionBook should refuse quotes with no scenario values or bid > ask; tie the committed PDF to its .tex.

## Blocked / owner decisions

- **Zoo source pins (owner, 2026-11-30: skip, retire):** the 5 zoo tests that regenerate documents now skip while `source_pins.root` (`/home/russell/wt/fable-volatility-zoo-20261129`, deleted) is missing (`zoo_source_root` fixture in `tests/conftest.py`); the child's exact file-manifest test is retired, the CLAUDE/AGENTS parity check kept.
- `tests/pipeline/test_uncertainty_set.py` end-to-end failed once under a 17-minute combined run and passed twice alone and in the full suite: likely load-sensitive.
- Two recorders still enabled at boot (from the zoo note); stopping them needs the owner's word.
- Full Minor backlog (about 35 items): `/home/russell/mnt/mio-ls-runs/projects/index_options/scratch/mio-julia-chain/handoff/workflow-3-result.json` (`units[].minor`, `finalMinor`); design: `design-r5-final.json` in the same directory.

## Read first

- ADR-0334 addendum 1, ADR-0332, ADR-0333 and ADR-0335 in `docs/architecture/decision-log.md`
- `docs/explanations/mio-forecast-to-scenarios.tex` (and its PDF) and the [locked Path](decisioning/path.csv)
- `julia/DskitChain/README.md`

## Do not

- Read anything dated 2024 or later, sealed data, or the locked quarterly forecasts and their scores. Impute a model input.
- Tune or rank on twCRPS. Use profit, prices or costs to select a forecast.
- Edit the generated LaTeX/Julia by hand: change the declaration and rerun `formulation_build`.
- Edit a Path row, the locked ticker list or Current Work; restart or stop a recorder without the owner's word.
- Run the child's tests without the worktree on `PYTHONPATH`: the shared venv's editable install points at another worktree.

## Archived 2026-11-30: replaced by the MIO Julia chain wrap

# RE-ENTRY - index_options

Updated 2026-11-30 by Claude Opus 5.5 / Claude Fable 5.2 (volatility-correction zoo: built, reviewed, zoo run on 2019; HPO halted; quarterly retrain not run).

## Now

- **Purpose, do not lose it:** improve the volatility forecast (variance level, lower tail, stock ranking), not twCRPS. The tuned `fl21`'s edge was a bullish lean; its real faults were variance too low (realized/forecast 1.30, 2020-2023), a thin lower tail and a volatility ranking equal to the market's. Rank and tune on a volatility score. Owner, 2026-11-30, emphatically: twCRPS is not the objective.
- **Code (ADR-0335 and its Revisions 1-3, merged):** centre-neutral grid kind and left quantile (`cdf_grid_methods`), shared fixed means with per-stock heads, per-term loss contexts and one reference population per fold (`predictive_cdf`, `cdf_experiment`), the metric/gate/selection scorer `dskit/pipeline/libs/cdf_metrics.py`, and in the child `volatility_zoo.py` (generator), `volatility_zoo_scores.py` (evaluator), `listed_context.py` (listed-strike panel), `strike_region_scores.py` fix, recipe kinds in `quarterly_forecasts.py`, tuner `volatility_zoo_tuner.py` + `dskit/pipeline/libs/gp_search.py`. Every piece skeptic-reviewed by Sonnet to zero Critical/Major (Opus first reviews of the map/loss changes); see ADR-0335 "Implementation and run, 2026-11-30".
- **Selection window changed by the owner (night of 2026-11-29):** zoo scored on the 2019 two-fold split (`fold-2019-chronological.jsonl`), not the 2020-2023 walk-forward. Outputs on D: (`/mnt/d/volatility-zoo-20261129/`; run tooling in `run/`, `hpo/`).
- **Listed-strike panel built:** `/mnt/d/volatility-zoo-20261129/panel-listed-context/panel/frame.parquet` (sha256 7b8b9cba...; every row has listed strikes; parent columns proven unchanged).
- **Zoo result, 25 cells (5 input sets x 5 losses), 2019:** `/mnt/d/volatility-zoo-20261129/eval/zoo-2019-all/` (leaderboard.csv). No cell is formally eligible: every cell fails G3 (about 3% of outcomes above the forecast's 95% point; floor 3.5%), a calibration gate, not a market comparison. By QLIKE gain over the centre-neutral market, among cells passing every other gate: s1-i0-lc -0.0715, s1-i0-la -0.0712, s1-i0-lb -0.0704 (SE about 0.015, so tied); I1 cells (realized-volatility inputs) score -0.081 but fail A0005/A0007; I4 (per-stock heads) is worst. Stock-ranking information beyond the market is about zero (partial rank 0.02).
- **HPO:** the 29 November `bo.py` procedure (space, Sobol, GP/EI, five seeds, 2019 folds) regenerated by `hpo/make_bo.py` with ONE change, the objective: mean QLIKE of the centre-neutral model minus that of the centre-neutral market (lower is better). Tuned cell s1-i0-la (tied with s1-i0-lc on QLIKE; LC costs 6.9 GiB and 260 s per trial against 2.6 GiB and 110 s). HALTED at the owner's wrap after about 4 trials; ledger `/mnt/d/volatility-zoo-20261129/hpo/trials.json`. Two earlier runs on the wrong objectives are set aside in `hpo-twcrps-stopped/`, `hpo-ccrps-stopped/`, `hpo-qlike-lc-stopped/`.

## Next (in order)

1. Owner: confirm the tuning objective (QLIKE against market° is the current one) and the tuned cell. Then resume HPO: `rm /mnt/d/volatility-zoo-20261129/hpo/HALT`, free memory (`run/free_ram.sh`), launch `hpo/run_lanes.sh` through `storage_guard.py run --write /mnt/d/volatility-zoo-20261129 4 --peak-ram-gib 6` (135 trials, about 2 hours on two lanes).
2. Quarterly retrain of the tuned recipe through 2023: draft run file `/mnt/d/volatility-zoo-20261129/quarterly-draft/run.json` (plan passes; template `fit-s1-i0-la.json`; sealed root on the Linux disk). Put the tuned values in its `recipe.json`, then `plan`, the jobs file and the scorer as on 29 November (`/home/russell/data/index_options/runs/quarterly-fl21-tuned/v20261129/run_open.sh`). Then score the quarters with `volatility_zoo_scores` (document shape `configs/volatility-correction-zoo/score-stage0-quarterly-fl21.json`).
3. Owner's Path rows: A0004 (selection window) and the primary metric should be rewritten to match what is now being run.

## Blocked / owner decisions

- G3 cannot pass on 2019 for any model; the owner decides whether it gates a 2019 selection.
- Two recorders (`pmquant-poly-updown-wss`, `crypto-polymarket-recorder`) restarted at boot because they were left enabled; stopping them was refused by the permission classifier. Owner's call.
- The host slept or paused 01:19-09:01 on 2026-11-30; long runs need the PC kept awake.
- Minor backlog (deferred): listed_context in-run proof untested and a failed rename deletes the build; evaluator clip counts only in the census; quarterly `_expected` ignores the eligibility flag (latent, zero rows on this panel).

## Read first

- ADR-0335 in `docs/architecture/decision-log.md` (body, Revisions 1-3, closure, implementation and run note)
- [The plan](plans/volatility-correction-zoo.md) and [locked Path](decisioning/path.csv)
- `/mnt/d/volatility-zoo-20261129/run/README.txt`

## Do not

- Tune or rank on twCRPS. Read anything dated 2024 or later or sealed data. Use profit, prices or costs to select.
- Edit a running shell script (a mid-run edit of `run/step.sh` broke one cell). Launch without `run/free_ram.sh` and the storage guard.
- Fill a model input, edit a Path row or the locked ticker list, or restart a recorder without the owner's word.

## Archived 2026-11-30: replaced the volatility-zoo design note

# RE-ENTRY - index_options

Updated 2026-11-29 (later) by Claude Fable 5.2 (what the tuned network's edge is made of; design of the volatility-correction zoo).

## Now

- **Next build is designed, nothing run:** [docs/plans/volatility-correction-zoo.md](plans/volatility-correction-zoo.md). Read it whole before anything else. Owner's ruling of 29 November: statistical predictability only (A0002), measured on what the MIO's trades depend on, one metric set at every stage, the zoo trained on the metric it is selected on.
- **Why.** The tuned `fl21` network is the market curve moved up: its +0.77% over the raw market curve (2020 to 2023, 95% interval -0.54 to +2.08) is a constant bullish lean (about 44% chance of a fall against the market's 50%; realized 45.8%). With centres matched: +0.03% (-0.76 to +0.82). 2022 is -2.99% because 55% of outcomes fell. No stock, horizon or timing skill; direction was not forecastable by anything tried. Variance too low (realized over forecast 1.30), far lower tail too thin (0.95% below z = -3, realized 2.04%), volatility ranking equal to the market's. It does beat the historical baseline (+2.20%, every year) and its coverage is right (49.5% and 79.3%). Record: session memo, both 29 November sections.
- **Recipe not locked.** The owner chose not to lock `fl21` and to run the targeted zoo instead. A0008 and A0009 are unchanged.
- **Data.** Fifth panel, accepted: `/home/russell/data/index_options/derived/panel-quote-quality/v20261128` (32 stocks, 342,815 rows, 2017 to 2023, no input filled).
- **Existing runs to reuse** (Stage 0 of the plan rescores them, no fit): 2019 zoo `/home/russell/data/index_options/runs/zoo-selection-2019/v20261128/` (27 models, generator `zoo.py`, ranking `evaluate_zoo.py`); tuning `/home/russell/data/index_options/runs/hpo-2019-fl21/v20261129/` (`bo.py`, `HANDOFF.md`); quarterly retrains `/home/russell/data/index_options/runs/quarterly-fl21-tuned/v20261129/` with forecasts and scores on `/mnt/d/full-span-tails-20261128/quarterly-fl21-tuned/` and the diagnostic scripts in its `analysis/` folder.
- **Code merged to main:** the quarterly row check (da1581e5, 79857e5f; both review lenses and the re-review clean) and Amendment 5's curve code (1d52b7ba). `tests/test_configs.py::test_exact_manifest_and_agent_parity` fails on main's lineage already.

## Next (in order)

1. Owner decisions of the plan's section 9: selection period (walk-forward 2020 to 2023 recommended, or 2019 only), the Path wording, the gate thresholds, the 32-name list. Ask as multiple choice; do not assume.
2. ADR for the two code pieces (the centre-neutral map as a grid-method kind; the metric scorer adding lower and upper wing split, variance level, QLIKE, the joint-regression weight, tail-rate table, month-block interval). Sweep first; write the ADR and wait for approval; then test-first.
3. Bring `zoo.py`, `evaluate_zoo.py` and `bo.py` under the repository (they exist only in run folders), and save and register the 29 November tuning and quarterly run documents under `configs/`.
4. Stage 0: rescore the existing forecasts on the new metric set. No fit. This is the first result to show the owner.
5. Stages 1 to 3 (25 input-by-loss fits, about 15 head-shape fits, controls and pools), then tuning, then quarterly promotion, each as the plan states and each through the storage and compute gates.

## Blocked / owner decisions

- **C: has 2.8 GiB free against a 10 GiB reserve.** No fit launches until the owner runs `D:\compact-wsl-20261129.ps1` as Administrator in Windows. Stage 0 and the code work do not need it.
- All recorders are off by the owner's word (two systemd user services stopped but enabled; six cron lines marked `#STOPPED-20261129`; original `/home/russell/crontab.before-recorder-stop-20261129.txt`). The Kalshi order-book stream has a corrupt `events.jsonl` line to repair before any restart.
- Stage 4 inputs: an earnings-date source after 2020 is not onboarded; VIX and VIX3M coverage of 2017 to 2023 is unchecked.
- Minor review backlog on the row check: report rows dropped as incomplete; `fit_document` read twice; a two-column observed-input test.
- Copula package `julia/DskitCopulas` (branch `codex/t-copula-20261127`, ADR-0331): reviewed, not merged here; its sign rule assumes PITs centred on one half, which the centre-neutral forecast now supplies by construction.

## Read first

- [The plan](plans/volatility-correction-zoo.md)
- [Locked Path](decisioning/path.csv): A0002 to A0005, A0007 to A0009
- [Session memo](memos/2026-11-24-mio-design-session.md), the two 29 November sections
- [The combined MIO document](explanations/mio-forecast-to-scenarios.pdf)

## Do not

- Read anything dated 2024 or later, sealed data, or the earlier locked quarterly forecasts and their scores. Vendor reads carry the date bound at the read call.
- Use profit, prices or costs to select or evaluate a forecast (A0002, restated by the owner on 29 November).
- Change a gate, the centre rule or the primary metric after seeing a candidate's results.
- Fill a model input, edit a Path row or the locked ticker list, or call any recipe locked before the owner rewrites A0008.
- Treat 2020 to 2023 as a test: it has been studied closely and, under the recommended periods, is the selection sample.
- Restart a recorder, delete data or lower a storage or memory reserve without the owner's word.

## Archived 2026-11-29 (later): replaced the selection, tuning and quarterly-retrain note

# RE-ENTRY - index_options

Updated 2026-11-29 by Claude Fable 5.2 (data corrections, model selection, tuning, quarterly retrains, MIO document).

## Now

- **Data.** Fifth panel, accepted: `/home/russell/data/index_options/derived/panel-quote-quality/v20261128` (32 stocks, 342,815 rows; market curve per ADR-0330 Amendments 2 to 5; no input filled). 166 to 32 names: the owner's 10 percent curve-coverage rule, HUM and VRTX under it on the corrected curve, GOOGL only.
- **Model.** 2019 zoo of 99 candidates: `fl21` (21-input pooled network) ranked first, +0.73% over the raw market curve (95% interval -1.28 to +2.75). Owner accepted it 29 November. Evidence: `/home/russell/data/index_options/runs/zoo-selection-2019/v20261128/`.
- **Tuned recipe** (2019; 135 trials, edge test, capacity grid, confirmation on fresh seeds, 0.34% better than untuned): fixed_loc, learning rate 2e-4, dropout 0.10, weight decay 0.05, hidden 64, encoder output 64, 5 epochs, seeds 11/29/47/53/71 pooled. Evidence: `/home/russell/data/index_options/runs/hpo-2019-fl21/v20261129/` (read `HANDOFF.md`).
- **Quarterly retrains, 2019Q4 to 2023Q4** (17 quarters, all structural checks clean): run folder `/home/russell/data/index_options/runs/quarterly-fl21-tuned/v20261129/`, forecasts and scores `/mnt/d/full-span-tails-20261128/quarterly-fl21-tuned/`. Tail-weighted CRPS gain, 2020 to 2023 pooled (188,018 forecasts): +0.77% over the raw market curve (-0.54 to +2.08), +2.20% over the historical baseline (+1.21 to +3.19). By year against the market curve: 2020 +2.63, 2021 +1.72, **2022 -2.99 (-5.13 to -0.86)**, 2023 +1.58. 2019Q4 is the tuned year, not evidence.
- **Code.** `quarterly_forecasts.structure` expects a forecast only for rows with every `complete_columns` input and still names a stock whose every row lacks one (commits da1581e5 and 79857e5f; review record in the session memo). Amendment 5's curve code (1d52b7ba) is merged with it. `tests/test_configs.py::test_exact_manifest_and_agent_parity` fails on this branch and on its base alike.
- **Document.** `docs/explanations/mio-forecast-to-scenarios.{tex,pdf}`: stages 1 to 11 in one notation, the tuned recipe in stage 3, the results table in the status section. Build pieces: `/mnt/d/Storage/exports/index_options/mio-forecast-to-scenarios/v20261129/`.
- **Copula.** Julia package `julia/DskitCopulas` on branch `codex/t-copula-20261127` (ADR-0331), reviewed, not merged here. Open finding: the sign rule assumes corrected PITs centred on 1/2 and nothing checks it.

## Next

1. Owner: rewrite A0008 (recipe) and A0009 (32 names) or revisit; the recipe is not locked until then.
2. Decide what the 2022 loss to the raw market curve means for the MIO (the goal is positive every quarter or beating a benchmark, in percent of capital); the forecast score alone does not answer it.
3. Save the tuning and quarterly run documents under `configs/` and register them in the journal (not done in this wrap).
4. Run the WSL image compaction from Windows as Administrator: `D:\compact-wsl-20261129.ps1`. C: had 3.1 GiB free on 29 November.
5. Repair the Kalshi order-book stream (corrupt `events.jsonl` line) before any recorder restarts.

## Blocked / owner decisions

- The run used two owner overrides of 29 November: the 32-name part of the locked ticker list (wrapper `qf_subset.py`) and C: under its 10 GiB reserve (outputs on D:). Neither changes a Path row or `configs/locked-ticker-list.json`.
- All recorders are off by the owner's word (two systemd user services stopped but enabled; six cron lines marked `#STOPPED-20261129`; original in `/home/russell/crontab.before-recorder-stop-20261129.txt`).
- Minor review backlog on the row check: report the rows dropped as incomplete; `fit_document` is read twice per call.
- The sealed quarters (2024 onward) were planned by the module but never run or read.

## Read first

- [Locked Path](decisioning/path.csv)
- [Session memo](memos/2026-11-24-mio-design-session.md)
- [The combined MIO document](explanations/mio-forecast-to-scenarios.pdf)
- `/home/russell/data/index_options/runs/hpo-2019-fl21/v20261129/HANDOFF.md`
- Decision log, ADR-0330 Amendments 1 to 5 and ADR-0331

## Do not

- Read anything dated 2024 or later, sealed data, or the earlier locked quarterly forecasts and their scores.
- Fill a model input, edit a Path row or the locked ticker list, or call the recipe locked before the owner rewrites A0008.
- Restart a recorder, delete data or lower a storage or memory reserve without the owner's word.
- Treat the 2020 to 2023 scores as untouched holdout for any further model choice: they have now been read once.

## Archived 2026-11-29: replaced MIO formulation and calibration handoff

# RE-ENTRY - index_options

Updated 2026-11-25 by GPT-6 (MIO formulation and calibration handoff).

## Now

- [MIO working draft](https://chatgpt.com/space/page_d967bc9d4dac81919850190243a4439d): saved sequence 22, 292 blocks. Formulation definitions are agreed; calibration fitting and validation have not run.
- Defined daily returns, conditional mean/variance and estimates; forecast normalization and CDFs; raw/corrected PITs; expanding stock-by-original-expiry-rank counters; stabilized monotone recalibration and chronological parameter selection. Appendices explain the derivations and pseudocode.
- Notation: d is the daily observation/cutoff clock, a a historical origin, t calendar DTE, eta sessions to expiry, g a future session offset, rho original expiry rank. Tau was retired; v is already occupied. Preserve all existing contract subscripts/superscripts.
- User prefers brief steps, each new mathematical definition restated for confirmation. Chat uses LaTeX display delimiters, never dollar-dollar; the Page uses native math fences.
- Cash/portfolio value, copula, forecasts at intermediate risk checkpoints, IV dynamics, CVaR and dynamic hedging remain unfinished. The strategy continues indefinitely; eligible contracts up to 60 DTE do not impose a strategy end date.
- Daily/weekly cadence is a separate study. Its 24 November status in the older memo is historical, not verified current job status. Preserve its checkout, jobs and receipts; no cadence conclusion is made here.

## Next

1. Read the draft and the 25 November checkpoint at the top of the session memo.
2. Define how settled PITs align across assets and original expiry ranks: origin, target date, information cutoff and incomplete observations. Do not infer joint dependence from marginal counters.
3. Propose the copula estimator and its compact data/state requirements, one mathematical addition at a time, for confirmation.
4. Before implementation, choose numerical recalibration settings, evidence/uncertainty rules, monitoring actions and acceptance versus identity. Then connect joint scenarios to risk checkpoints, scenario wealth, CVaR and feasible hedges.

## Blocked / owner decisions

- Strength candidates, actual warmup/tuning/evaluation dates, score weights, update policy and minimum-evidence/tolerance rules remain open. No empirical calibration or copula result exists from this session.
- A0002/A0003/A0006/A0008/A0009/A0010 remain binding; no Path or run configuration changed. Used development years are not clean holdout evidence.
- Cadence work holds positions to expiry; early-exit/hedge frequency and American assignment need their own treatment. Consult its latest receipts before resuming any run.
- Main contains unrelated unpublished history. Publish only this session's bounded handoff; preserve other worktrees, environments and active jobs.

## Read first

- [Working draft](https://chatgpt.com/space/page_d967bc9d4dac81919850190243a4439d)
- [Session checkpoint and earlier cadence handoff](memos/2026-11-24-mio-design-session.md)
- [Locked Path](decisioning/path.csv)
- `/home/russell/reports/MIO recalibration fitting methods.md`
- `/home/russell/data/index_options/runs/cadence-study/v20261124-fill-v2/verification.json`

## Do not

- Treat agreed definitions as fitted/validated results, recalibration as a copula, or marginal counts as sufficient joint data. Retain pending forecast/map identities and define joint retention separately.
- Use 2024+ data, unseal holdouts, refit the frozen model, alter Path/A0010 or launch model/replay jobs through this documentation wrap.
- Rerun the full suite, lower storage reserves, overwrite canonical evidence, repoint shared environments, interrupt jobs or purge another session's branches/worktrees.

## Archived 2026-11-25: replaced MIO design checkpoint

# RE-ENTRY - index_options

Updated 2026-11-24 by GPT-6 (MIO design, cadence experiment, storage wrap).

## Now

- Resume our [MIO working draft](https://chatgpt.com/space/page_d967bc9d4dac81919850190243a4439d). It is distinct from the older implemented Kelly formulation.
- Agreed: buy/sell and call/put superscripts; contract/stock/DTE subscripts; integer trades x, known holdings h and cash B; current bid/ask costs, per-trade fees, expiry payoffs, and calendar-DTE roll.
- Open: cash/portfolio-value equations, joint asset scenarios, tail risk, concentration and dynamic hedging. Explain briefly; restate each agreed addition mathematically.
- Corrected daily/weekly experiment has **0/6 completed arms**. A 5 GiB run was OOM-killed after 12/14 weekly decisions. A guarded 6 GiB retry is prepared, not run; no empirical cadence recommendation exists.
- Reviewed research code: `22128802100b0372d965536ac25447d0b0c18329`. Explicit entry dates and next-fill expiry eligibility preserve legacy defaults.
- Non-DSKit relocation completed: 10.64 GB verified on D; shared DSKit data stayed on C. C measured17.3 GB free; normal10 GiB reserve passes, but each job needs fresh RAM/disk admission.
- Prior speed-panel evidence: relax faster in8/8 frozen states; warm dropped. This establishes neither profitability nor the final formulation for this working draft.

## Next

1. Read the working draft's Resume here section and the session memo. Continue from portfolio state (B,h), then agree cash and risk equations.
2. For the cadence study, restore the exact frozen checkout if purged, verify code/driver/config/analysis hashes, and check storage plus host RAM.
3. Run the first missing job from `jobs-solve-6g.json` serially only when admitted. Stop on refusal/failure; six valid corrected receipts are required before analysis. Reuse existing inputs.
4. Compare net growth, drawdown, tail losses, capital-days, DTE attribution and doubled execution costs. Daily needs stable improvement; weekly or cash remains possible.

## Blocked / owner decisions

- OOM risk remains; 6 GiB fitting every arm is unproven. No study job is launched by this wrap.
- A0008/A0009/A0010 remain locked. This separately authorized direct research runner is not the official sealed packet or a replacement for A0010.
- The experiment holds entries to expiry. It does not answer early-exit/hedging frequency; American assignment and executable liquidation remain unmodeled.
- Preserve other sessions' unpublished local-main changes and worktrees. Exact pins and integration receipts are in the memo and external verification record.

## Read first

- [Working draft](https://chatgpt.com/space/page_d967bc9d4dac81919850190243a4439d)
- [Session handoff and resume commands](memos/2026-11-24-mio-design-session.md)
- [Locked Path](decisioning/path.csv)
- [Prior speed-panel final memo](../../../docs/memos/2026-11-19-mio-evaluation-final.md)
- `/home/russell/data/index_options/runs/cadence-study/v20261124-fill-v2/verification.json`

## Do not

- Use2024+ data, unseal holdouts, refit the frozen model, change Path/A0010, or rank cadence from the invalid old diagnostics.
- Rerun the full suite, launch unguarded compute, lower reserves, overwrite results, or repoint an active shared environment.
- Purge canonical data/evidence, active services or another session's branches. Restore the pinned checkout before reusing path-bound configs.

---

## Replaced at 2026-11-24 MIO design session wrap

# RE-ENTRY - index_options

Updated 2026-11-19 by Claude Opus 5.5 (MIO speed panel complete; wrapped).

## Now

- MIO speed panel COMPLETE: all 8 prespecified frozen states (Q1 Jan 4/Jan 11, Q2 Apr 1/Apr 20/Jun 8, Q3 Jul 1/Jul 20/Aug 3) ran plain and relax on WSL; warm on the 5 states with a prior book.
- Relax: faster in 8/8 states (1416 s vs 2461 s total, -42%), higher utility in 5/8, summed utility +9%. Losses on Apr 20 (-13%), Jan 11 (-8.5%) and Jul 20 (-0.6%). Decision: relax is the default solve mode.
- Warm (previous-climb MIP start): same picks as plain in 4/5, slower each time, and worse on Apr 20. Dropped.
- Plain's stage 1 often stops at its gap/time limit (it ended in cash on Q2 Apr 1), so plain is not a certified baseline.
- Q2 fixed-action accounting reproduces archived e2 economics (picks and P&L exact). The a1 live Q2 P&L gap comes from the solve, not the accounting.
- Q1 risk/both were re-run and accepted on 2026-11-18 (+17,641 vs control +26,782); the old "owner-halted" note was stale.
- Evidence lives outside Git under the run dir (paths in the final memo). The frozen-panel runner (v9 lock), the Q2/Q3 prefix capture with the disclosed noise class, the Q3 quote cache and the warm arm are all reviewed (no Critical/Major).

## Next

1. Owner decision: adopt relax as the production default. If adopted, rerun the affected quarter controls with relax under the official harness.
2. Combined calibration + risk + joint-history arm: never run on real data; needs its Q2 lock and reviews (EV/combined-feature-inventory-20261119.json).
3. Reproducibility (cross-host identical picks) is deferred by the owner; revisit before any production claim.

## Blocked / owner decisions

- The official Q2 primary comparator/publication change still needs a concrete owner decision (skeptic-review.md:36).
- Close candidates are unsupported beside the static hedge/DTE stack. Prior hedge-overlay, stock funding, A0006, hedge-cost, parity-forward, hard-to-borrow, origin_two, E1b and config-manifest issues remain unresolved.

## Read first

- [Final memo](../../../docs/memos/2026-11-19-mio-evaluation-final.md)
- [Codex handoff](../../../docs/memos/2026-11-19-mio-claude-handoff.md)
- [Takeover status log](/home/russell/data/index_options/runs/mio-combined-evaluation/v20261117/claude-takeover-status.md)
- [Locked Path](decisioning/path.csv)

## Do not

- Treat the owner-accepted hedge-noise states as strict replays, relabel the failed strict a1 Q2 capture, or present tiny fixtures as real results.
- Use 2024+ data, unseal holdouts, edit locked Path or A0010, or claim profit from solver-speed states.
- Run unguarded compute, add Windows and WSL RAM, or lower reserves.


<!-- Archived by Claude Opus 5.5 on 2026-11-19 at speed-panel completion wrap -->

# RE-ENTRY - index_options

Updated 2026-11-19 by Claude Opus 5.5 (MIO takeover from Codex, wrapped).

## Now

- Combined MIO evaluation INCOMPLETE: 2/8 real speed states. Jan 4 (WSL+Mac) and Jan 11 (WSL) plain/relax done; relax ~19% faster in all three pairs, quality mixed (+2.8%, -2.5%, -8.5%). No universal best method.
- Jan 11 private numerical state-only artifact released (a2): only the linked GME rejected-order `units_raw` differs (3 ULP). Old strict a1 artifact stays failed.
- Full Q2 fixed-action compatibility ran all 14 decisions but FAILED strict comparison at a 6.6e-14 `hedge.counts.rounding_residual` diagnostic; later fields untraversed; no gate relaxed.
- Frozen panel v3 lock binds the Jan 11 a2 case; Mac tiny plain+relax qualified. Evidence is outside Git (paths in the final memo).
- ADR-0314 stock comparison remains provisional pending the shared hedge-overlay defect scope; unchanged here.

## Next

1. Decided 2026-11-19 (owner delegated): plain is the default solve mode; the speed panel stops at 2 states. Full-Q2 strict check already matched picks, P&L and headline accounting before its diagnostic stop, so a1 reproduces e2 economics for fixed actions. No numerical traversal needed.
2. Next study: solve reproducibility. The same code gives different picks across hosts (Jan 4 plain: Mac 357.66 vs WSL 339.20), and a1 live Q2 diverged from e2 by solve, not accounting. Make the weekly solve deterministic or certified, require identical picks on both hosts for Jan 4 and Jan 11, then rerank formulations.
3. Warm start for Jan 11 (native overlap) still needs native-positive qualification; Mac real runs need >=16.5 GiB available.

## Blocked / owner decisions

- Official Q2 primary comparator/publication/dependency change needs a concrete owner decision (skeptic-review.md:36); the private numerical extension does not cover it.
- Q1 risk/both remain owner-halted; early close unsupported in the static-hedge/DTE setup.
- Prior hedge-overlay scope, stock funding policy, A0006 wording, hedge costs, parity-forward mark, hard-to-borrow, origin_two, E1b and config-manifest issues remain unresolved.

## Read first

- [Final memo](../../../docs/memos/2026-11-19-mio-evaluation-final.md)
- [Codex handoff](../../../docs/memos/2026-11-19-mio-claude-handoff.md)
- [Takeover status log](/home/russell/data/index_options/runs/mio-combined-evaluation/v20261117/claude-takeover-status.md)
- [Locked Path](decisioning/path.csv)
- [Storage policy](/home/russell/storage-investigation/storage-policy.json)

## Do not

- Treat tiny fixtures as real panel results; accept failed strict captures; silently change frozen methods, gates or primary comparators; restart owner-halted Q1 risk/both; restart Luna.
- Use 2024+ data, unseal protected holdouts, edit locked Path or A0010, or claim optimality/profit conclusions from two states.
- Run unguarded compute, add Windows and WSL RAM, lower reserves, delete protected data, or merge this branch's unfinished code into main.

<!-- Archived by Claude Opus 5.5 on 2026-11-19 at MIO takeover wrap -->

# RE-ENTRY - index_options

Updated 2026-11-19 by GPT-6; owner requested transfer to Claude.

## Now

- Combined MIO evaluation is INCOMPLETE. Only Jan 4, 2021 has real plain/relax results on both WSL and Mac; no universal best method is established.
- Shared frozen runner v2 passed focused tests and WSL tiny plain/relax plus Mac tiny plain. Mac tiny relax remains unrun. These are runner checks, not additional real panel cases.
- Jan 11 strict capture failed a 3-ULP rejected-order raw-hedge-unit comparison. Its artifacts remain ineligible. A narrowly scoped NEW private numerical-state diagnostic is approved in Phase 0 but implementation is unfinished.
- Q2 two-date fixed-action compatibility passed; full-quarter compatibility is source-closed/tiny-qualified but unrun. The a1 live Q2 control completed but failed exact historical-pick acceptance; it is unpublished and rankings remain provisional.
- Codex stopped substantive work at owner request; this worktree is transferred to Claude. Durable evidence is outside Git under the run directory named in the handoff.
- Earlier ADR-0317/fitted-method fixes and device selection were integrated. ADR-0314 stock comparison remains provisional pending shared hedge-overlay defect scope; five stock arms completed, three were funding-infeasible. This handoff changes none of those decisions.

## Next

1. Follow the bounded handoff: finish existing Jan 11 diagnostic, qualify the native boundary, and run remaining prespecified real states with fresh resource admission. Reuse unchanged source closures; do not rebuild the framework or rerun Jan 4.
2. Finish full Q2 fixed-action compatibility and authorized combined-feature tests when their gates permit. Report measured results and limitations in the final memo.
3. Retain the separate shared hedge-overlay investigation and prior owner decisions; archived note contains its evidence links.

## Blocked / owner decisions

- No complete speed-panel or combined-feature conclusion. No completed final memo yet.
- Official Q2 primary comparator/publication/dependency replacement requires a concrete owner decision after compatibility evidence; private numerical-state qualification does not waive it.
- Prior hedge-overlay scope, stock funding policy, A0006 wording, hedge costs, parity-forward mark, hard-to-borrow, origin_two, E1b and config-manifest issues remain unresolved.

## Read first

- [Claude handoff and interim memo](../../../docs/memos/2026-11-19-mio-claude-handoff.md)
- [Durable study state](/home/russell/data/index_options/runs/mio-combined-evaluation/v20261117/study-state.json)
- [Locked Path](decisioning/path.csv)
- [Implementation workflow](../../../docs/skills/implementation-workflow.md)
- [Storage policy](/home/russell/storage-investigation/storage-policy.json)

## Do not

- Treat tiny fixtures as real panel results; accept failed strict captures; silently change frozen methods, gates or primary comparators; restart owner-halted Q1 risk/both; restart Luna.
- Use 2024+ data, unseal protected holdouts, view forecasts/scores, edit locked Path or A0010, or claim optimality/profit conclusions from one state.
- Run unguarded compute, add Windows and WSL RAM, lower reserves, delete protected data, or change another session's checkout. Do not merge unfinished work.

<!-- Archived by GPT-6 on 2026-11-19 at owner handoff -->

# RE-ENTRY - index_options

Updated 2026-11-15 by GPT-6.

## Now

- Reusable ADR-0317 stress replay and the fitted-method refusal fix landed in `c38e2b28` (PR #19). Two fresh final lenses found zero Critical/Major; focused checks passed. Device selection in `94e785ac` has its own two clean final lenses and saved-fit/source-pin checks. These development integrations change no frozen run document, Path row, or study approval.
- ADR-0314 daily stock replay is frozen on main at `82bf83d2`; the operational v11 bundle and final queues were independently cleared by Luna and Terra. The stock sleeve uses saved option books and a daily next-open share hedge; it never re-solves options.
- All eight ADR-0307 Kelly 050/075 option-only baselines were reattested across 2019Q4, 2020Q1, 2021Q1 and 2021Q2. All eight stock arms were attempted under unchanged v11 policy: five completed with 218 fills total; 2019Q4-075 and both 2020Q1 arms are funding-infeasible at the exact settled-cash guard. They are not Z/time-outs.
- The owner comparison is [on D:](D:/dskit-stock-hedge-owner-20261113/owner-eight-comparison.html), SHA256 `a2d9162626e3eb651d9de0587d6d23430637f09b4cebd5726a8d0e19915e077f`. [Final verification](/home/russell/mnt/adr0313-research/daily-stock-4q/final-stock-eight-verification.json) SHA256 `5750b14fb6a7bf4497198fa134f096b568c893ca8b8dd25499cc81bbb0d61143` binds all eight receipts and 45 completed output files. The owner reported a separate Claude multistart2 hedge run was wrong; it shares the pinned hedge_overlay.py blob. The economic comparison is provisional until the cause and ADR-0307 impact are scoped.
- The final queue is terminal with no five-hour events or active lane worker. Its completion SHA256 is `3915bca7f3a835deadaa49ac5ad8ad07c22a62da44492a16a183d3b5d79496a7`; the transient OS exit remains independently unknown. No Claude process was stopped by this lane.

## Next

1. Scope the owner-reported Claude multistart2 hedge defect against the shared overlay and ADR-0307 baseline before treating the comparison as decision evidence. Preserve all pinned results.
2. Owner decides whether a separately named cash-feasible stock policy is worth proposing for the three infeasible arms. Any funding, cap or cost change needs an ADR, synthetic failing tests and independent Luna/Terra review.
3. Keep unrelated ADR-0313/0315 work in its own reviewed lane. Recheck WSL/Windows/C:/D: resources before any further compute.

## Blocked / owner decisions

- Unresolved shared hedge-overlay defect scope; funding policy for three infeasible stock sleeves; A0006 wording; placeholder hedge costs; parity-forward mark versus spot; hard-to-borrow unreadable window; origin_two shrinkage; E1b; gross-share hedge cost; stale test_configs manifest; and prior instantiator sign-off. This run decides none of them.

## Read first

- [ADR-0314 amendments](../../../docs/architecture/decision-log.md)
- [Locked Path](decisioning/path.csv)
- [Owner comparison](D:/dskit-stock-hedge-owner-20261113/owner-eight-comparison.html)
- [Final verification](/home/russell/mnt/adr0313-research/daily-stock-4q/final-stock-eight-verification.json)

## Do not

- Edit Path or the nine A0010 formulations; unseal 2022-2023 economics before the owner's three picks; use 2024+ data; view forecasts or scores.
- Use the provisional comparison as decision evidence until the shared hedge issue is scoped. Do not relabel a funding-infeasible arm as complete or Z, or infer OS exit zero from archived protocol completion.


## Archived 2026-11-15 before maintenance wrap

# RE-ENTRY - index_options

Updated 2026-11-13 by GPT-6.1 Sol.

## Now

- ADR-0314 daily stock replay is frozen on main at `82bf83d2`; the operational v11 bundle and final queues were independently cleared by Luna and Terra. The stock sleeve uses saved option books and a daily next-open share hedge; it never re-solves options.
- All eight ADR-0307 Kelly 050/075 option-only baselines were reattested across 2019Q4, 2020Q1, 2021Q1 and 2021Q2. All eight stock arms were attempted under unchanged v11 policy: five completed with 218 fills total; 2019Q4-075 and both 2020Q1 arms are funding-infeasible at the exact settled-cash guard. They are not Z/time-outs.
- The owner comparison is [on D:](D:/dskit-stock-hedge-owner-20261113/owner-eight-comparison.html), SHA256 `a2d9162626e3eb651d9de0587d6d23430637f09b4cebd5726a8d0e19915e077f`. [Final verification](/home/russell/mnt/adr0313-research/daily-stock-4q/final-stock-eight-verification.json) SHA256 `5750b14fb6a7bf4497198fa134f096b568c893ca8b8dd25499cc81bbb0d61143` binds all eight receipts and 45 completed output files. The owner reported a separate Claude multistart2 hedge run was wrong; it shares the pinned hedge_overlay.py blob. The economic comparison is provisional until the cause and ADR-0307 impact are scoped.
- The final queue is terminal with no five-hour events or active lane worker. Its completion SHA256 is `3915bca7f3a835deadaa49ac5ad8ad07c22a62da44492a16a183d3b5d79496a7`; the transient OS exit remains independently unknown. No Claude process was stopped by this lane.

## Next

1. Scope the owner-reported Claude multistart2 hedge defect against the shared overlay and ADR-0307 baseline before treating the comparison as decision evidence. Preserve all pinned results.
2. Owner decides whether a separately named cash-feasible stock policy is worth proposing for the three infeasible arms. Any funding, cap or cost change needs an ADR, synthetic failing tests and independent Luna/Terra review.
3. Keep unrelated ADR-0313/0315 work in its own reviewed lane. Recheck WSL/Windows/C:/D: resources before any further compute.

## Blocked / owner decisions

- Unresolved shared hedge-overlay defect scope; funding policy for three infeasible stock sleeves; A0006 wording; placeholder hedge costs; parity-forward mark versus spot; hard-to-borrow unreadable window; origin_two shrinkage; E1b; gross-share hedge cost; stale test_configs manifest; and prior instantiator sign-off. This run decides none of them.

## Read first

- [ADR-0314 amendments](../../../docs/architecture/decision-log.md)
- [Locked Path](decisioning/path.csv)
- [Owner comparison](D:/dskit-stock-hedge-owner-20261113/owner-eight-comparison.html)
- [Final verification](/home/russell/mnt/adr0313-research/daily-stock-4q/final-stock-eight-verification.json)

## Do not

- Edit Path or the nine A0010 formulations; unseal 2022-2023 economics before the owner's three picks; use 2024+ data; view forecasts or scores.
- Use the provisional comparison as decision evidence until the shared hedge issue is scoped. Do not relabel a funding-infeasible arm as complete or Z, or infer OS exit zero from archived protocol completion.

# RE-ENTRY - index_options

Updated 2026-11-11 by GPT-6.1 Sol.

## Now

- **Frozen method and main.** ADR-0313 replay-hedge Kelly search is frozen at `c65039fe`. Main `68952329` includes exact G5 timing authority and the prior handoff; 91 post-merge focused tests passed. The nine A0010 formulations and Path remain locked.
- **Live WSL queue.** 2019Q4 and 2020Q1 base packets are attested. Base 2021Q1 PID `265559` is active; the same supervisor runs Q2 after its attested close. An unrelated sized 2021Q1 PID `274373` is temporarily stopped for shared-memory safety. Terra-cleared `adr0313-resume-sized-q1-v4-20261111.service` resumes it only after the whole base queue and resource gates pass. Do not use its paused wall time as performance evidence.
- **G5 timing.** Terra independently published approval SHA-256s: clean March `c492e6cc...`, prospective 2019Q4/2020Q1 `38d39841...`. Terra-cleared `adr0313-g5-timing-dispatch-v4-20261111.service` waits for base and sized work, exact mounts, and resources, then runs the six clean jobs before 48 prospective jobs. No G5 timing job has started. The prior March replay's I/O-contaminated wall is excluded.
- **Other gates.** BookGreeks 2019Q4/2020Q1 is attested; Q1/Q2 pending templates are on D and Terra-cleared as pending only. ADR-0311 Stage5 v5 operator approval `1cbc4d70...` received independent Terra conditional clearance; it runs alone after base, sized and G5, with fresh gates. Stage6 waits actual Stage5 terminal receipt and outputs. Four-quarter assessment R6 pending bundle has two Terra lenses at zero Critical/Major but is not launch-cleared; G1/G5 and final evidence remain outstanding.

## Next

1. Monitor base Q1 then Q2, the v4 resume and G5 services, and fresh Windows/WSL/C:/D: headroom. If a service fails, inspect metadata-only receipts and re-review before retrying; do not duplicate a running job.
2. After Q1/Q2 attested closes, activate and independently review their BookGreeks jobs. Derive 2021Q1/Q2 G5 weeks from attested status-only base+twin evidence, freeze new timing bundles, and obtain Terra exact-hash review/dispatch approval.
3. Complete G5 timing, run reviewed Stage5 then Stage6 with terminal/output hashes, then activate and run the four-quarter Kelly assessment after every declared gate. Update this note with real receipts and post-run checks.

## Blocked / owner decisions

- Shared RAM and serial timing policy prevent another heavy WSL launch during the current base work. C: remains about 16 GiB free; recheck, do not infer future headroom.
- A0006 wording, hedge costs, parity-forward mark, hard-to-borrow unreadable window, origin_two shrinkage, E1b, gross-share hedge cost, stale test_configs manifest, and prior instantiator sign-off remain owner items.

## Read first

- [ADR-0313 and G5 amendments](../../../docs/architecture/decision-log.md)
- [Locked Path](decisioning/path.csv)
- [MIO queue runbook](plans/mio-parallel/RUNBOOK.md)

## Do not

- Edit the nine A0010 formulations or Path; keep DEVELOPMENT_SEAL at `2021-07-01`.
- Open protected economics, forecasts, scores, or run logs; no 2022-2023 MIO economics before the owner's three picks, and no 2024+ data.
- Launch a four-quarter arm before G1/G5 and independent Terra clearance. Respect WSL/Windows memory and C:/D: disk gates.

# RE-ENTRY - index_options

Updated 2026-11-11 by GPT-6.1 Sol.

## Now

- **Kelly method.** ADR-0313 replay-hedge Kelly search is frozen at `c65039fe`. Main `d753e2f7` includes the exact clean-v2/prospective-v3 G5 timing authority; two independent Terra lenses cleared the code, and 91 post-merge focused tests passed. The nine A0010 formulations and Path remain locked.
- **Real-data timing.** Terra independently inspected scope-specific operator-transcribed user approvals and published exact dispatch hashes (clean `c492e6cc...`, prospective `38d39841...`). WSL unit `adr0313-g5-timing-dispatch-v2-20261111.service` is active, waiting for the older 2020Q1 job, the base queue, and fresh resource headroom. No G5 timing study has started. A prior March replay completed with I/O-contaminated wall time and is excluded from G5 speed.
- **Base/G1/walk.** Attested 2019Q4 and 2020Q1 base closes and BookGreeks exist. The 2021Q1 base process is paused for memory safety; `adr0313-resume-base-q1-after-sized-20261111.service` will resume it after the older job exits and headroom passes. The base supervisor then runs Q2. Q1/Q2 Greeks, ADR-0311 Stage5/6 walk, and four-quarter G5 status/timing evidence remain pending.
- **Four-quarter bundle.** R4 is pending, not launch-cleared. Terra found a Major in the Stage5/6 completion-to-scheduler binding; Sol is preparing R5 with a failing test first. Actual four-quarter dispatch still requires independent final review and every declared gate.

## Next

1. Monitor the older 2020Q1 process, Q1 resume watchdog, base supervisor, C:/D: headroom, and timing dispatcher; do not launch competing heavy jobs. After base closes, finish Q1/Q2 BookGreeks and the reviewed ADR-0311 Stage5/6 walk.
2. Review R5's Stage5/6 provenance fix independently in Terra. Complete clean March timing trio before prospective weeks, project all four quarters from attested statuses, then run the approved four-quarter assessment only after G1/G5 and resource gates pass.
3. Update this note with actual receipts and post-run verification; report unresolved owner items without deciding them.

## Blocked / owner decisions

- Current WSL/Windows shared RAM is committed to the older 2020Q1 job and paused Q1 base. Timing dispatcher is queued but no real timing role is running.
- A0006 wording, hedge costs, parity-forward mark, hard-to-borrow unreadable window, origin_two shrinkage, E1b, gross-share hedge cost, stale test_configs manifest, and prior instantiator sign-off remain owner items.

## Read first

- [ADR-0313 and G5 amendments](../../../docs/architecture/decision-log.md)
- [Locked Path](decisioning/path.csv)
- [MIO queue runbook](plans/mio-parallel/RUNBOOK.md)

## Do not

- Edit the nine A0010 formulations or Path; keep DEVELOPMENT_SEAL at `2021-07-01`.
- Open protected economics, forecasts, scores, or run logs; no 2022-2023 MIO economics before the owner's three picks, and no 2024+ data.
- Launch a four-quarter arm before G1/G5 and independent Terra clearance. Respect WSL/Windows memory and C:/D: disk gates.

---

# RE-ENTRY - index_options

Updated 2026-11-11 by GPT-6.1 Sol.

## Now

- **ADR-0313 Kelly research methods.** Landed at source HEAD `fb592daa`. Exact Kelly search supports a sealed replay hedge, point-mean calibration with a warm control, and the combined arm. Both Terra lenses reported zero Critical and Major findings. The final review also cleared the timing counters amendment.
- **Verification.** Post-merge checks passed 248 focused tests and 11 parity cases. The ledger CLI subprocess failure (`ModuleNotFoundError: dskit.pipeline.hedge_overlay`) reproduces on the baseline. Other previously documented shared suite failures remain open.
- **A0010.** The nine formulation specs and digests remain locked. The frozen stitched 2019Q4 base job has a running receipt. The successor queue requires each prior packet's attested complete close. ADR-0297 has yet to run a real worker parity unit.
- **Forecasts.** A0008's fixed_loc recipe `b10d67deebb5` is pinned through 2023 over 166 names. Forecasts and scores were produced under ADR-0298 and remain unopened.

## Next

1. Keep the frozen stitched 2019Q4 queue intact. Verify the inner attested close before successors. The owner reviews the four selection quarters and records three picks before opening the A0010 holdout.
2. Once authorized, prepare separate Kelly research and timing documents, registries and output roots. Use matched clocks, build and sources for the replay hedge, exact-search twin and no-search control.
3. Apply the ADR-0313 real-data and pre-registration gates in order. Synthetic tests establish parity. Timing and research outcomes remain unmeasured.

## Blocked / owner decisions

- Approval for real data, timing, attempts and new operational files is pending.
- ADR-0297 worker parity, storage headroom and plain WSL result import remain open. The prior lane notes retain the storage and reuse handoff.

## Read first

- [ADR-0313 and Kelly amendments](../../../docs/architecture/decision-log.md)
- [Locked Path](decisioning/path.csv)
- [MIO queue runbook](plans/mio-parallel/RUNBOOK.md)

## Do not

- Edit the A0010 formulation specs, digests or Path. Keep the development seal at `2021-07-01`.
- Open protected economics, forecasts, scores or run logs. Keep 2022–2023 MIO economics sealed until the owner records three picks. Do no MIO or data work on 2024+.
- Launch a real ADR-0313 arm before its gates. Keep the WSL 6 GB and Windows 2 GB memory reserves, and the C: 3 GB free-space floor.

---

# RE-ENTRY - index_options

Updated 2026-11-10 by GPT-6.1 Sol.

## Now

- **ADR-0313.** Candidate `a7c5f411` cleared two independent Terra reviews with zero Critical/Major. A0010 ids and spec digests are enforced in both template instantiation and weekly study validation. The synthetic hedged template fills and settles a forward leg, reconciles with the shared ledger, and verifies recorded replay. The author passed 154 focused tests without ambient `PYTHONPATH`.
- **Verification.** Frozen `b13b987c` and main `f94b1774` each had 38 failures and 8 errors in the directory sweep. The only branch-specific CLI test failure passes on `a7c5f411`. See the ADR-0313 closure evidence for the comparison.
- **Forecasts.** A0008's fixed_loc recipe `b10d67deebb5` is pinned through 2023 over 166 names. Forecasts and scores were produced under ADR-0298 and remain unopened. No 2024+ work.
- **A0010.** The ADR-0297 queue and nine formulations remain locked. Existing plain WSL runs used four formulations. Their scheduler receipts may still show running after the scheduler stopped, so use the result artifact to establish closure. The queue has never run a real parity unit.

## Next

1. Integrate the reviewed ADR-0313 candidate through the repository merge gate.
2. Use ADR-0313's ordered gates for any future diagnostics or research execution. The synthetic closure gives no empirical verdict.
3. For A0010, confirm the existing 2019Q4 and 2020Q1 WSL artifacts closed, then resume the prior handoff only after addressing storage and the worker parity prerequisite. The owner reviews the four selection quarters and records three picks before opening the holdout.

## Blocked / owner decisions

- Shared directory-suite failures remain open. ADR-0313's real diagnostics and arm runs still depend on the ordered gates and pre-registration.
- ADR-0297 worker parity, storage headroom and the plain WSL result import remain open. See the prior lane note in the archive for the storage and reuse handoff.

## Read first

- [ADR-0313 and independent closure evidence](../../../docs/architecture/decision-log.md#adr-0313--one-integrated-mio-build-calibrated-edge-in-the-objective-the-hedge-overlay-in-program-mode-and-optional-greeks-exposure-limits-attached-per-method-through-one-owner-approved-under-owner-autonomy-instruction-2026-11-09-cleared-by-the-independent-fable-code-grounded-review-at-ced8611)
- [Locked Path](decisioning/path.csv)
- [MIO queue runbook](plans/mio-parallel/RUNBOOK.md)

## Do not

- Edit the A0010 formulation specs, digests, or Path. Keep the ADR-0313 development seal at `2021-07-01`.
- Open protected economics, forecasts, scores or run logs. Keep 2022–2023 MIO economics sealed until the owner records the three A0010 picks. Do no MIO or data work on 2024+.
- Start a real ADR-0313 arm before its gates. Keep the WSL 6 GB and Windows 2 GB memory reserves, and the C: 3 GB free-space floor.


# RE-ENTRY - index_options

Updated: 2026-11-05 by Claude Opus 5.5. Full-span rerun: forecasts and scores done through 2023; MIO code reviewed; plain WSL MIO running. Full log: `/home/russell/data/index_options/full-span-rerun-20261105/PLAN.md`.

## Now

- **Model.** Zoo winner `fixed_loc`; recipe `b10d67deebb5`: lr 1e-4, dropout 0.11, weight decay 0.045, hidden 64, width 8, 6 epochs, seeds 11/29/47/53/71, linear pool (`quarterly/recipe.json`). 166 names, list hash 8eae0a07.
- **Forecasts.** 17 quarters (2019Q4, 2020Q1-2023Q4) done, scored and pinned (ADR-0298, merged). `check` passes. 2020Q1 rerun under load gave identical hashes. Scores unopened; `table` not run. Path A0008 now holds this recipe and supersedes M53. No 2024+ work (owner).
- **MIO code.** Merged to main (ADR-0297, A0010). Both final lenses clean on cae384c1 (zero Major or Critical), including all 108 parity state combinations with restarts; tests pass. Never run on the Mac or on real files through the queue.
- **WSL MIO.** `mio-wsl/jobs.json`, branch `claude/mio-wsl-run-20261105` c9eef46b: 4 formulations (w1_010_shock10_lp, w1_003_shock10_lp, w1_003_shock10_mad050_lp, nominal_lp). 2019Q4 and 2020Q1 run to their finish; their scheduler was stopped on purpose, so its receipts stay `running`: judge by `result.json`. 2021Q1 and 2021Q2 never started and go to the queue instead. Peak memory 7.2 GB against an 8 GB placeholder.
- **Results location.** `run_root` is on `/mnt/d/full-span-rerun-20261105/mio-wsl/`. Copy closed results into WSL.

## Next

Owner order, 2026-11-05:

1. Confirm 2019Q4 and 2020Q1 closed (`mio-wsl/registries`, `result.json` under their `run_root`). Copy closed results from D: into WSL. Keep `/home/russell/wt/mio-wsl-run-20261105` until then. A document has no resume found: do not kill one mid-run.
2. **Get more space on C first.** With no jobs running, `wsl --shutdown` and move or compact the WSL disk onto D: (owner approved; verified backup first). The WSL disk file grows on C:, which has 11 GB free.
3. **Solve the remaining jobs on WSL and the Mac:** rebuild the Mac RAM disk (`fullspan-ram` is still attached), short worker check on a 1-2 week packet, then one real parity unit (RUNBOOK). Run 2021Q1 and 2021Q2 through the queue with all 9 formulations. For 2019Q4 and 2020Q1, the remaining 5 need an import (new code, review) or a queue re-solve of the 4 done.
4. Owner reviews the 4 selection quarters, picks 3; run those on 2022-2023 unopened (A0010).
5. Later: `quarterly_forecasts table`; 2024-2025 forecasts when the owner lifts the hold.

## Blocked / owner decisions

- Plain WSL results cannot enter the queue (code pins and the 9-method check); decide import or re-solve, or compare outside the tool.
- ADR-0296 (`auto` device, branch `claude/device-auto-20261105`, uncommitted): owner review and nine questions.
- New-file manifest for ADR-0297 to confirm. WSL disk move to D: approved, after a backup; C: has 11 GB free, which limits queue jobs.

## Read first

- `docs/plans/mio-parallel/RUNBOOK.md`; `docs/plans/quarterly-forecasts-runbook.md` (on the forecast branch).
- [Locked Path](decisioning/path.csv), A0010.
- `/home/russell/data/index_options/full-span-rerun-20261105/mio-review/formulation-review.md`.

## Do not

- Do anything with 2024-2025 data; run MIO on 2024+; view final forecasts; open 2022-2023 MIO economics before the 3 picks.
- Read or grep MIO run logs: one agent's grep of the 2022Q1 rules run.log returned five `weekly_decision` lines (values not seen by the main session).
- Put anything with 2024+ outcomes on D:, or anything on the Mac SSD.
- Waive the compute gate; exceed the WSL 6 GB and Windows 2 GB reserves; let C: fall under 3 GB.
- Trust the commit message of c9eef46b on reuse by file pin: it is wrong (see Blocked).
- Merge the forecast branch into the rerun tree. Journal rows on the branches collide at merge: renumber one side.


# RE-ENTRY - index_options

Updated: 2026-11-04 by Claude Opus 5.5. Predictive recipe locked (A0008, ADR-0294); MIO runnable quarters complete; all MIO economics unopened.

## Now

- **Predictive lock.** Four-component M53 with causal quarterly weights; 90-input MLP at fixed epoch 1, no per-fit selection; quantile average of seeds 11/29/47 in the model slot. Post-exposure development on 2020-2023, not validation. Neither market arm blended (seed 11 only) passed. Owner also ruled: promotion and holdout retrain quarterly (A0004), and the warmup is refit at epoch 1 (A0008).
- **Skill (frozen seed 11 at 2/45/1/1, not the locked recipe, which has never been scored).** Beats horizon_empirical and market_cal; versus raw market +0.72% (-0.21, 1.65), carried by 2021. Edge over market_cal fades by year: .84, .77, .33, .25. The MLP adds 0.089% in the blend (bag from existing fits; 60-day block interval includes zero).
- **Exact-recipe caches do not exist yet.** Needed: epoch-1 warmup refits for seeds 11 and 47, seed 11's 8 quarters of 2020-2021, then all blends. The other 40 quarterly fits are already at epoch 1.
- **MIO.** Same three methods on 17 quarters run on 2026-11-04 plus retained 2021Q1, all closed and reviewed. They use the frozen seed 11 forecasts with old epoch pins (23 for 2019Q2-Q4, then 2/45/1/1), so they predate the lock. Stock lists vary by quarter under an exclusion rule whose principle is the owner's; its thresholds were agent-set.
- **Registries.** Prior coverage-v2 at revision 118; linked registry, owner-approved for repeat windows, at revision 40. The 2020Q1 original stays quarantined; use the linked re-run. 2021Q1 stays as run.
- **Not run.** 2019Q1 (no blend history before 2019). 2023Q4 (tail reaches sealed 2024).

- **MIO parallel units (ADR-0297, proposed, uncommitted on `claude/mio-parallel-on-rerun-20261105`).** A Mac or spare WSL worker solves one method of one quarter-arm and returns integer actions plus certificates; WSL re-derives values and replays. Synthetic tests only; no real unit has run; the first one (a parity unit) is an owner go. `mio_worker.py` and `tools/` are proposed. Owner rulings 2026-11-05 applied: per quarter-arm registries, Mac RAM disk exception, trust the Mac (one 1% first-unit parity check); blinded forecasts to workers NOT built; Mac units go to pinned non-blinded arms through 2023Q4 (cut bundles, no 2024+ rows), and the owner-approved policy `owner_selected_fixed_forecasts` feeds them the hash-pinned `fixed_loc` forecasts (synthetic tests only; see ADR-0297). Rests on Path A0003, A0009, A0010. Runbook: `docs/plans/mio-parallel/RUNBOOK.md`.

## Next

- Produce forecast caches for the exact locked recipe, score them against A0005 and A0007 on 2020-2023 (post-exposure), and pin their hash in A0008. Then decide whether to re-run MIO on them.
- Owner decides when to open MIO economics; nothing has been opened.
- Sentinel clip needs an ADR (TorchCDF has no knob): 5 dead IV inputs, no measurable score gain.

## Blocked / owner decisions

- Universe: 68 of 118 names were ranked on data ending 2026-10-02, cut alphabetically at LLY. Results apply only to these survivors; not in the Path, and the owner has not ruled. Scores cover 110 names and 450,563 of 712,556 rows. A point-in-time universe needs a new panel.
- Open MIO economics or not. Holdout stays sealed unless the owner promotes; 2026 sealed forever.
- Whether to replace the MIO stock-exclusion rule with trade-when-quoted plus prepared splits: owner chose to keep it for now.

## Read first

- [Predictive lock](research/distribution-modeling/2026-11-05-m53-predictive-lock.md).
- [Locked Path](decisioning/path.csv).
- [Prior quarterly comparison](research/distribution-modeling/2026-11-04-quarterly-m53-market-comparison-and-2019-mio.md).

## Do not

- Open MIO economics or protected outcomes without the owner; never tail MIO logs, which contain account lines.
- Call 2020-2023 results validation, or select seeds or epochs by score.
- Run concurrent heavy jobs without a RAM budget: an out-of-memory kill hit MIO and a recorder on 2026-11-04. RAM is the limit on this desktop, and WSL writes can grow the disk file on C:.
- Rewrite closed receipts, reset registries, or re-expose a development window in the prior registry.

Evidence: `/home/russell/data/index_options/learning-diagnostics-20261104` (reports), `/home/russell/data/index_options/quarterly-prediction-cache-20261104/2019-extension` (MIO receipts) and `/home/russell/data/index_options/quarterly-prediction-cache-20261104/mio/eligibility-amendment-20261104` (amendments).

## Replaced 2026-11-04: before the predictive lock

# RE-ENTRY - index_options

Updated: 2026-11-04 by GPT-6. WSL source recovery and Mac verification finished; the remaining LLY gap still blocks new MIO. Predictive comparisons are open; MIO economics remain unopened.

## Now

- Original 90-input M53 remains the baseline. All 48 quarterly caches (2020–2023; seeds 11/29/47) and 16 primary native caches are retained. Mature prior labels teach each quarterly model; weights stay fixed within its quarter.
- Owner-opened comparison: primary seed 11 improves weighted CRPS 0.546% versus calibrated market (pointwise 95% CI 0.342%–0.750%), positive in every year. Raw-market gain 0.718% has CI −0.213% to +1.650%; 2022 is worse. Full CRPS versus calibrated market improves 0.429%.
- All 48 score shards passed verification: 450,563 identical events per seed, 110 symbols, 209 expiry clusters. Of 712,556 cached identities per seed, 261,993 lack market eligibility. No refitting, post-outcome selection or protected-outcome access.
- Original MIO: 2 historical quarter executions and 6 stored reports, but only 2021Q1 is admissible (1/16). Its GME chain misses two isolated entry sessions; settlement tails are complete. The 2020Q1 support claim is withdrawn for LLY's 45/62 missing entry sessions; its 3 reports are quarantined. Registry remains inactive at revision 41.
- 2019 extension: 0/4 executed. Q1–Q3 overlap the disposed development packet; Q1/Q2 also have unsupported corporate actions, and Q1 lacks a pre-2019 OOS blend bank. Q4 lacks LLY on all 64 entry and 45 tail sessions. Combined requested coverage remains 1 admissible/20, with 2 historical executions.
- Fresh isolated onboarding on WSL recovered 4,084 LLY records on five pre-Q4 dates; 129 of 134 requested NYSE sessions remain missing. Mac verification passed hashes/schema/identities/calendar and quote-field checks: 3,529 positive noncrossed quotes with underlying. Raw presence does not clear conversion or eligibility. Plain-EOD and specific-expiration diagnostics did not recover the checked missing date.
- Both hosts did real work, using a RAM-only encrypted Mac stream with results saved in WSL. Failed first pilot and Mac-v2 verifier attempts are retained beside successful corrections. The separate recovery terminal was stopped; no unrelated recorder was interrupted.
- Q4 producer contract passed two reviews (90 features, seed 11, pre-2019 monitor's 23 epochs, strictly prior-data weights), but no dispatch lock, fit, cache or MIO followed. It requires its pinned Linux/CUDA runtime. No eligible independent fit/MIO unit remains. RL sizing remains paused.

## Next

- Repair the 129-session LLY gap through source/vendor work; any recovered inputs need separate version review. Do not overwrite old sources, features, closed caches or forecasts. No claim of vendor-wide absence follows from the checked routes.
- Q1–Q3 need an approved bounded disposed-development subinterval re-exposure design; Q1/Q2 need approved mixed/cash-deliverable accounting. Preserve all 115 names and the serial registry lifecycle.
- Keep M53/seed 11 fixed. The exposed retrospective comparison does not promote a recipe or prove tradability; annual M53's older 0.690% result is a different study.
- C: had about 5.4 GB and WSL about 200 GB free after recovery. Compaction is deferred housekeeping, not a prerequisite for WSL work. Check both capacities and shared desktop RAM before future dispatch. No deletion, move, compaction or WSL shutdown occurred.

## Blocked / owner decisions

- A0002–A0005/A0007/A0008 remain binding; Path is unchanged. 2019 stays unranked warmup; COVID stays included. The owner opened only 2020–2023 predictive comparisons.
- Protected 2024–2025 outcomes remain sealed; 2026 stays permanently sealed. Settlement-date availability is retrospective, not historical availability proof. MIO economics stay unopened and policies unranked.
- Registry revision 41 has no closed-result annotation verb: the 2020Q1 correction is additive evidence/current-status qualification, not history mutation. Extra compute cannot clear these data and protocol gates.

## Read first

- [Quarterly comparison, fresh recovery and 2019 limits](research/distribution-modeling/2026-11-04-quarterly-m53-market-comparison-and-2019-mio.md).
- [Prior blinded delivery with correction](research/distribution-modeling/2026-11-04-blinded-quarterly90-cache-and-mio.md).
- [M53 initialization audit](research/distribution-modeling/2026-11-04-m53-initialization-study.md).
- [Locked Path](decisioning/path.csv).

## Do not

- Open MIO economics or protected outcomes, rank 2019 warmup, select seeds by scores, alter frozen weights, or claim all-quarter completion.
- Dispatch parked generators; reset/reimport the registry; silently drop names/dates; fabricate missing data; expand corporate accounting ad hoc.
- Rewrite closed receipts, delete pinned evidence, interrupt other sessions, or move/compact the live WSL disk.

Evidence root: `/home/russell/data/index_options/quarterly-prediction-cache-20261104`; fresh recovery receipts under `2019-extension/lly-recovery-20261104`, plus prior evaluation, producer and coverage-correction reviews. Runtime base db29805e; frozen producer 52ebd89a and MIO c10d597b remain pinned.

## Replaced 2026-11-04: before fresh LLY recovery

# RE-ENTRY - index_options

Updated: 2026-11-04 by GPT-6. Quarterly predictive comparison is open; MIO economics remain unopened. The 2019 extension is blocked, with no new MIO execution.

## Now

- Original 90-input M53 remains the baseline. All 48 quarterly caches (2020–2023; seeds 11/29/47) and 16 primary native caches are retained. Quarterly states/weights are fixed; only mature prior labels teach them.
- Owner-requested comparison: primary seed 11 improves weighted CRPS by 0.546% versus calibrated market (pointwise 95% CI 0.342%–0.750%), positive in all four years. Raw-market gain 0.718% has CI −0.213% to +1.650%; 2022 is worse. Full CRPS versus calibrated market improves 0.429%.
- All 48 score shards passed independent verification: 450,563 identical events per seed, 110 symbols, 209 expiry clusters. Of 712,556 cached identities per seed, 261,993 lack market eligibility. No fitting, post-outcome selection, holdout access or MIO ranking.
- Original MIO has 2 historical quarter executions and 6 stored accounting-attested reports, but only 1 currently admissible quarter of 16: 2021Q1. Its GME chain misses two isolated entry sessions; settlement tails are complete.
- Correction: 2020Q1 support is withdrawn for LLY's persistent chain gap on 45 of 62 entry sessions. Retain its 3 reports as quarantined historical evidence. Original 14 never-executed blocks remain. Registry history is unchanged and inactive at revision 41.
- Requested 2019 extension: 0/4 executed. Q1–Q3 overlap the disposed 2019 development packet; Q1/Q2 also have unsupported corporate actions, and Q1 lacks a pre-2019 OOS blend bank. Q4 lacks LLY on all 64 entry and 45 tail sessions.
- Q4 producer contract passed two independent reviews (90 features, seed 11, pre-2019 monitor's 23 epochs, strictly prior-data weights), but no real fit/cache/MIO ran. No dispatch lock was issued. Existing raw acquisitions cannot fill the LLY gap; drafts predate its blocking amendment.
- Combined request denominator is 20 quarters: 1 admissible, 2 historically executed. MIO policies remain fixed and unranked. The RL sizing service remains paused; this work did not fit or evaluate RL.

## Next

- Genuine bounded LLY source acquisition through onboarding is the first data-repair option. Preserve old source/cache pins and use a separately reviewed new version if recovered.
- Q1–Q3 need an approved bounded disposed-development subinterval re-exposure design; Q1/Q2 need approved mixed/cash-deliverable accounting. Do not reset the registry or filter names to obtain runs.
- Keep M53/seed 11 fixed. This repeatedly exposed retrospective comparison does not promote a recipe or prove tradability; original annual M53's older 0.690% result is a different study.
- C: is constrained by the 874 GB nonsparse WSL disk. D: is a USB HDD with about 1.78 TB free. Most 63 GB DSKit cache objects are hardlinked to retained runs; deleting cache names frees about 7 MB. No storage changes or WSL shutdown were performed. See storage-audit.json.

## Blocked / owner decisions

- A0002–A0005/A0007/A0008 remain binding; Path is unchanged. 2019 stays unranked warmup; COVID stays included. The owner opened only 2020–2023 predictive comparisons.
- Protected 2024–2025 outcomes remain sealed; 2026 stays permanently sealed. Settlement-date availability is retrospective, not proof of historical input availability.
- Registry revision 41 has no closed-result annotation verb: the 2020Q1 correction is additive evidence/current-status qualification, not history mutation.
- Mac is online but no new task ran there. WSL completed the comparison; blocked MIO cannot be solved by additional compute. Windows system cleanup requires administrator access; compaction or relocation requires a planned WSL shutdown with other jobs accounted for.

## Read first

- [Quarterly comparison and 2019 limits](research/distribution-modeling/2026-11-04-quarterly-m53-market-comparison-and-2019-mio.md).
- [Prior blinded delivery with correction](research/distribution-modeling/2026-11-04-blinded-quarterly90-cache-and-mio.md).
- [M53 initialization audit](research/distribution-modeling/2026-11-04-m53-initialization-study.md).
- [Locked Path](decisioning/path.csv).

## Do not

- Open MIO economics or protected outcomes, rank 2019 warmup, select seeds by scores, alter frozen weights, or claim all-quarter MIO completion.
- Dispatch parked 2019 generators; reset/reimport the registry; silently drop names or entry dates; fabricate missing LLY data; expand corporate accounting ad hoc.
- Rewrite original closed receipts, delete pinned evidence, interrupt other sessions, or move/compact the live WSL disk.

Evidence: `/home/russell/data/index_options/quarterly-prediction-cache-20261104`; comparison/evaluation-lock and result review, 2019 design amendment/recovery review, MIO coverage-correction review/disposition, and request-status. Forecast producer 52ebd89a and prior delivery c10d597b remain pinned.

## Replaced 2026-11-04: quarterly comparison follow-up

# RE-ENTRY - index_options

Updated: 2026-11-04 by GPT-6. Blinded quarterly90 forecasts and bounded MIO execution are complete; economic and predictive results remain unopened.

## Now

- Original 90-input M53 remains the prediction baseline. Completed residual, feature, substitution and initialization/removal studies are recorded; no replacement or learned correction is promoted.
- All 48 quarterly90 caches for 2020–2023 and seeds 11/29/47 passed structural verification;16 native seed 11 caches are prepared. 2019 remains unranked warmup trained on 2017–2018; maturity is strictly before each quarter and every learned state stays fixed within it.
- Three frozen MIO policies completed for2020Q1 and2021Q1: six stored standard reports, full 67-day tails, independent accounts, fixed 115 admission and exact replay parity. All six accounting gates/report nodes and serial publication/review are attested; the shared registry is inactive at revision 41.
- MIO coverage is 2/16 requested quarters. Fourteen whole quarters remain blocked by unsupported actions, unresolved resumption/split evidence, root gaps or the protected 2024 tail. No silent name/entry exclusions.
- Forecast candidate 52ebd89a and MIO code 8a23c1da have closed independent reviews. Exact MIO execution lock and final structural delivery receipt are retained under the evidence root below. Two editorial nits remain; no blocking findings.
- The RL sizing service remains inactive at paused_after_first_sizing_scan; no RL fit or evaluation completed in this work.

## Next

- Keep forecast values, new predictive comparisons and MIO economic results unopened until the owner requests their review.
- Further MIO coverage needs a separately reviewed accounting/capability change or exact evidence clearance; preserve whole-quarter gates and full tails.
- Retain original M53 as baseline. New predictive hypotheses must address instability and be frozen before outcome review; previously rejected corrections are not reopened by this cache.
- On RL resume, inspect its existing completed scan evidence before further sizing dispatch; do not reimport 2019.

## Blocked / owner decisions

- A0002–A0005/A0007/A0008 remain binding. The owner authorized this separately named quarterly variant; Path is unchanged. COVID is retained.
- 2024–2025 remains sealed and unexecuted here; no compatible feature-only panel was admitted. 2026 stays permanently sealed.
- Settlement-date availability is a retrospective assumption; panel and corporate-action timing do not establish historical tradability or live production readiness.
- Two of16 MIO quarters are complete; do not describe the other 14 as covered, zero-return, or excluded from the denominator.

## Read first

- [Blinded quarterly90 cache and MIO](research/distribution-modeling/2026-11-04-blinded-quarterly90-cache-and-mio.md).
- [M53 initialization audit](research/distribution-modeling/2026-11-04-m53-initialization-study.md).
- [Eight error corrections](research/distribution-modeling/2026-11-04-m53-error-memory-study.md).
- [Frozen calibration check](research/distribution-modeling/2026-11-04-frozen-cdf-calibration-2020-2023.md).
- [Locked Path](decisioning/path.csv).

## Do not

- Inspect new forecast/economic results, rank MIO policies, open protected outcomes, or claim profitability without a later owner instruction.
- Regenerate imported protocols, reset the shared registry, reimport 2019, alter frozen weights or silently filter corporate-action gaps.
- Remove the pinned producer/execution checkouts or evidence needed to validate cached sources.
- Stop another session's jobs or change reviewed code/test identities while retaining their approvals.

Evidence: `/home/russell/data/index_options/quarterly-prediction-cache-20261104`; see `delivery-verification.json`, `mio/execution-lock.json`, `release-review-reconciliation.json` and `request-status.json`.

# RE-ENTRY - index_options

Updated: 2026-11-03 by GPT-5. Standalone prediction, M53 composition, distribution-shape, and calibration studies are closed: M53 remains unchanged and no correction is accepted.

## Now

- The historical ten-feature Lasso was the strongest standalone learner, ahead of the MLP and matched LightGBM, but ten was selected retrospectively. Nested and rolling selectors did not converge to a stable feature count or identity; Ridge and the bounded Bayesian blend did not establish a stronger standalone model.
- Replacing M53's MLP with Lasso10 did not improve the full blend. A bounded stable-combination search and an Astra complementarity review found no reliable replacement weighting. Original M53 remains the prediction baseline.
- PCA, five direct segmentations, two conditional-scale segments, a conditional mixture, and forward Ridge produced nulls, train/monitor divergence, or annual reversals. These families are closed unless a materially different preregistered hypothesis is proposed.
- The 2017–2019 outcome distribution is heavy-tailed and negatively skewed; Student-t was the best of three simple descriptive families across all eight DTE bands. M53 is a flexible CDF blend and is not restricted to that family.
- A global 21-knot calibration map learned before 2020 added no demonstrated benefit on 449,498 matched 2020–2023 forecasts: primary score -0.0356% versus M53, 0/4 winning years and 0/8 winning DTE bands. Both final independent lenses passed with zero findings. No core, config, source forecast, Path, MIO, or production behavior changed.
- The RL sizing service remains inactive at paused_after_first_sizing_scan; no RL fit or evaluation completed.

## Next

- Retain unchanged M53 for prediction research; do not add the static calibration map, Lasso10 substitution, PCA, or tested coarse segments.
- If calibration is revisited, generate genuinely causal earlier out-of-sample forecasts from 2017 onward and preregister a time-stability test. Do not use in-sample historical predictions as evidence.
- Any new standalone learner needs a distinct hypothesis and frozen validation procedure that addresses feature and forecast instability before protected-window discussion.
- On RL resume, inspect its completed scan evidence before dispatching remaining sizing configurations serially; do not reimport 2019.

## Blocked / owner decisions

- A0002–A0005 and A0008 remain binding. The 2020–2023 results were previously inspected development evidence, not fresh confirmation; 2024–2025 and 2026 remain sealed.
- No empirical selector proved the historical ten-feature choice optimal. Small standalone gains and unstable annual signs remain the central limitation.
- No learned M53 correction or standalone replacement is promoted. Matching a pooled CDF does not establish conditional calibration.
- Full-universe RL action exploration and storage remain practical risks; the 128-step smoke is infrastructure evidence only.

## Read first

- [Frozen calibration check, 2020–2023](research/distribution-modeling/2026-11-04-frozen-cdf-calibration-2020-2023.md).
- [Distribution shape by DTE](research/distribution-modeling/2026-11-04-dte-distribution-audit.md).
- [Stable M53 combination](research/distribution-modeling/2026-11-03-m53-stable-combination.md).
- [Lasso/Ridge stability and timing](research/distribution-modeling/2026-11-03-ridge-lasso-stability-timing.md).
- [Decisioning path](decisioning/path.csv).

## Do not

- Extend the rejected static calibration, direct M53 heads, PCA, or tested segmentation families without a distinct approved protocol.
- Open protected 2024–2025 or 2026 outcomes, reinterpret reused development years as confirmation, or claim profitability.
- Reimport 2019, rescore frozen source forecasts, change the locked Path, stop another session's job, or modify reviewed source/test blobs.

---

## Archived 2026-11-03 after standalone prediction and CDF calibration audit

# RE-ENTRY - index_options

Updated: 2026-11-03 by GPT-5. The ten-method M53 search is closed: a narrow `rn_median` signal won F3/F4 but reversed in F5, so no correction is accepted.

## Now

- Ten causal M53 correction methods—five direct segmentation designs, two conditional-scale heads, one conditional normal-mixture head, PCA, and a two-step forward ridge—are fully ranked with exact nulls. Evidence: research/distribution-modeling/2026-11-03-m53-ten-method-causal-search.md.
- The only forward-selection lead was `rn_median + chain_log_curvature25`: +0.1268% F3/2021 and +0.3535% F4/2022, but -0.1493% F5/2023. Its one-feature prefix repeats the annual reversal. This is not stable learned lift or a promotion candidate.
- Earlier residual-head, PCA, and coarse-regime screens remain superseded context, not model candidates. No source forecast, panel, decision-path row, or sealed 2024–2025 holdout changed.
- The RL sizing service is inactive; its plan reports paused_after_first_sizing_scan. No RL fit or evaluation has completed.

## Next

- Do not extend direct M53 location heads, PCA, or the tested coarse segmentation/shape operators. Any new proposal needs a distinct preregistered correction target/operator and annual F3–F5 sign-consistent evidence before promotion discussion.
- On RL resume, inspect its completed scan evidence and then review/close the claim before dispatching remaining sizing configurations serially.
- Queue: /home/russell/data/index_options/rl-full-universe-20261102/logs/dimensions-plan.json and the first assignment. The 2019 training import is already done; do not reimport it.

## Blocked / owner decisions

- A0002–A0005 and A0008 remain binding. This is exploratory evidence only; M53 is unchanged and no learned correction is promoted.
- Full-universe action exploration and storage remain practical risks. The 128-step smoke is infrastructure evidence only; no learning or profit conclusion is supported.
- Preserve all 212 names, three methods, seeds 11/29/47, saved forecasts without rescoring, completed-MIO reuse, Q2-Q4 baseline matches and Q4 eligibility-v2.

## Read first

- [Ten-method causal search](research/distribution-modeling/2026-11-03-m53-ten-method-causal-search.md).
- [Prior residual-head screen](research/distribution-modeling/2026-11-03-m53-causal-forward-selection.md).
- [Decisioning path](decisioning/path.csv).
- [Dimensions ADR and review lock](../../../docs/architecture/decision-log.md).

## Do not

- Stop another session's active job, extend the rejected M53 correction search, or treat a screen-log message as a completed cohort.
- Reimport 2019 data, rescore forecasts, open protected windows, fit/evaluate before stated gates, or claim profitability.
- Change reviewed source/test blobs, the locked path, or another session's worktree.

---

## Archived 2026-11-03 after ten-method M53 causal signal search

# RE-ENTRY - index_options

Updated: 2026-11-03 by GPT-5. The M53 causal residual-head, PCA, and regime screens are closed: no stable learned correction was found.

## Now

- Direct M53 residual-head forward selection stopped after its first train--validation divergence. Among 46 quote-time Theta/market/lifecycle candidates, rn_median improved 2021 by only 0.0136%; its frozen 2022--2023 score was 0.0851% worse than M53. Evidence: research/distribution-modeling/2026-11-03-m53-causal-forward-selection.md.
- A new causal PCA and three-way-regime screen also found no transferable learned signal. The best-looking 1-PC head improved its historical monitor 0.7597% but was 0.4705% worse in 2021. All 12 regimes selected maximum shrinkage; the null M53 head wins. No F4/F5 candidate evaluation occurred. Evidence: research/distribution-modeling/2026-11-03-m53-causal-pca-segmentation.md.
- Reviewed implementation candidate fb84644836f6f3c37ee1dad17a92838cd8317ee8 has fresh authority and integration passes (C0/M0/Minor0/Nit0). Evidence-only lock: f699f451fb7bdd170fbb9377ed7b39ed4ed963ed; reviewed source/test blobs remain unchanged.
- The RL sizing service is inactive; its plan reports paused_after_first_sizing_scan. No RL fit or evaluation has completed.

## Next

- Do not add more feature-compression, coarse segmentation, or direct M53 location-head variants. A later learning study needs a separately scoped target or correction operator and must show a positive 2021 effect before any later-fold testing.
- On RL resume, inspect its completed scan evidence and then review/close the claim before dispatching remaining sizing configurations serially.
- Queue: /home/russell/data/index_options/rl-full-universe-20261102/logs/dimensions-plan.json and the first assignment. The 2019 training import is already done; do not reimport it.
- After all-date bounds, freeze a meaningful PPO budget, run exact-recipe feasible reset probes, then the nine fits and 27 frozen-policy quarter evaluations.

## Blocked / owner decisions

- No learned M53 correction is accepted from this feature pool. This is exploratory evidence only; A0002--A0005 and A0008 remain binding and no method is promoted.
- User authorized delivery and cleanup of the reviewed implementation while the empirical comparison remains paused/incomplete. Parent will fast-forward and push the accepted candidate and remove task branches with expected-head checks only after verifying their state.
- Full-universe action exploration and storage remain practical risks. The 128-step smoke is infrastructure evidence only; no learning or profit conclusion is supported.
- Preserve all 212 names, three methods, seeds 11/29/47, saved forecasts without rescoring, completed-MIO reuse, Q2-Q4 baseline matches and Q4 eligibility-v2.

## Read first

- [M53 PCA and segmentation screen](research/distribution-modeling/2026-11-03-m53-causal-pca-segmentation.md).
- [M53 residual-head screen](research/distribution-modeling/2026-11-03-m53-causal-forward-selection.md).
- [Dimensions ADR and review lock](../../../docs/architecture/decision-log.md).
- [Reviewed candidate and packet inventory](../configs/rl-full-universe-20261102/inventory.json).
- [Decisioning path](decisioning/path.csv).

## Do not

- Stop another session's active job, extend a stopped M53 screen, or treat a screen-log message as a completed cohort.
- Reimport 2019 data, rescore forecasts, reopen completed MIO results, read protected windows, fit/evaluate before stated gates, or claim profitability.
- Change reviewed source/test blobs, the locked path, or another session's worktree.

---

## Archived 2026-11-03 after causal M53 PCA and segmentation screen

# RE-ENTRY - index_options

Updated: 2026-11-03 by GPT-5. M53 residual-head screen closed: no stable learned correction in the bounded causal pool.

## Now

- A causal, no-intercept Ridge location head on frozen M53 stopped after the first train--validation divergence. Among 46 quote-time Theta/market/lifecycle candidates, `rn_median` improved 2021 by only 0.0136%; its frozen 2022--2023 score was 0.0851% worse than M53. The diagnostic second addition improved fit/2021 while worsening the chronological monitor 0.2551%. Evidence: `docs/research/distribution-modeling/2026-11-03-m53-causal-forward-selection.md`; no Path, source, input, forecast, or sealed holdout changed.
- Reviewed implementation candidate `fb84644836f6f3c37ee1dad17a92838cd8317ee8` has two fresh final passes: authority and integration, both C0/M0/Minor0/Nit0. Evidence-only lock: `f699f451fb7bdd170fbb9377ed7b39ed4ed963ed`; reviewed source/test blobs remain unchanged.
- The RL sizing service is inactive; its plan reports `paused_after_first_sizing_scan`. No RL fit or evaluation has completed. The earlier `max_features=1` discovery reset was infeasible and cannot authorize fitting.

## Next

- Do not extend the rejected residual-head prefixes. A later learning study needs a separately scoped target or operator, then a new causal protocol; this screen did not establish a promotable learned signal.
- On RL resume, inspect its completed scan evidence and then review/close the claim before dispatching the remaining sizing configurations serially.
- Queue: `/home/russell/data/index_options/rl-full-universe-20261102/logs/dimensions-plan.json` and the first assignment. The 2019 training import is already done; do not reimport it.
- After all-date bounds, freeze a meaningful PPO budget, run exact-recipe feasible reset probes, then the nine fits and 27 frozen-policy quarter evaluations.

## Blocked / owner decisions

- No learned M53 correction is accepted from this feature pool. This is exploratory evidence only; A0002--A0005 and A0008 remain binding and no method is promoted.
- User authorized delivery and cleanup of the reviewed implementation while the empirical comparison remains paused/incomplete. Parent will fast-forward and push the accepted candidate and remove task branches with expected-head checks only after verifying their state.
- Full-universe action exploration and storage remain practical risks. The 128-step smoke is infrastructure evidence only; no learning or profit conclusion is supported.
- Preserve all 212 names, three methods, seeds 11/29/47, saved forecasts without rescoring, completed-MIO reuse, Q2-Q4 baseline matches and Q4 eligibility-v2.

## Read first

- [M53 residual-head screen](research/distribution-modeling/2026-11-03-m53-causal-forward-selection.md).
- [Dimensions ADR and review lock](../../../docs/architecture/decision-log.md).
- [Reviewed candidate and packet inventory](../configs/rl-full-universe-20261102/inventory.json).
- [Saved Q2-Q4 MIO report](reports/mio-2021q2-q4-walkforward-20261101/README.md).
- [Decisioning path](decisioning/path.csv).

## Do not

- Stop another session's active job, extend the stopped feature screen, or treat a screen-log message as a completed cohort.
- Reimport 2019 data, rescore forecasts, reopen completed MIO results, read protected windows, fit/evaluate before the stated gates, or claim profitability.
- Change reviewed source/test blobs, the locked path, or another session's worktree.

---


## Archived 2026-11-03 after causal M53 residual-head screen

# RE-ENTRY - index_options

Updated: 2026-11-02 by GPT-6 Luna. Delivery is authorized; full-universe sizing and the comparison remain incomplete.

## Now

- Reviewed implementation candidate `fb84644836f6f3c37ee1dad17a92838cd8317ee8` has two fresh final passes: authority and integration, both C0/M0/Minor0/Nit0. Evidence-only lock: `f699f451fb7bdd170fbb9377ed7b39ed4ed963ed`; reviewed source/test blobs remain unchanged.
- At the wrap check, `rl-full212-dims-train-shock-20261102-220921.service` was active (PID 161771), claim `ff49f407-d723-4528-b849-049ca6e95c35`, registry revision 25, with 15 screen-log messages. These are not completed cohorts. The 4,620,099,584-byte reading is systemd cgroup `MemoryPeak`, not process RSS, below the 5 GiB cap. Owner pause is saved in `dimensions-plan.json`; heartbeat is PAUSED.
- No RL fit or evaluation has completed. The earlier `max_features=1` discovery reset was infeasible and cannot authorize fitting. Parent will verify delivery after this docs commit; no push or cleanup is claimed here.

## Next

- Preserve the active worktree temporarily until the sizing process exits. On resume, inspect its service, logs and claim; verify the attested completion, then review/close the claim and run the remaining five of six sizing configs serially. Future resume may need to recreate the same worktree path at the merged commit.
- Queue: `/home/russell/data/index_options/rl-full-universe-20261102/logs/dimensions-plan.json` and the first assignment. The 2019 training import is already done; do not reimport it.
- After all-date bounds, freeze a meaningful PPO budget, run exact-recipe feasible reset probes, then the nine fits and 27 frozen-policy quarter evaluations.

## Blocked / owner decisions

- User authorized delivery and cleanup of the reviewed implementation while the empirical comparison remains paused/incomplete. Parent will fast-forward and push the accepted candidate, remove task branches with expected-head checks, and retain this active worktree until the scan finishes; these actions are pending verification.
- Full-universe action exploration and storage remain practical risks. The 128-step smoke is infrastructure evidence only; no learning or profit conclusion is supported.
- Preserve all 212 names, three methods, seeds 11/29/47, saved forecasts without rescoring, completed-MIO reuse, Q2-Q4 baseline matches and Q4 eligibility-v2.

## Read first

- [Dimensions ADR and review lock](../../../docs/architecture/decision-log.md).
- [Reviewed candidate and packet inventory](../configs/rl-full-universe-20261102/inventory.json).
- [Saved Q2-Q4 MIO report](reports/mio-2021q2-q4-walkforward-20261101/README.md).
- [Decisioning path](decisioning/path.csv).

## Do not

- Stop the active sizing service, launch another job before checking resources and registry, or treat screen messages as completed cohorts.
- Reimport 2019 data, rescore forecasts, reopen completed MIO results, read protected windows, fit/evaluate before the stated gates, or claim profitability.
- Change reviewed source/test blobs, the locked path, or another session's worktree.

---

## Archived 2026-11-02 before user-authorized delivery pause

# RE-ENTRY - index_options

Updated: 2026-11-02 by GPT-6 Luna. Full-universe sizing is active; comparison remains incomplete.

## Now

- Implementation candidate `fb84644836f6f3c37ee1dad17a92838cd8317ee8` has two fresh final passes: authority and integration, both C0/M0/Minor0/Nit0. Evidence-only lock: `f699f451fb7bdd170fbb9377ed7b39ed4ed963ed`; reviewed source/test blobs remain unchanged.
- At the 22:24 UTC check, sizing service `rl-full212-dims-train-shock-20261102-220921.service` was active (PID 161771), claim `ff49f407-d723-4528-b849-049ca6e95c35`, registry revision 25, with 8–9 screen-log messages. At the later wrap check it had 12 screen-log messages; these are not completed cohorts. The 4,585,426,944-byte reading is systemd cgroup `MemoryPeak`, not process RSS, and remains under the 5 GiB cap. The owner pause is saved in `dimensions-plan.json`; its heartbeat is PAUSED.
- No RL fit or evaluation has completed. The old `max_features=1` discovery reset was infeasible and cannot authorize fitting.

## Next

- On resume, inspect this service, its logs, and the live claim before dispatch. Do not kill the active process. Verify its attested completion, then review/close the claim and run the remaining five of six sizing configs serially.
- Queue: `/home/russell/data/index_options/rl-full-universe-20261102/logs/dimensions-plan.json` and the first assignment. The 2019 training import is already done; do not reimport it.
- After all-date bounds, freeze a meaningful PPO budget, run exact-recipe feasible reset probes, then the nine fits and 27 frozen-policy quarter evaluations.

## Blocked / owner decisions

- The saved MIO quarterly comparison is incomplete; preserve unmerged task branch `codex/rl-full-universe-pilot-20261102` and the active worktree. Resume at the recorded scan.
- Full-universe action exploration and storage remain practical risks. The 128-step smoke is infrastructure evidence only; no learning or profit conclusion is supported.
- Preserve all 212 names, three methods, seeds 11/29/47, saved forecasts without rescoring, completed-MIO reuse, Q2-Q4 baseline matches and Q4 eligibility-v2.

## Read first

- [Dimensions ADR and review lock](../../../docs/architecture/decision-log.md).
- [Reviewed candidate and packet inventory](../configs/rl-full-universe-20261102/inventory.json).
- [Saved Q2-Q4 MIO report](reports/mio-2021q2-q4-walkforward-20261101/README.md).
- [Decisioning path](decisioning/path.csv).

## Do not

- Stop the active sizing service, launch another job before checking resources and registry, or treat screen messages as completed cohorts.
- Reimport 2019 data, rescore forecasts, reopen completed MIO results, read protected windows, fit/evaluate before the stated gates, or claim profitability.
- Change reviewed source/test blobs, the locked path, or another session's worktree.

---

## Archived 2026-11-02 before full-universe sizing pause

# RE-ENTRY - index_options

Updated: 2026-11-02 by GPT-6 Luna. ADR-0278 amendment synthetic RL implementation is reviewed and wrapped.

## Now

- Reviewed candidate `4d64f3f663446b08934f5fd05facbed5ed4f194d`; evidence checkpoint `188b71409fa9d951346a140a6fefb41935ebd9aa`. Two fresh Luna lenses: C0/M0, one disclosed deferred Minor (public MAD helper accepts nonsimplex inputs).
- Synthetic only: one-entry-to-expiry PPO smoke, 32 CPU steps, pinned SB3 restore, deterministic paired MIO validation and saved episode artifact. No real-data training, replay, or profitability conclusion.
- Checks: 996 affected functional passes / 30 skips and four docs checks; focused RL module 24 passed. Baseline purity failure and five lint findings reproduce unchanged on base; no full suite ran.
- Prior Q2-Q4 reports and memo remain unchanged and are archived below.

## Next

- Before empirical work, pin frozen predictive inputs, the method/config and dates, and an approved paired-study packet. Obtain separate owner approval before any real-data fit or comparison.

## Blocked / owner decisions

- No unresolved Critical or Major findings. The direct `MeanAbsoluteDeviation` nonsimplex-input Minor is deferred for a separately reviewed generic validation fix.
- No real-data or protected-window use is authorized by this synthetic integration.

## Read first

- [ADR-0278 amendment and review evidence](../../../docs/architecture/decision-log.md).
- [Synthetic RL pipeline](../configs/rl-entry-synthetic.json).
- [Prior Q2-Q4 reports](reports/mio-2021q2-q4-walkforward-20261101/README.md).
- [Prior Q2-Q4 execution memo](memos/2026-11-01-mio-q2-q4-walkforward.md).
- [Archived previous lane note and delivery context](../../../docs/archive/re-entry/index_options.md).

## Do not

- Read sealed or protected market outcomes, run real-data fits/replays, or make a profitability claim.
- Change locked Path A0001-A0008, other sessions' worktrees, prior reports, source evidence, or live recorders.
- Fix the deferred MAD Minor inside this reviewed candidate.

## Archived 2026-11-02 before synthetic RL integration wrap

# RE-ENTRY - index_options

Updated: 2026-11-01 by GPT-6 Astra; wrapped by Claude Opus 5.5. Q2-Q4 2021 evaluation and execution memo complete.

## Now

- All three accepted methods completed Q2, Q3 and Q4 with attested close receipts and replay parity. Nine standard reports plus combined evaluation and memo are complete; all 63 accounting/report gates passed.
- Final output candidate `6b795948` passed fresh sequential correctness/accounting and integration/provenance reviews, both C0/M0. Source/config candidate `ae2c9f98` and CDF candidate `159ce6aa` retain their prior closed reviews; all 270 runtime pins and 34 prior configs remain unchanged.
- Fully settled gains occurred only for Q2 shock (+$1,853.85) and Q4 nominal (+$19,190.15). All three Q3 methods lost. Q4 nominal won 2 of 25 books; one COST book contributed +$22,287.10. No method was positive in every quarter.
- Accounts reset separately each quarter with $16,000 total deposits. Marked quarter-end and fully settled cohort results are distinct; do not compound quarterly returns. Q2 W1's positive quarter-end mark became a settled loss.
- Corrected fits selected 46/96 and 36/86 epochs with patience 50 / max 150; fresh final fits 46/36/36. Q4 includes mature Q3 labels but Q3/Q4 never choose epochs. M53 is refitted before each quarter and frozen during it. No separate formal M53 HPO; selection among 67 methods on 2020-2023 makes these retrospective development results.
- Q4 alone uses owner-approved public-notice spinoff eligibility, excluding 122 paired IBM/O candidates with existing JSON filters while preserving full quote/basis history. Original Q2/Q3 eligibility differs. All original/failed attempts and exposure history remain retained.
- Registry revisions 16 (original), 6 (tail failure), 6 (eligibility success), none with an active claim. Each completed quarter was published and reviewed once. Failed Q4 attempts were abandoned once. Never repeat dispositions.
- Disk investigation identified repeated quote indexes; verified hardlink dedup recovered about 34 GiB inside WSL. Lossless Windows compression provided headroom. VHDX compaction was not performed; live recorders were preserved.
- Durable delivery: `/home/russell/data/index_options/mio-2021h2-walkforward-20261101/coverage-v2/delivery`. The main push and cleanup receipts are written after this commit to `delivery/wrap-receipt.json` and the parent `continuation.json`. Original absolute source paths can be restored from the reviewed Git candidate.

## Next

- Requested evaluations, reports and memo are complete. No further simulation is scheduled by this task after wrap.
- Future work needs a separately scoped decision: earlier 2019/Q1 coverage remains truncated; arbitrary date-change preparation/reporting is not yet one automatic entrypoint.

## Blocked / owner decisions

- None for this completed retrospective evaluation. No live deployment or fresh holdout approval is implied.
- Storage, outside this task: the WSL VHDX is still uncompacted (about 812 GiB logical; C: free was about 10 GiB on 2026-11-01). Compaction needs administrator approval and a recorder pause.
- Nonblocking backlog: generic report 14 sessions means 14 decision dates (actual quarter coverage 63/64/64); unsettled-label regression fixture enhancement; Q4 selection hash names a wrapper with the actual summary hash nested. Storage timestamp corrected to 15:09 UTC.

## Read first

- [Combined evaluation and all nine reports](reports/mio-2021q2-q4-walkforward-20261101/README.md).
- [Execution and correction memo](memos/2026-11-01-mio-q2-q4-walkforward.md).
- [Final output review lock](reports/mio-2021q2-q4-walkforward-20261101/final-output-review-lock.json).
- [Training and protocol evidence](reports/mio-2021q2-q4-walkforward-20261101/protocol-evidence.json).
- [Approved Q4 source review](reports/mio-2021q2-q4-walkforward-20261101/q4-eligibility-v2-review-lock.json).
- [Decision log](../../../docs/architecture/decision-log.md): ADR-0288 and its implementation evidence.
- [Archived handoffs](../../../docs/archive/re-entry/index_options.md): previous storage/Q1/Q2 lane notes.

## Do not

- Reopen completed claims, overwrite failed evidence, read protected 2024+ price/outcome data, or claim 2021 was a fresh holdout.
- Change Path A0002/A0003/A0008, other sessions' checkouts, raw/model artifacts, exposure registries or live recorders.
- Purge necessary source/caches or interrupt WSL for compaction. Only the finished contained task branch/checkout is eligible for this wrap cleanup.

---

## Archived 2026-11-01: completed Q2-Q4 evaluation wrap

# RE-ENTRY - index_options

Updated: 2026-10-31 by GPT-6 Astra. ADR-0288 split-aware Q2 replay code and source are reviewed; market execution waits for physical disk space.

## Now

- ADR-0288 (owner approved) maps TTD's 2021-06-17 OCC 10:1 option split across the shared ledger, funded account, shock, marks and settlement. Original entry credit, fees and contract counts stay audited; active terms convert before daily activity. Nonstandard events refuse.
- Frozen candidate `85e9187e` from base `978d72fa`; economic code snapshot `e5a01d9d` at `/home/russell/data/index_options/mio-2021q2-split-aware-20261031/code4`. Source registration and a distinct exploratory Q2 run document are under `children/index_options/configs/mio-2021q2-top3-frozen2019-20261030/`.
- OCC memo #48744 PDF is onboarded with SHA-256 `c30f23c4...`; checked event `426cb918...`, source manifest `2629156d...`. Pinned archive proves June 16 old strike 610/factor 0.1, June 17 live strike 61/factor 1.0 and unquoted old 610.
- Candidate plan `60d71e21...` is runnable under code4; 402 focused tests and diff check passed. Independent final lenses `q2_final_correctness` and `q2_final_integration`: C0/M0/minor0 each. Actual Q2 market replay has not run.
- Shared exposure registry revision 102, active none. An unused readiness freeze advanced revision 101 to 102; refresh/freeze immediately before any new claim. Previous Q2 claim `aa3fab17...` remains `abandoned_exposed`; original failed run is immutable.
- ADR-0285 storage fix remains on main: about 34 GiB of duplicate SQLite indexes deduplicated inside WSL, future indexes reuse verified cache. Windows `ext4.vhdx` remains about 870 GB; C: has about 3.3 GiB free.

## Next

- When Administrator access and recorder shutdown are available, offline compact the WSL VHDX and verify Windows C: free space. Do not interrupt the 24/7 pmquant recorder just to compact.
- Recheck matching processes and registry, then launch only the new split-aware Q2 development document from code4 with adequate Windows headroom. Verify attested close receipt, all three methods, replay parity, cash/fees/reserve and report each account separately.

## Blocked / owner decisions

- Owner cannot approve UAC now. Physical VHDX compact and the Q2 run remain pending; no development claim or new market read was made in this handoff.
- Ruff reports seven pre-existing D102/E731/E702 findings in touched files; no new lint defect was identified.

## Read first

- ../../../docs/architecture/decision-log.md — ADR-0288 and its implementation evidence.
- ../configs/mio-2021q2-top3-frozen2019-20261030/run-mio-top3-2021q2-split-aware-exploratory-20261031.json — new Q2 document.
- ../../../docs/skills/wrap.md and ../../../docs/skills/mio-report.md — integration and MIO reporting workflow.
- ../../../docs/archive/re-entry/index_options.md — previous storage/Q1 handoffs.

## Do not

- Resume old Q2 queue or claim, repeat Q1 or 2019 fits, rewrite source/failed evidence, read protected 2024+ data, or force WSL sparse conversion.
- Change Path A0002/A0003/A0008, other sessions' worktrees, or the live recorder without a safe shutdown window.

---

## Archived 2026-10-31 before split-aware Q2 handoff

# RE-ENTRY - index_options

Updated: 2026-10-31 by GPT-6 Astra. ADR-0285 quote-index storage repair reviewed and integrated on main.

## Now

- Disk cause: 2,066 repeated `artifacts/mio-quotes/*.sqlite` paths occupied about 46.4 logical GiB. A verified one-time hardlink pass recovered about 34 GiB inside WSL without removing completed evidence. The writer is fixed to reuse a verified index before another large build.
- Reviewed code candidate `49946bcbbb130a639268144d24dc76a31a0c9299` from base `802cf5ba`: optional XDG/home SQLite cache, full verified source/predicate/validator/code/dependency identity, portable code pins, embedded input key, post-scan source hash, validator replay, atomic hardlink reuse, cache I/O fallback and page-cache eviction. Run-local paths and SHA checks stay intact.
- Final independent correctness and integration lenses: C0/M0/m0/n0 each. Focused checks: 124 core/onboarding, 69 MIO, 4 docs tests; Ruff and `git diff --check` passed. No real market or protected-data execution.
- Windows C: had about 7 GiB free at this handoff. WSL has 224 GiB free internally; `ext4.vhdx` remains 869,610,291,200 bytes. `fstrim` did not return blocks to Windows.
- Q1 top-three amended replay remains complete and reviewed: 61 sessions and 13 decisions per account, three standardized reports and exact CSV mirror. Original failed receipt and final receipt `ce39e206...` remain immutable; Q1 stress was not run. Registry revision 70 is inactive; never repeat disposition.

## Next

- Reclaim Windows space with an offline VHDX compact after recorders and WSL can stop, using elevated Windows maintenance. Verify C: free space afterward. The current execution policy blocked a DiskPart probe; WSL sparse conversion also refused with a corruption warning, so do not force it.
- New MIO runs can fast-hit the cache; the first new input still needs full temporary build space. No market run is implied by this storage work.

## Blocked / owner decisions

- Physical C: recovery remains pending offline compact. Unique cache blobs persist after the last run is removed and may need later offline retention cleanup.
- Cooperative local/WORM snapshot trust boundary: coordinated hostile same-user rewriting of both a blob and its manifest, or source replacement and restoration during one scan, is outside the check.

## Read first

- ../../../docs/architecture/decision-log.md — ADR-0285 and review ledger.
- memos/2026-10-30-mio-2021q1-top3.md — existing Q1 run and report evidence.
- reports/mio-standard-2021q1-top3-20261030/README.md — report and CSV mirror.
- ../../../docs/skills/wrap.md — integration and handoff procedure.

## Do not

- Rerun completed Q1 or 2019 fits, M53, MIO or stress; repeat registry publication/disposition; mutate source evidence or original failure.
- Change Path A0003/A0008, market protocol, TDD, other sessions' worktrees/branches or force WSL sparse conversion.

---

## Archived 2026-10-31 before quote-index storage wrap

# RE-ENTRY - index_options

Updated: 2026-10-30 by GPT-6 Astra. Q1 top-three amended replay and standardized reports complete and delivered.

## Now

- User-selected broad212 top three by 2019 net profit: w1_003_shock10_lp, nominal_lp, w1_003_lp. New separate 2021-01-04..2021-03-31 accounts, 61 sessions/13 decisions each.
- Frozen selected_mlp64_s29 base fit/early-stop labels settle by end-2019; causal M53 forecasts verified. No 2020 fit labels, HPO, provider pull, new stress or protected 2024+ data.
- First Q1 MIO receipt failed all three after four weeks on GME projection QUADPACK roundoff at tolerance1e-8. Published failure remains immutable and exposed. Owner approved narrow tolerance1e-6 amended replay with no ADR; all11,196-group read-only sweep passed below payoff gate. Reviewed runtime candidate c0e5bc6d; two independent C0/M0/m0/n0 lenses and26 focused tests.
- Amended replay receipt ce39e206... is complete=true, three completed methods and exact recorded replay. Independent cash, holdings, reserve, funding, settlement, fee and P&L checks cover each account day. Net marked P&L after fees: -$107.50, -$3,827.85, -$207.55 in requested order.
- Existing comparison and protocol review disposed the new claim once. Shared exposure registry revision70 inactive; new claim reviewed_closed; failed prior claim retry_superseded_exposed. Never repeat disposition.
- Report-only JSON report-top3-2021q1-amended-replay.json completed all31 nodes. All21 totals checks and 3x61 daybooks pass; three HTML/Markdown/CSV reports and four exact saved-field exports mirrored at docs/reports/mio-standard-2021q1-top3-20261030/ (40 indexed files). Source result and receipt SHA ce39e206....
- Two fresh report lenses: correctness C0/M0/m0/n0, integration C0/M0/m0/n1 (duplicate stress caveat deferred). Config SHA51f62c10, mirror index SHAa21adf37. Detailed retained reviews in /home/russell/data/index_options/mio-2021q1-top3-20261029/reviews.
- Durable state: /home/russell/data/index_options/mio-2021q1-top3-20261029/state.json. Original 2019 MIO, stress and report/skill outputs remain complete and unchanged.

## Next

- Use the distinct report mirror to inspect the three marked results and daily books. Q1 stress was not run.
- Owner interpretation of the completed Q1 evidence; no further market run is implied.

## Blocked / owner decisions

- No unresolved in-scope Critical/Major review finding.
- Reporter event charts value open books at cost; saved marked curve/profit are authoritative. Daily refused-order selected-contract count may be reduced at fill stage; exact selected_quantity and filled_quantity are in orders-and-fills.csv.
- Integration review Nit: Q1 stress caveat repeats in summaries; editorial, no financial effect. Browser pixel layout was not checked; HTML structure, anchors, Markdown and CSVs were inspected.

## Read first

- memos/2026-10-30-mio-2021q1-top3.md - source, failure/amendment, run, report and review evidence.
- reports/mio-standard-2021q1-top3-20261030/README.md - GitHub report navigation and saved-field exports.
- ../configs/mio-2021q1-top3-20261029/request-contract.json - bounded owner request.
- ../../../docs/skills/mio-report.md - canonical run/report procedure.

## Do not

- Rerun completed Q1 or 2019 fits, M53, MIO or stress; repeat registry publication/disposition; mutate original failure or source evidence.
- Change Path A0003/A0008, TDD, viewer, other sessions' worktrees/branches or Claude.
- Present generic comparison 'development' as the actual permit. It is amended_replay; Q1 execution stress is unrun.

## Archived 2026-10-30 before Q1 top-three wrap

# RE-ENTRY - index_options

Updated: 2026-10-29 by GPT-6 Astra. Standardized reports and reusable MIO skill complete.

## Now

- ADR-0281/0282 sizing runtime remains locked at 922b53d0: single-leg capacity clipping and intact whole-ratio multi-leg sizing; no economic/runtime edits in this follow-through.
- Both 2019 available-size cohorts completed four methods, 53 decisions and 252 account days each with exact recorded replay. Original accounting verification and registry disposition are complete; registry revision 59 inactive. Never repeat disposition.
- Eight exact zero-shock controls and 48 stressed cases completed; 56 cases and 14,112 daily rows published at 71f9b8a9. Original v4 source/config/output pins remain unchanged.
- Claude ADR-0283 reporter wrapped/merged at 63949a8a. Its user-owned worktree/branch/session are preserved.
- Report/skill candidate 84eb370c has fresh correctness/authority and integration/test-quality reviews at C0/M0; skill validator and four documentation checks pass.
- Two v2 report-only JSONs reuse the completed results. All 82 nodes and eight totals gates passed. All 2,016 daily rows, 53 decisions/account, authoritative figures, individual trade totals and stress links were independently checked. No new MIO/stress/refit/provider runs.
- Reports: reports/mio-standard-2019-available-size-20261029/README.md. Eight summaries/HTML, daily ledgers, decisions, refusal detail and 113 byte-identical generated/source files, plus artifact index. Every control's detailed option legs/expiries are linked.
- Canonical skill: docs/skills/mio-report.md at repository root. Installed byte-identically at C:/Users/russe/.codex/skills/mio-report/SKILL.md. Accepts MIO method(s), cohort and date ranges; explicit predictive override wins, otherwise prior accepted selected model/fold pins.
- Current predictive example: saved selected_mlp64_s29 H1/H2 outputs. No new ranking, fit or claim that original producer receipts attested output bytes.
- Durable state: /home/russell/data/index_options/mio-2019-available-size-20261029/state.json.report_skill_followup. Render roots end mio-standard-2019-available-size-20261029-v2; first render preserved.

## Next

- Use $mio-report for a bounded report/run request. Fully covered compatible dates reuse results; no new market run is implied by this wrap.
- Owner interpretation of the completed evidence; report index provides GitHub-accessible trade/daybook links.

## Blocked / owner decisions

- No unresolved in-scope Major/Critical finding.
- Current MIO has no cross-interval account checkpoint input. A continuous missing interval needs an explicit independent-account or wider-replay choice; never stitch reset accounts or silently rerun covered dates.
- Current reporter has no bounded subrange view; identify requested rows within a labelled full-source report.
- Existing Minor: four refused-order daily ledger rows understate original selected contracts by 30 total because rejected rows carry reduced quantities. Each ledger discloses this and links exact orders-and-fills.csv selected_quantity/filled_quantity. Financial totals are unaffected; runtime unchanged.
- Event run_start.data is overwritten by framework fingerprints; identity tables/config retain custom source pins. Other ADR-0283 disclosed Minors remain deferred.
- Actual HTML content/structure, Markdown and CSV inspected; browser startup unavailable, so no pixel-level check claimed. Event charts value open books at cost; saved marked figures are authoritative.

## Read first

- memos/2026-10-29-mio-report-skill.md - report/skill lock, checks, limits and reproduction.
- reports/mio-standard-2019-available-size-20261029/README.md - standardized report navigation and exact orders.
- memos/2026-10-29-mio-available-size-rerun.md - original sizing rerun and stress evidence.
- ../configs/mio-2019-available-size-results-pins-20261029.json - both original source receipts/CSV hashes.
- ../../../docs/skills/mio-report.md - canonical skill (repository root docs/skills).

## Do not

- Rerun completed 2019 MIO/stress, refit, pull providers or change quote screens, caps, exits, scenarios, methods or years implicitly.
- Change Path A0003/A0008, TDD, original evidence or viewer. Remove no checkouts/transcripts or other sessions' branches.
- Present event at-cost statistics as marked risk, expiry closing events as early sales, or pointwise shocks as a coherent market path.

---

## Archived 2026-10-29 before MIO report-skill wrap

# RE-ENTRY - index_options

Updated: 2026-10-29 by Claude Opus 5.5. ADR-0283 MIO run-report standard merged; GPT-6 Astra's available-size MIO and v4 stress verification below is unchanged.

## Now

- ADR-0281/0282 Amendment 1 is complete: available_size clips single-leg quantity and scales multi-leg orders in intact whole-number ratios. Quote screens, caps, exits and expiry policy are unchanged.
- Locked runtime candidate: 922b53d00dc0a49797f350fa0f300343a3ddf717. Two fresh Sonnet and two fresh Luna final lenses C0/M0; 334 focused tests passed. No runtime or test edits in this run/publication phase.
- Both fresh 2019 cohorts completed four methods each, with exact recorded replay, 53 decisions and 252 account days. Independent cash/holdings/reserve/fees and expiry-profit checks passed. Direct CSVs include selected/executed quantities.
- Limited36 attested result SHA-256: df911d4c89ba65ff9b858ce28d3726cf886ceba16ebdb9534c49bd2a81f351ed. Broad212: 9ed7b614b71a06bae7b297df85673ac51a9aa79858a689b005cf4b86d2a21a4b.
- Existing comparison/publication and registry review nodes completed for both cohorts. Shared exposure registry revision 59 is inactive. Do not rerun or repeat either disposition.
- Source/evidence pins and exact v4 contract committed at c0c44033d7ddde76f507603f8cdad31a7ab921af. Seven original scenario values; each cohort explicitly names its new config.
- All eight exact zero-shock controls passed before 48 stressed cases. All 56 completed; no unsupported cases. All 121 output hashes and 14,112 daily rows verified. Independent checks covered fill sizes/prices/fees, expiry intrinsic, daily cash/holdings/reserves and all selected dispositions.
- Report: reports/mio-execution-stress-2019-available-size-20261029-v4/report.md; 56 daily trade/expiry books, summary/daily/attempts/dispositions CSVs and pins are mirrored byte-identically.
- Control nominal profit: limited36 $259.05 (45/127 books filled), broad212 $67,911.40 (163/433). Joint lower-expiry losses: $23,860.30 and $29,525.40. These are conditional 2019 development results, not promotion or broker evidence.
- Durable state: /home/russell/data/index_options/mio-2019-available-size-20261029/state.json. Full stress JSONs: /home/russell/data/index_options/mio-execution-stress-2019-available-size-20261029-v4.
- Preserve originals, viewer, Path A0003/A0008 and TDD. Original source lookback/tail-padding metadata retained; account decisions stay 2019.

- ADR-0283 run-report standard (locked 3b802f8c; two fresh Sonnet final lenses C0/M0; 504 focused tests). The study.json `report.run_report` contract is pinned by tests/test_mio_run_report_contract.py.
- configs/mio-report-limited36-available-size-20261029.json renders one report per method from the pinned result.json. It refuses unless event net P&L, final equity, fees and counts match to the cent. Each report has a day-by-day marked ledger, refusal reasons, ticker x DTE, optimizer certificates, charts, a basis banner ("(at cost)" event statistics) and the glossary docs/explanations/mio-glossary.md.
- Limited36 dry render: /home/russell/data/index_options/mio-run-report-limited36-20261029. Its v4 stress links rendered `pending` because the v4 root was not yet named when it ran.

## Next

- Owner interpretation of the completed evidence. No further market run, economic change or optional hindsight is authorized by this wrap.
- Report: set the ArtifactLinks `root` in the report config to /home/russell/data/index_options/mio-execution-stress-2019-available-size-20261029-v4, re-render limited36, and add a broad212 report document. These are config changes and need focused review.

## Blocked / owner decisions

- No unresolved in-scope Critical/Major or execution blocker.
- ADR-0283 deferred Minors are listed in its Amendment 1.
- Previously deferred Minor test coverage: legacy invalid sizing typo, explicit56-row execute assertion, additional shocked multi-leg numeric oracles. Actual56-case accounting/output checks passed; locked implementation stays closed.

## Read first

- memos/2026-10-29-mio-available-size-rerun.md - results, rules, limits and reproduction.
- ../configs/mio-2019-available-size-results-pins-20261029.json - both fresh receipts and CSV hashes.
- ../configs/mio-2019-execution-stress-available-size-20261029.json - exact scenario/source identities.
- ../../../docs/architecture/decision-log.md - ADR-0281/0282 Amendment 1; ADR-0283 run-report standard.

## Do not

- Change quote screens, caps, early exits, strategies, scenarios or years; refit models or pull providers.
- Remove original evidence, data, viewer, checkouts, transcripts, Path/TDD or unrelated branches.
- Present displayed-depth fills as broker fills or the pointwise shocks as a coherent market path.

# RE-ENTRY - index_options

Updated: 2026-10-29 by GPT-6 Astra. Both available-size MIO cohorts and all 56 v4 stress cases verified; report published in this wrap.

## Now

- ADR-0281/0282 Amendment 1 is complete: available_size clips single-leg quantity and scales multi-leg orders in intact whole-number ratios. Quote screens, caps, exits and expiry policy are unchanged.
- Locked runtime candidate: 922b53d00dc0a49797f350fa0f300343a3ddf717. Two fresh Sonnet and two fresh Luna final lenses C0/M0; 334 focused tests passed. No runtime or test edits in this run/publication phase.
- Both fresh 2019 cohorts completed four methods each, with exact recorded replay, 53 decisions and 252 account days. Independent cash/holdings/reserve/fees and expiry-profit checks passed. Direct CSVs include selected/executed quantities.
- Limited36 attested result SHA-256: df911d4c89ba65ff9b858ce28d3726cf886ceba16ebdb9534c49bd2a81f351ed. Broad212: 9ed7b614b71a06bae7b297df85673ac51a9aa79858a689b005cf4b86d2a21a4b.
- Existing comparison/publication and registry review nodes completed for both cohorts. Shared exposure registry revision 59 is inactive. Do not rerun or repeat either disposition.
- Source/evidence pins and exact v4 contract committed at c0c44033d7ddde76f507603f8cdad31a7ab921af. Seven original scenario values; each cohort explicitly names its new config.
- All eight exact zero-shock controls passed before 48 stressed cases. All 56 completed; no unsupported cases. All 121 output hashes and 14,112 daily rows verified. Independent checks covered fill sizes/prices/fees, expiry intrinsic, daily cash/holdings/reserves and all selected dispositions.
- Report: reports/mio-execution-stress-2019-available-size-20261029-v4/report.md; 56 daily trade/expiry books, summary/daily/attempts/dispositions CSVs and pins are mirrored byte-identically.
- Control nominal profit: limited36 $259.05 (45/127 books filled), broad212 $67,911.40 (163/433). Joint lower-expiry losses: $23,860.30 and $29,525.40. These are conditional 2019 development results, not promotion or broker evidence.
- Durable state: /home/russell/data/index_options/mio-2019-available-size-20261029/state.json. Full stress JSONs: /home/russell/data/index_options/mio-execution-stress-2019-available-size-20261029-v4.
- Preserve originals, viewer, Path A0003/A0008 and TDD. Original source lookback/tail-padding metadata retained; account decisions stay 2019.

## Next

- Owner interpretation of the completed evidence. No further market run, economic change or optional hindsight is authorized by this wrap.
- The user owns the separate Claude report-standardization session. Do not inspect, message, poll or manage it. Preserve claude/mio-report-standard-20261029 and /home/russell/wt-index-options-report-standard-20261029.

## Blocked / owner decisions

- No unresolved in-scope Critical/Major or execution blocker.
- Previously deferred Minor test coverage: legacy invalid sizing typo, explicit56-row execute assertion, additional shocked multi-leg numeric oracles. Actual56-case accounting/output checks passed; locked implementation stays closed.

## Read first

- memos/2026-10-29-mio-available-size-rerun.md - results, rules, limits and reproduction.
- ../configs/mio-2019-available-size-results-pins-20261029.json - both fresh receipts and CSV hashes.
- ../configs/mio-2019-execution-stress-available-size-20261029.json - exact scenario/source identities.
- ../../../docs/architecture/decision-log.md - ADR-0281/0282 Amendment 1.

## Do not

- Change quote screens, caps, early exits, strategies, scenarios or years; refit models or pull providers.
- Remove original evidence, data, viewer, checkouts, transcripts, Path/TDD or unrelated branches.
- Present displayed-depth fills as broker fills or the pointwise shocks as a coherent market path.

# RE-ENTRY - index_options

Updated: 2026-10-29 by GPT-6 Astra. Limited36 verified and exported; broad212 running with reviewed available-size fills.

## Now

- ADR-0281/0282 Amendment 1: domain.params.fill_sizing=available_size enables single-leg depth clipping and atomic whole-number multi-leg ratio scaling in ordinary MIO and stress v4. Missing knob retains legacy. Quote, cap, exit and expiry policies remain fixed.
- Locked candidate: 922b53d00dc0a49797f350fa0f300343a3ddf717, based on 05b6ff23. Runtime wiring 3b5164bc and test-only corrections ed55dc1f/922b53d0 by Claude Opus 5.5; GPT-5.6 Sol governed actual remote-control sessions. Original single-leg build 3948a845 was by GPT-6 Sol; Fable 5.1 supplied the multi-leg approach.
- Four fresh final reviews on 922b53d0 report C0/M0: two Claude Sonnet 5.5 lenses plus GPT-6 Luna wiring_final_luna_correctness_r3 and wiring_final_luna_integrity_r3. Actual Sonnet outputs are retained at the links below; Luna outputs are retained in the task.
- Independent focused validation: 334 passed in 21.30s using /home/russell/dskit/.venv/bin/python. Each fresh final lens also ran 91 focused tests. A demonstrated selected-credit cash mutant is now rejected by independent hand-calculated fill/expiry cash, fees and reserve oracles. No full-suite claim.
- The earlier v3 diagnostic did not wire sizing into fresh MIO or joint stress. This amendment closes that gap; the v3 result remains immutable and is not this new rerun.
- New JSONs: configs/mio-2019-{limited36,broad212}-available-size-20261029.json. All six study copies are identical; normalized JSONs exactly match originals except the approved sizing knob, refreshed 266 imported-source pins, name, notes and output root. Dependency versions and data/model parameters remain unchanged.
- Limited36 completed all four methods: exact recorded replay, 53 decisions and 252 account days each. Attested result SHA-256 df911d4c89ba65ff9b858ce28d3726cf886ceba16ebdb9534c49bd2a81f351ed. Independent saved cash/holdings/reserve identities, executed fees, final profits and source plan were verified; direct CSV exports are retained. Comparison/publication and registry review succeeded; revision 53 was inactive before broad212.
- Broad212 started at 2026-10-29 00:39:55 EDT under dskit-mio-2019-available-size-broad212-20261029.service and is preparing inputs. The exact launched code/config stays pinned; the seven-case stress replay follows verified completion.
- Durable execution state: /home/russell/data/index_options/mio-2019-available-size-20261029/state.json. It records current jobs, reviews, config hashes, exact receipts and next stages. Native thread follow-up finish-2019-mio-sizing-rerun checks every 30 minutes.
- Preserve original results, published v1 report, v3 diagnostic, private viewer, Path A0003/A0008 and TDD. This remains 2019 development evidence with original lookback/tail-padding metadata bounds and saved forecasts.

## Next

- Monitor broad212; once finished verify all four methods, recorded replay, complete attestation and cash/holdings/fees before publication and registry review. Limited36 is already reviewed; do not repeat its run or disposition.
- Export the new saved trades, refusals, selected/executed legs and daily accounts. Pin source results/configs/quote indexes/CSVs in a distinct results-pins document.
- Run v4's seven existing scenarios against fresh saved selections. All eight zero-shock controls must exactly reproduce the new MIO results before the 48 stressed cases. Verify 56 total cases and preserve unsupported outcomes visibly.
- Publish a distinct readable report/daybooks/CSV mirror after verification. Do not overwrite earlier reports. Follow state.json rather than launching duplicate jobs.

## Blocked / owner decisions

- No unresolved in-scope Critical/Major. Owner authorized the reruns and autonomous follow-through; no further approval is pending.
- Deferred Minor coverage: legacy v1-v3 invalid fill_sizing typo handling; explicit 56-row execute assertion; further shocked multi-leg numeric stress_extra/reserve-floor and summary-output assertions. Required real control/output verification remains in the run gate.

## Read first

- ../../../docs/architecture/decision-log.md - ADR-0281/0282 Amendment 1.
- ../configs/mio-2019-limited36-available-size-20261029.json and ../configs/mio-2019-broad212-available-size-20261029.json.
- https://claude.ai/code/session_01YFrQurSeJW9SRjF5Y9auyx - Opus implementation and test corrections.
- https://claude.ai/code/session_01YFrQut91TKthQtucn9V6oT - final Sonnet correctness, C0/M0/m1/n1.
- https://claude.ai/code/session_01YFrQuvLQsA3PqPWgjEta8H - final Sonnet integration, C0/M0/m3/n2.

## Do not

- Expand quote screens, caps, early exits, strategies, scenarios or years; refit models or pull providers.
- Change Path/TDD or remove original evidence, data, viewer, checkouts or transcripts.
- Present simulated displayed-depth fills as broker liquidity or proven profitability.

---

## Replaced index_options note, 2026-10-29: limited36 verified; broad212 launched

# RE-ENTRY - index_options

Updated: 2026-10-29 by GPT-6 Astra. Ordinary MIO sizing wiring reviewed and integrated; fresh 2019 reruns authorized.

## Now

- ADR-0281/0282 Amendment 1: domain.params.fill_sizing=available_size enables single-leg depth clipping and atomic whole-number multi-leg ratio scaling in ordinary MIO and stress v4. Missing knob retains legacy. Quote, cap, exit and expiry policies remain fixed.
- Locked candidate: 922b53d00dc0a49797f350fa0f300343a3ddf717, based on 05b6ff23. Runtime wiring 3b5164bc and test-only corrections ed55dc1f/922b53d0 by Claude Opus 5.5; GPT-5.6 Sol governed actual remote-control sessions. Original single-leg build 3948a845 was by GPT-6 Sol; Fable 5.1 supplied the multi-leg approach.
- Four fresh final reviews on 922b53d0 report C0/M0: two Claude Sonnet 5.5 lenses plus GPT-6 Luna wiring_final_luna_correctness_r3 and wiring_final_luna_integrity_r3. Actual Sonnet outputs are retained at the links below; Luna outputs are retained in the task.
- Independent focused validation: 334 passed in 21.30s using /home/russell/dskit/.venv/bin/python. Each fresh final lens also ran 91 focused tests. A demonstrated selected-credit cash mutant is now rejected by independent hand-calculated fill/expiry cash, fees and reserve oracles. No full-suite claim.
- The earlier v3 diagnostic did not wire sizing into fresh MIO or joint stress. This amendment closes that gap; the v3 result remains immutable and is not this new rerun.
- New JSONs: configs/mio-2019-{limited36,broad212}-available-size-20261029.json. All six study copies are identical; normalized JSONs exactly match originals except the approved sizing knob, refreshed 266 imported-source pins, name, notes and output root. Dependency versions and data/model parameters remain unchanged.
- Both metadata plans are runnable with no missing inputs; shared registry last observed rev 47, inactive. Code and JSONs are published at aa46736146845f9b5cd9ea493099da0b29366fac. Limited36 started at 2026-10-29 00:02 EDT and is processing decisions under dskit-mio-2019-available-size-limited36-20261029.service; broad212 and stress follow serially.
- Durable execution state: /home/russell/data/index_options/mio-2019-available-size-20261029/state.json. It records current jobs, reviews, config hashes, exact receipts and next stages. Native thread follow-up finish-2019-mio-sizing-rerun checks every 30 minutes.
- Preserve original results, published v1 report, v3 diagnostic, private viewer, Path A0003/A0008 and TDD. This remains 2019 development evidence with original lookback/tail-padding metadata bounds and saved forecasts.

## Next

- Verify the running limited36 packet, then run broad212 serially through the existing pipeline and shared registry. Verify all four methods, recorded-decision replay and complete attestation before each claim disposition.
- Export the new saved trades, refusals, selected/executed legs and daily accounts. Pin source results/configs/quote indexes/CSVs in a distinct results-pins document.
- Run v4's seven existing scenarios against fresh saved selections. All eight zero-shock controls must exactly reproduce the new MIO results before the 48 stressed cases. Verify 56 total cases and preserve unsupported outcomes visibly.
- Publish a distinct readable report/daybooks/CSV mirror after verification. Do not overwrite earlier reports. Follow state.json rather than launching duplicate jobs.

## Blocked / owner decisions

- No unresolved in-scope Critical/Major. Owner authorized the reruns and autonomous follow-through; no further approval is pending.
- Deferred Minor coverage: legacy v1-v3 invalid fill_sizing typo handling; explicit 56-row execute assertion; further shocked multi-leg numeric stress_extra/reserve-floor and summary-output assertions. Required real control/output verification remains in the run gate.

## Read first

- ../../../docs/architecture/decision-log.md - ADR-0281/0282 Amendment 1.
- ../configs/mio-2019-limited36-available-size-20261029.json and ../configs/mio-2019-broad212-available-size-20261029.json.
- https://claude.ai/code/session_01YFrQurSeJW9SRjF5Y9auyx - Opus implementation and test corrections.
- https://claude.ai/code/session_01YFrQut91TKthQtucn9V6oT - final Sonnet correctness, C0/M0/m1/n1.
- https://claude.ai/code/session_01YFrQuvLQsA3PqPWgjEta8H - final Sonnet integration, C0/M0/m3/n2.

## Do not

- Expand quote screens, caps, early exits, strategies, scenarios or years; refit models or pull providers.
- Change Path/TDD or remove original evidence, data, viewer, checkouts or transcripts.
- Present simulated displayed-depth fills as broker liquidity or proven profitability.

## Replaced index_options note, 2026-10-29: before ordinary MIO sizing wiring and fresh rerun

# RE-ENTRY - index_options

Updated: 2026-10-28 by GPT-6 Astra. Single- and multi-leg sizing fixes complete; previous note archived.

## Now

- ADR-0281: opt-in single-leg fills use the smaller of selected quantity and available traded-side depth; accounting uses the executed quantity.
- ADR-0282: the Fable solution scales every leg by one whole-number multiplier of the original primitive ratio, atomically. No complete unit means refusal. Quotes, caps, prices, expiry rules and frozen future selections keep their existing behavior.
- Locked code candidate: 0984881137ba223d8dcaf9eb4b5175df73d057a5, based on a0aeaed290dec25767aecd33d710a2b030d70527. Single-leg build 3948a845 by GPT-6 Sol; multi-leg commits 7cfb841e, a43762e3 and 09848811 by Claude Opus 5.5, governed by GPT-6 Sol.
- Single-leg final lenses: GPT-6 Luna single_leg_code_skeptic and single_leg_integrity_skeptic, both C0/M0 on 3948a845. Multi-leg final lenses: two independent Claude Sonnet 5.5 sessions, both C0/M0 on 09848811. Reviewer transcripts remain retained.
- Focused validation: 40/40 tests in children/index_options/tests/test_mio_execution_stress.py, using /home/russell/dskit/.venv/bin/python with PYTHONPATH pointing to the reviewed checkout. The four wrap-document checks also pass. No broad-suite pass is claimed.
- The already authorized v3 replay completed locally at /home/russell/data/index_options/mio-execution-stress-2019-multileg-20261028-v3: 80/80 cases complete, eight exact original controls. The run pins code commit 09848811 and SHA-256 f5fee71e98abfc439420f67a39313adb2f0887e81a566f923e153841ba651ddb; pins.json SHA-256 88782a964c68df23dbcce4305cd0da352ac173cf37fdb427ca069607781e61b6. All output-file hashes verified.
- Empirical count correction only: 105 formerly size-refused books pass depth/quote preflight; 93 are actually admitted downsized after caps (61 single-leg, 32 multi-leg). ADR-0282 wording corrected at wrap; its rule/accounting/cases remain unchanged.
- Original evidence, published v1 report, viewer, Path A0003/A0008 and TDD remain intact. No new report mirror is added in this closeout. These are simulated EOD-depth fills in 2019 development data.
- Wrap changes only evidence/editorial text. Code, tests, configs and dependencies remain the reviewed candidate blobs.

## Next

- No further implementation is part of this packet. The available-size rules are opt-in through the two versioned JSON documents; the original seven-case document remains available.

## Blocked / owner decisions

- No unresolved Critical/Major finding in either sizing fix.
- Deferred Minor/Nit: main report headings count books; unsupported-case daybook headline can show refused None; commit/code identity remains procedural (verified correct for this run); no dedicated execute-output regression or explicit gcd/k fields.
- The manifest-list test has existing unlisted stress files and the new config adds one. A reviewer attempted a broad child suite: interrupted at 11 failures/3243 passes, without a valid baseline; this is not acceptance evidence.

## Read first

- ../../../docs/architecture/decision-log.md - ADR-0281/0282; exact opt-in contracts.
- ../configs/mio-2019-execution-stress-single-leg.json and ../configs/mio-2019-execution-stress-multileg.json - versioned inputs.
- https://claude.ai/code/session_01YFrQusXhg8fXLdyDNPV5q5 - Fable 5.1 research; integer-ratio approach.
- https://claude.ai/code/session_01YFrQutMrsNBkvPe22WeXaJ - final Sonnet correctness review, 2026-10-29 02:51 UTC, C0/M0/m3/n2 before the editorial count correction.
- https://claude.ai/code/session_01YFrQuuTkMNZ7gwTUCtohgv - final Sonnet integration review, 2026-10-29 02:54 UTC, C0/M0/m6/n0 before the editorial count correction.

## Do not

- Expand into quote-screen changes, selling held positions early, adaptive reselection, new scenarios or new years.
- Change Path/TDD or remove original evidence, data, viewer, checkouts or reviewer transcripts.
- Present displayed-depth proxy capacity as proven broker liquidity or profitability.

## Replaced index_options note, 2026-10-28: before single- and multi-leg sizing closeout

# RE-ENTRY - index_options

Updated: 2026-10-28 by GPT-6 Astra. The 2019 fixed-selection execution and expiry replay is complete; previous note archived.

## Now

- ADR-0280's seven-case contract ran for four saved methods in each of limited36 and broad212: 56/56 cases complete, 252 daily sessions each. New output: /home/russell/data/index_options/mio-execution-stress-2019-20261028-v1.
- Eight zero-shock controls exactly matched pinned selections, fills, refusals, prices, fees, daily account rows and profits; original census 915 selected, 224 filled, 691 refused. Stress output has 14,112 daily rows and 6,405 selected-book dispositions.
- Every case has a readable daybook showing possible books/contracts, selected orders, next-session fills/refusals, expiry profit or loss, cash and equity. A byte-identical report and CSV mirror is committed under docs/reports/mio-execution-stress-2019-20261028-v1 for remote reading. The full case JSONs remain in the pinned WSL output root; all 121 output-file pins and account reconciliations passed.
- Candidate 1035e1c812c203851f71e1d675dc6ac3b186f366 had 14 focused tests pass and two independent final skeptic lenses, each C0/M0/m0/n0. Full suite deliberately unrun. New pins.json SHA-256 391206b77fb7a1e3c75f26873c6da4d6a9069f4af3c4f2c667e8faed2d84cedc.
- Original data, eight results, viewer, Path A0003/A0008 and TDD remain intact. This is 2019 development evidence; saved future selections are fixed while stressed cash and eligibility change.

## Next

1. Read the execution memo and report. Interpret profit together with filled/selected counts, refusals, expiry losses and drawdown; the joint downside is not necessarily the worst result for a mixed option book.
2. Any adaptive reselection, coherent market path or 2020+ validation needs its own authorized design and run.

## Blocked / owner decisions

- No blocker remains for this 2019 replay. This run does not authorize 2020+, live execution, promotion or a new scenario.
- End-of-day bid/ask quotes are execution proxies; pointwise 15% expiry outcomes are conditional shocks, not predictions.

## Read first

- docs/memos/2026-10-28-mio-execution-expiry-stress-replay.md - run contract, verification, results and limits.
- docs/reports/mio-execution-stress-2019-20261028-v1/report.md - all 56 cases and daybooks, accessible from remote main.
- configs/mio-2019-execution-stress.json - exact seven-case input and source pins.
- configs/mio-2019-results-pins.json - original eight-run evidence identity.
- docs/architecture/decision-log.md - ADR-0280.

## Do not

- Treat price-only held-book repricing as this execution replay, or a selected but refused order as filled.
- Open 2020+, retrain, pull providers, run live trading, reselect under stress, or edit Path/TDD without a separate decision.
- Remove the viewer, original checkout, artifacts or data.

---

## Replaced index_options note, 2026-10-28: before remote trade export

# RE-ENTRY - index_options

Updated: 2026-10-28 by GPT-6 Astra. The 2019 fixed-selection execution and expiry replay is complete; previous note archived.

## Now

- ADR-0280's seven-case contract ran for four saved methods in each of limited36 and broad212: 56/56 cases complete, 252 daily sessions each. New output: /home/russell/data/index_options/mio-execution-stress-2019-20261028-v1.
- Eight zero-shock controls exactly matched pinned selections, fills, refusals, prices, fees, daily account rows and profits; original census 915 selected, 224 filled, 691 refused. Stress output has 14,112 daily rows and 6,405 selected-book dispositions.
- Every case has a readable daybook showing possible books/contracts, selected orders, next-session fills/refusals, expiry profit or loss, cash and equity. report.md links all daybooks; summary.csv, daily.csv, dispositions.csv and pins.json provide machine-readable evidence. All 121 output-file pins and account reconciliations passed.
- Candidate 1035e1c812c203851f71e1d675dc6ac3b186f366 had 14 focused tests pass and two independent final skeptic lenses, each C0/M0/m0/n0. Full suite deliberately unrun. New pins.json SHA-256 391206b77fb7a1e3c75f26873c6da4d6a9069f4af3c4f2c667e8faed2d84cedc.
- Original data, eight results, viewer, Path A0003/A0008 and TDD remain intact. This is 2019 development evidence; saved future selections are fixed while stressed cash and eligibility change.

## Next

1. Read the execution memo and report. Interpret profit together with filled/selected counts, refusals, expiry losses and drawdown; the joint downside is not necessarily the worst result for a mixed option book.
2. Any adaptive reselection, coherent market path or 2020+ validation needs its own authorized design and run.

## Blocked / owner decisions

- No blocker remains for this 2019 replay. This run does not authorize 2020+, live execution, promotion or a new scenario.
- End-of-day bid/ask quotes are execution proxies; pointwise 15% expiry outcomes are conditional shocks, not predictions.

## Read first

- docs/memos/2026-10-28-mio-execution-expiry-stress-replay.md - run contract, verification, results and limits.
- /home/russell/data/index_options/mio-execution-stress-2019-20261028-v1/report.md - all 56 cases and daybooks.
- configs/mio-2019-execution-stress.json - exact seven-case input and source pins.
- configs/mio-2019-results-pins.json - original eight-run evidence identity.
- docs/architecture/decision-log.md - ADR-0280.

## Do not

- Treat price-only held-book repricing as this execution replay, or a selected but refused order as filled.
- Open 2020+, retrain, pull providers, run live trading, reselect under stress, or edit Path/TDD without a separate decision.
- Remove the viewer, original checkout, artifacts or data.

---

## Replaced index_options note, 2026-10-28: before completed execution-expiry replay

# RE-ENTRY — index_options

Updated: 2026-10-28 by ChatGPT. Historical execution and stress-scope memo wrapped; prior note archived in docs/archive/re-entry/index_options.md.

## Now

- Standalone memo `docs/memos/2026-10-28-mio-execution-and-stress-scope.md` explains the eight ordinary 2019 runs, their fill/refusal and expiry accounting, what the 813 later pricing-only jobs did, and the missing stressed-execution replay. Memo candidate `96f8ce01`, factual correction `9d43f61d`.
- Two independent GPT-6 Luna final lenses on `96f8ce01`: no Critical/Major; one narrow Minor in the copyable CSV check was fixed in `9d43f61d`. The corrected read-only command was run and reproduced all eight method rows, 224 fills and 691 refusals. Four focused docs checks and diff checks passed; no full suite.
- Eight original MIO method results are complete with saved replay parity. A fresh read-only check matched filled/rejected IDs, next-session dates, capacity, final daily accounts and profit. This supports the ordinary historical path but is not a raw-quote reconstruction.
- The 813 new `stable_tail_v1` attempts only repriced already held books; they did not rerun selection, fills, cash or expiry settlement. Existing extra-spread results also keep the original fills. End-to-end execution under changed fill and expiry conditions remains **unrun**.
- Original 2019 results pins SHA-256 `2bbd7e9247bf46c016745dde8436e9a7394e770e52031f9024baebd049fbf7d2`; original data, new coverage pins, checkouts, bundles and private viewer remain preserved. Path A0003/A0008 and TDD are unchanged.

## Next

1. Draft an owner-approvable ADR for a fixed-selection execution-and-expiry stress replay using the memo's copyable prompt. Start with an exact unperturbed control for all eight runs; specify adverse fill-price/size and ±15% expiry shocks, account propagation, outputs and limits.
2. Stop for owner approval of exact scenario choices before code or any new run. After approval, use focused tests, two independent reviews and distinct pinned 2019 attempts.

## Blocked / owner decisions

- The proposed 25% adverse-spread magnitude, half-size capacity sensitivity, expiry shocks and joint cases are **not approved**; no stressed-execution run exists.
- The fixed-selection design would hold future selected orders constant while stressed cash/holdings diverge; it is conditional execution evidence, not an adaptively reoptimized strategy test.
- 2019 is development evidence. No 2020+ window, promotion or live trading is authorized.

## Read first

- docs/memos/2026-10-28-mio-execution-and-stress-scope.md — complete explanation, evidence, limitations and next-task prompt.
- configs/mio-2019-results-pins.json — original exact source/run/output pins.
- docs/memos/2026-10-28-mio-2019-comparison.md — the eight 2019 outcome runs.
- docs/memos/2026-10-28-mio-2019-stress-diagnosis.md — original and opt-in pricing stress pins.
- docs/architecture/decision-log.md — existing ADR-0278 context; a new ADR is needed for the proposed replay.

## Do not

- Present price-only stress as order-execution stress or an incomplete model mark as a failed fill.
- Rerun identical MIO/stress JSONs, invent IV or quotes, open 2020+, retrain, pull providers, resume optional broad hindsight or edit Path/TDD.
- Remove the viewer, original checkout, artifacts or data.

---

## Replaced index_options note, 2026-10-28: before execution-stress scope clarification

# RE-ENTRY — index_options

Updated: 2026-10-28 by ChatGPT. One-day mark/IV coverage packet reviewed and executed; prior note archived in docs/archive/re-entry/index_options.md.

## Now

- Opt-in `stable_tail_v1` pricing and 2019 stress account-coverage driver built at candidate `5df492c4` from main `6f1b667b` under owner-approved ADR-0278 amendment. Legacy pricing and the original 2019 eight MIO/stress runs are unchanged.
- Two independent GPT-6 Luna final reviews: C0/M0; disclosed Minor2 (no separate stage regression test, manual started-attempt recovery) and Nit1. Focused tests 202 passed/6 skipped, docs 4 passed, lint clean; no full suite.
- Distinct opt-in JSON pipelines completed 813/814 original envelope cases: 232 limited and 581 broad. The one RIOT far-tail mark stays refused; all 335 zero-IV cases stay unavailable. New attested attempts and account/book JSON+CSV are pinned under `/home/russell/data/index_options/mio-broad-2019-20261027/stress-coverage-v2`.
- Complete active common-horizon rows rose 588→915 of 1,124; 209 remain incomplete (208 IV, one RIOT). All 588 previously complete active rows and the $116,535.08 three-book June 17 loss are unchanged. This is diagnostic coverage, not a risk pass.
- Original results-pins SHA-256 `2bbd7e9247bf46c016745dde8436e9a7394e770e52031f9024baebd049fbf7d2` and original task-index/CSV hashes were checked unchanged. Original data, checkouts, bundles and private viewer were preserved.

## Next

1. With the owner, decide whether a one-day mark admission policy is needed. It needs a separate loss denominator/limit, held-only breach handling and timing-attested IV before a build or 2019 MIO variant.
2. Resolve the 47 source zero-IV quote semantics from an authoritative source before any replacement-input policy. Incomplete rows cannot yield a maximum-loss claim.

## Blocked / owner decisions

- No one-day mark admission threshold or new 2019 MIO variant is approved. The existing opt-in `filled_account` terminal gate is built but has not been run on these 2019 accounts.
- Path A0003/A0008 and TDD remain unchanged; the owner will update TDD together.
- The 2019 results are development evidence; limited cells were selected retrospectively, and model-zoo predictions include a trained-MLP fallback.

## Read first

- docs/memos/2026-10-28-mio-2019-stress-diagnosis.md — updated findings and exact original/new JSON/CSV pins.
- docs/memos/2026-10-28-mio-2019-comparison.md — eight original runs and execution semantics.
- configs/mio-2019-results-pins.json — original results/source pins.
- docs/architecture/decision-log.md — ADR-0278 mark/IV amendment.
- index_options/mio_stress_coverage.py — opt-in coverage driver.

## Do not

- Invent IV, widen legacy pricing, duplicate original MIO/stress attempts, open 2020+, retrain, pull providers, resume optional hindsight or edit Path/TDD.
- Treat 209 incomplete rows, complete-case maxima, the terminal gate or the June 17 mark as a passing one-day risk bound.
- Remove the viewer, original checkout, artifacts or data.

---

## Replaced index_options note, 2026-10-28: before stable-tail stress coverage

# RE-ENTRY — index_options

Updated: 2026-10-28 by Claude Opus 5.5. Wrapped; prior note archived in docs/archive/re-entry/index_options.md.

## Now

- Opt-in `filled_account` terminal shock admission is BUILT AND REVIEWED, NOT RUN on 2019 market data. Base d671e3f8; candidate bd23fbfd; final code c10529a1fbea1174d74a5d05bd70060b75ed67dd (ADR-0278 amendment "opt-in filled-account terminal shock admission").
- `WeeklyOptionPortfolioStudy` `shock.scope = filled_account`: open books join the per-move terminal budget at the signal; at the next-session fill, open books plus surviving fills are recomputed; a breach declines new books (`shock_risk_limit`), a missing/mismatched observed basis fails closed (`shock_risk_input`). The legacy three-key shock is unchanged; original configs do not opt in.
- Review: two fresh independent GPT-6 Luna final lenses on c10529a1, zero Critical/Major/Minor. Focused checks 243 ledger + 20 packet + 4 docs passed; no full suite.
- Stress diagnosis (read-only, memo below): of 5,645 cases, the 814 numeric-envelope refusals (|standardized log-moneyness| > 3, the repricer's declared limit) and 335 zero-IV refusals (47 source quotes with `implied_volatility = 0`) are intended/unsupported inputs. No supported safe fix was established, so no duplicate stress runs and no new attempt pins.
- The broad W1 + shock 2019-06-17 one-day mark loss of $116,535.08 (−12% underlying, +15 IV points; 99.78% from two TTD call books) is a separate diagnostic. The filled_account build does not address it.
- 536 of 1,124 active weekly common-horizon stress rows remain incomplete.
- Original 2019 MIO/stress JSONs, results pins (SHA-256 2bbd7e92…f7d2), CSVs and data are unchanged. Sol did read-only design/review only; its approved gate is this Opus implementation.
- Retained: private viewer http://gibson-deskop.tail27a0c8.ts.net/ with its service, the original checkouts and /home/russell/data/index_options/mio-broad-2019-20261027.

## Next

1. One bounded owner decision, made together: EITHER run an opt-in 2019 development variant with `shock.scope = filled_account` (new configs and new pins, preserving the originals), OR design a separate one-day mark/IV coverage contract (mark policy, zero-IV semantics, envelope coverage) with ADR and review before any code.
2. Nothing else until that choice. Final Windows delivery remains C:\Users\russe\DSKit-MIO-2019-20261028.

## Blocked / owner decisions

- The choice in Next 1 is owner-only. No new data window, next-year test, predictive selection, promotion or live deployment is authorized.
- Path and TDD are unchanged; any TDD update happens together with the owner.
- Limited cells were chosen retrospectively from both 2019 halves; model-zoo predictions include a trained-MLP fallback.

## Read first

- docs/memos/2026-10-28-mio-2019-stress-diagnosis.md — refusal findings, June 17 books, exact pins, filled_account build note.
- docs/memos/2026-10-28-mio-2019-comparison.md — the eight 2019 runs, execution semantics and limits.
- configs/mio-2019-results-pins.json — exact runs, sources, certificates and delivery hashes.
- docs/architecture/decision-log.md — ADR-0278 filled-account amendment.
- index_options/ledger_studies.py — `WeeklyOptionPortfolioStudy` shock scope.

## Do not

- Rerun the identical 2019 MIO or stress JSONs, pin a duplicate or unexecuted attempt (a future approved distinct variant pins its actual new attempt), widen the ±3 envelope or invent IV for zero-IV quotes.
- Claim filled_account lowers the June 17 mark loss, fills the 536 incomplete rows or protects the eight original runs.
- Start new data windows, pull providers, retrain, resume optional broad hindsight, or edit Path/TDD.
- Present incomplete stress coverage as passing or hindsight as achievable annual profit.
- Remove the viewer, original checkouts or data; delete only the contained task branch after verified push.

---

## Wrapped 2026-10-28 — 2019 MIO results wrapped, before stress diagnosis and filled_account build

# RE-ENTRY — index_options

Updated: 2026-10-28 by GPT-6. Wrapped; prior note archived in docs/archive/re-entry/index_options.md.

## Now

- Completed result/correction commit bf467ba21cd9441336f5caa0eea5e402d4a7b3e1 is verified on remote main. Owner-authorized 2019 comparison completed: 4 existing weekly MIO formulations in broad212 and retrospective limited36; all 8 runs independently replayed and reconciled.
- Runtime 64cb99b5aacecab8f2b579b3dc3dd09b17087b73; final evidence integrates upstream ec502818 after execution. Original 5 source/study JSONs remain unchanged; historical execution requires historical code.
- Broad W1 + shock has the highest observed PnL, $89,497.05, with 61.89% marked drawdown. This is descriptive development evidence, not a winner/promotion or a verified market-beating cohort.
- Candidate menus, selected orders, fills, PnL and per-contract known outcomes are complete. Stress processing completed: 4,496 priced / 5,645 cases; 1,149 explicit refusals (814 numeric-envelope, 335 missing/invalid IV) and incomplete active-book weekly coverage. The limited memo breakdown was corrected to 232/160 after an independent Luna recount; CSVs/results were unchanged.
- Optional broad portfolio hindsight was stopped at owner direction after 32 diagnostic solves; partial evidence is preserved. Limited diagnostic is complete. No annual hindsight-profit sum.
- Both ZIPs passed CRC checks. Final evidence candidate 782f1751 passed fresh independent Luna correctness and integration reviews, C0/M0/m0/N0 each; exact manifest plus four docs checks passed. Runtime reviews remain closed.
- Follow-up automation finish-2019-mio-results is paused; no study worker needs restarting.
- Private viewer: http://gibson-deskop.tail27a0c8.ts.net/ . Retain its service, checkout and external data; receipt paths are absolute.

## Next

1. Diagnose the 814 numeric-envelope refusals and 335 missing/invalid-IV cases from the existing stress CSVs and pinned configs; distinguish intended pricing limits from defects or unsupported inputs.
2. Explain the broad W1 + shock account's $116,535.08 hypothetical model loss on 2019-06-17 under underlying -12%, IV +15 points and one day. Review all held books, concentration and signal-basket versus filled/account risk.
3. Propose the smallest supported correction, obtain Luna review for any implementation change, and rerun only affected 2019 stress cases with new exact pins. Preserve prior attempts; no silent guard widening or invented IV.
4. Update TDD together with the owner before a new window/formulation. Final Windows delivery: C:\Users\russe\DSKit-MIO-2019-20261028.

## Blocked / owner decisions

- No next-year test, predictive selection, promotion or live deployment is authorized. Path and TDD are unchanged.
- Limited cells were chosen retrospectively from both 2019 halves, not verified on 2018. Model-zoo predictions include a trained-MLP fallback.

## Read first

- docs/memos/2026-10-28-mio-2019-comparison.md — outcomes, execution semantics, stress coverage and limits.
- configs/mio-2019-results-pins.json — exact runs, sources, helpers, certificates and delivery hashes.
- docs/memos/2026-10-28-mio-2019-comparison.csv — eight method/cohort rows.
- /home/russell/data/index_options/mio-broad-2019-20261027 — complete evidence, packages and retained attempts.
- docs/architecture/decision-log.md — ADR-0278 saved-half compatibility and authority.

## Do not

- Duplicate MIO runs, resume optional broad hindsight, retrain, pull providers, open new years or edit Path/TDD.
- Treat the bridge 10-contract setting as a weekly portfolio cap or signal-time shock rows as protection for every accumulated/filled position.
- Present incomplete stress coverage as passing or single-contract/conditional hindsight as achievable annual profit.
- Remove this checkout/data or the private viewer; delete only the contained task branch after verified push.

## Wrapped 2026-10-28 — completed 2019 comparison, before focused stress handoff

# RE-ENTRY — index_options

Updated: 2026-10-28 by GPT-6. Prior note archived in docs/archive/re-entry/index_options.md.

## Now

- Owner-authorized 2019 comparison completed: 4 existing weekly MIO formulations in broad212 and retrospective limited36; all 8 runs independently replayed and reconciled.
- Runtime 64cb99b5aacecab8f2b579b3dc3dd09b17087b73; final evidence integrates upstream ec502818 after execution. Original 5 source/study JSONs remain unchanged; historical execution requires historical code.
- Broad W1 + shock has the highest observed PnL, $89,497.05, with 61.89% marked drawdown. This is descriptive development evidence, not a winner/promotion or a verified market-beating cohort.
- Candidate menus, selected orders, fills, PnL and per-contract known outcomes are complete. Stress processing completed: 4,496 priced / 5,645 cases; 1,149 explicit refusals and incomplete active-book weekly coverage.
- Optional broad portfolio hindsight was stopped at owner direction after 32 diagnostic solves; partial evidence is preserved. Limited diagnostic is complete. No annual hindsight-profit sum.
- Both ZIPs passed CRC checks. Final evidence candidate 782f1751 passed fresh independent Luna correctness and integration reviews, C0/M0/m0/N0 each; exact manifest plus four docs checks passed. Runtime reviews remain closed.
- Private viewer: http://gibson-deskop.tail27a0c8.ts.net/ . Retain its service, checkout and external data; receipt paths are absolute.

## Next

1. Review results, concentration, fill-subset shock behavior and stress missingness with the owner.
2. Update TDD together using final pins before deciding a new window or formulation. Final Windows delivery is C:\Users\russe\DSKit-MIO-2019-20261028.

## Blocked / owner decisions

- No next-year test, predictive selection, promotion or live deployment is authorized. Path and TDD are unchanged.
- Limited cells were chosen retrospectively from both 2019 halves, not verified on 2018. Model-zoo predictions include a trained-MLP fallback.

## Read first

- docs/memos/2026-10-28-mio-2019-comparison.md — outcomes, execution semantics, stress coverage and limits.
- configs/mio-2019-results-pins.json — exact runs, sources, helpers, certificates and delivery hashes.
- docs/memos/2026-10-28-mio-2019-comparison.csv — eight method/cohort rows.
- /home/russell/data/index_options/mio-broad-2019-20261027 — complete evidence, packages and retained attempts.
- docs/architecture/decision-log.md — ADR-0278 saved-half compatibility and authority.

## Do not

- Duplicate MIO runs, resume optional broad hindsight, retrain, pull providers, open new years or edit Path/TDD.
- Treat the bridge 10-contract setting as a weekly portfolio cap or signal-time shock rows as protection for every accumulated/filled position.
- Present incomplete stress coverage as passing or single-contract/conditional hindsight as achievable annual profit.
- Remove this checkout/data or the private viewer; delete only the contained task branch after verified push.


## Superseded 2026-10-28 — prior 116-name worker note

# RE-ENTRY — index_options

Updated: 2026-10-27 by GPT-6 Luna. Previous note archived in docs/archive/re-entry/index_options.md.

## Now

- Owner-authorized full-calendar-2019 weekly MIO warm-up is running on reviewed code candidate 6b97ede9205996fd1893f4bb3b12cd5a41284896. All 116 supported ticker-DTE pairs, DTE 1–60, four methods and existing M53 configuration remain fixed. Intake indexed all 116 pairs in 176.924 seconds; the method-start event is present, but no decision or return event is reported yet.
- Fresh SQLite design reviews: correctness and integration both C0/M0/m0/N0. Focused evidence: 119 protocol/index tests, 86 weekly tests and exact manifest passed per the retained integration report.
- Import completed once at registry revision 31 and the full-year development packet is open. The original helper receipt-shape failure is retained; metadata-only recovery verified the saved ordinary control/carry and current registry effect without repeating import.
- Worker: dskit-mio-2019-20261027.service, invocation b24240e192d74a37bed11357a3f0bfa6; run a8d4295ab7945cbc47d7b7a7f4ea703e322ad15c07d5fe3ed94d71f59a129b70, document aa41e9a69f1fa0abf7fdf87bb55003b48f87bfe8ce7c9beb8d6c78af52eb0219. Live status is in external execution-pins.json, events and worker.log.

## Next

1. Monitor the existing worker only. After all methods complete, inspect the full event stream and retained run artifact before comparison or explicit review.
2. Record measured resource use and verified solve/return summaries; update the TDD only after actual results are inspected and owner-authorized.

## Blocked / owner decisions

- Comparison and review are not authorized until the running methods complete and their result artifacts are inspected. No outcome or performance conclusion is available yet.

## Read first

- docs/architecture/decision-log.md — ADR-0278 implementation, reviews, runtime launch and helper recovery evidence.
- configs/mio-warmup-pins.json — tracked launch snapshot; external execution-pins.json is live mutable worker state.
- children/index_options/README.md — MIO packet interface and limits.

## Do not

- Change production code or the five frozen study/source JSONs while the worker runs.
- Rerun the import, repeat the study, start comparison/review early, or alter Path/TDD before actual results are inspected.
- Treat the work as predictive selection, promotion, a holdout, or a profitability claim.


# RE-ENTRY — index_options

Updated: 2026-10-27 by GPT-6. Previous notes: docs/archive/re-entry/index_options.md.

## Now

- Owner correction: A0008 retains the yearly expanding cadence and uses the best complete output from the model zoo. The selected recipe/output run/hash is not yet pinned; TCN is no longer the prescribed choice.
- The data-use TDD ships as docs/decisioning/technical-design.json plus self-contained technical-design.html. Both chart and number line use the same 49 window records, with folds, mathematical populations/functions, 13 config pins and 10 execution records. The managed canvas mirrors the canonical snapshot.
- Recorded M51/MLP folds explain the existing 2020 MIO dependency. They do not select the future zoo winner. The TDD records the 2020 exposure footprint and provenance limits; saved results are unchanged.
- docs/plans/mio-json contains study plus plan/run/compare JSON designs for sparse ticker/DTE pairs, frozen cohorts and sequential packet exposure. They are design-only; the proposed calendar is not adopted by the TDD and the required wrapper nodes do not exist yet.
- Reviewed candidate 3d5f6411: both independent skeptic follow-ups PASS, zero findings. On 2026-10-27 the owner confirmed acceptance of those reviews and directed merge and purge. This resolves the publication-only fresh-context hold for this packet; the retained reports remain accurately labeled as follow-ups. Five focused manifest/docs tests passed; JSON/hash/purge checks, canvas TypeScript and browser checks passed. No market execution or protected-window read.

## Next

1. Pin the selected complete model-zoo output: candidate set, comparison contract, applicable promotion/eligibility evidence, selection JSON, recipe and exact forecast artifact/run hashes.
2. Supply the sparse 2019-qualified ticker/DTE set when the owner decides its criterion and exact periods; those choices were explicitly deferred.
3. Agree the first MIO packet's history, entry and settlement windows plus frozen formulation cohort. Previously exposed 2020 is development; predictive validation already used 2020-23.
4. Implement the missing generic study wrappers only under an approved implementation packet before treating the design JSONs as executable.

## Blocked / owner decisions

- Exact zoo winner/output pin, 2019 admission rule/pairs, future MIO dates/cohort and HPO allocation are undecided. The TDD distinguishes these from unrecovered historical provenance.
- The separate aggregate A0007 gate execution is unpinned. Legacy 2020 identity bound params/counts rather than original source bytes; the TDD discloses that limitation.
- Existing Fable/scenario limitations and results remain in the prior memos: restricted-program LP certificate, American assignment/broker margin/intraday modeling gaps and prior minor test-coverage backlog.
- 2024-25 remains the separately authorized single-opening holdout; 2026 is permanently closed. No opening is authorized by publishing these documents.

## Read first

- docs/decisioning/path.csv and technical-design.html / technical-design.json.
- docs/plans/README.md section 8 and docs/plans/mio-json/study.json.
- Root docs/architecture/decision-log.md, ADR-0278 publication and TDD amendments.
- docs/memos/2026-10-26-shock-rows-2020-test.md and its saved evidence directory.
- Root/child AGENTS.md, docs/skills/implementation-workflow.md and skeptic-review.md.

## Do not

- Open protected data, run studies or promote a recipe from this documentation task.
- Treat proposed packet dates, design-only JSONs or a recorded dependency as a selected executable plan.
- Change owner decisions without a new instruction; edit saved 2020 results; reset other worktrees.
- Claim an unrestricted optimum for LP-screened joint rows or use MIO returns to select predictive outputs.

---

# RE-ENTRY — index_options

Updated: 2026-10-27 by GPT-6. Previous notes: docs/archive/re-entry/index_options.md.

## Now

- Owner correction: A0008 retains the yearly expanding cadence and uses the best complete output from the model zoo. The selected recipe/output run/hash is not yet pinned; TCN is no longer the prescribed choice.
- The data-use TDD ships as docs/decisioning/technical-design.json plus self-contained technical-design.html. Both chart and number line use the same 49 window records, with folds, mathematical populations/functions, 13 config pins and 10 execution records. The managed canvas mirrors the canonical snapshot.
- Recorded M51/MLP folds explain the existing 2020 MIO dependency. They do not select the future zoo winner. The TDD records the 2020 exposure footprint and provenance limits; saved results are unchanged.
- docs/plans/mio-json contains study plus plan/run/compare JSON designs for sparse ticker/DTE pairs, frozen cohorts and sequential packet exposure. They are design-only; the proposed calendar is not adopted by the TDD and the required wrapper nodes do not exist yet.
- Publication candidate 3d5f6411: both existing independent follow-ups PASS, zero findings; required fresh contexts unavailable, so main merge remains blocked and only the review branch is authorized. Five focused manifest/docs tests passed, JSON/hash/purge checks passed, canvas TypeScript zero, and browser checks passed all 15 filter states and 49 selections. No new fit, score, replay or protected-window read.

## Next

1. Obtain two fresh final reviews on unchanged candidate 3d5f6411 before merging main; current independent follow-ups do not close that process gate.
2. Pin the selected complete model-zoo output: candidate set, comparison contract, applicable promotion/eligibility evidence, selection JSON, recipe and exact forecast artifact/run hashes.
3. Supply the sparse 2019-qualified ticker/DTE set when the owner decides its criterion and exact periods; those choices were explicitly deferred.
4. Agree the first MIO packet's history, entry and settlement windows plus frozen formulation cohort. Previously exposed 2020 is development; predictive validation already used 2020-23.
5. Implement the missing generic study wrappers only under an approved implementation packet before treating the design JSONs as executable.

## Blocked / owner decisions

- Exact zoo winner/output pin, 2019 admission rule/pairs, future MIO dates/cohort and HPO allocation are undecided. The TDD distinguishes these from unrecovered historical provenance.
- The separate aggregate A0007 gate execution is unpinned. Legacy 2020 identity bound params/counts rather than original source bytes; the TDD discloses that limitation.
- Existing Fable/scenario limitations and results remain in the prior memos: restricted-program LP certificate, American assignment/broker margin/intraday modeling gaps and prior minor test-coverage backlog.
- 2024-25 remains the separately authorized single-opening holdout; 2026 is permanently closed. No opening is authorized by publishing these documents.

## Read first

- docs/decisioning/path.csv and technical-design.html / technical-design.json.
- docs/plans/README.md section 8 and docs/plans/mio-json/study.json.
- Root docs/architecture/decision-log.md, ADR-0278 publication and TDD amendments.
- docs/memos/2026-10-26-shock-rows-2020-test.md and its saved evidence directory.
- Root/child AGENTS.md, docs/skills/implementation-workflow.md and skeptic-review.md.

## Do not

- Open protected data, run studies or promote a recipe from this documentation task.
- Treat proposed packet dates, design-only JSONs or a recorded dependency as a selected executable plan.
- Change owner decisions without a new instruction; edit saved 2020 results; reset other worktrees.
- Claim an unrestricted optimum for LP-screened joint rows or use MIO returns to select predictive outputs.

---

# RE-ENTRY — index_options

Updated: 2026-10-26 by GPT-6. Previous notes: docs/archive/re-entry/index_options.md.

## Now

- Publication integration combines main 64f95755 (scenario repricer) and Fable 1fd8d7ac (MIO candidate bf39ae97 plus the 2020 memo). Reviewed candidate 254f4ae4: two fresh independent GPT-6 lenses PASS, C0/M0. Runtime/configs/results retain parent blobs; only the exact manifest adds eight approved evidence paths and fixes its stale count.
- ADR-0278 MIO additions are default-off: LP group screen, per-contract and short-notional reserve floors, generic joint rows, and trailing-beta common-shock loss limits. With joint rows the LP screen restricts candidates and can exclude useful hedge groups; its certificate is for that restricted program.
- Fable's completed 2020 test: shock rows net +$4,197.20, stress +$3,212.70, TWR +12.14%, marked drawdown 37.62%; no-shock net −$8,908.05; equal-weight stock comparison +$7,354. No timeouts in either method. M51 fitted forecasts where available, fallback elsewhere; seven BA books dominate. Saved results and limitations: docs/memos/2026-10-26-shock-rows-2020-test.md and its data directory.
- Eight saved 2019 weeks with screen plus short-notional 0.2 certified in 0.4–11 seconds; v11 had five timeouts in those weeks. This changes economic choices as well as runtime. No new backtest or full suite is part of publication.
- Prior audited results stand: old funded M05 at 28–32 DTE net +$6,800.05, stress +$403.80; full-DTE v11 net −$7,804.40, 34/53 timeout skips. Both original memos and the completed canvas remain preserved. Prediction leaders remain M51/M53.
- Separate JSON diagnostic: OptionScenarioReprice reprices a synthetic book under named forward/IV/time/rate shocks; sample worst declared loss $7,492.72 at expiry selloff. No probabilities, fills or decision eligibility. Reviewed scenario candidate a2b9f0a2 had two clean final lenses.

## Next

1. Publication is authorized for combined main and the retained Fable branch. Integration evidence: 1,447 focused tests passed, 13 skipped; corrected manifest/docs five passed; independent integration 21 passed plus six inventory probes. No full-suite or historical replay rerun.
2. Decide where to register the 2020 run config, whether hedge groups may bypass the screen, and how to calibrate loss_fraction and moves. Preserve free option legs, integer quantities and cash.
3. A 2019 comparison of the new MIO remains proposed; no new study is launched by this integration. Audit forecast plausibility, BA concentration and whether the shock rule mainly acts as a loss budget.
4. Use the separate scenario JSON for hypothetical diagnostics only. Its forward/IV/time/rate shocks are not the MIO's terminal beta-shock rows.

## Blocked / owner decisions

- Owner authorized publishing the completed work. The 2020 execution approval and evidence are recorded in Fable's ADR-0278 amendment; this publication opens no additional window. Locked A0001–A0008 remain binding; 2024–25 and 2026 remain sealed.
- Fable's carried Minors: beta_lookback, funding floor, minimum-pair and timeout-None test coverage; no upper shock-move bound; restricted-program certificate label. American assignment, broker margin and intraday fills are unmodeled; short-notional 0.2 is a research charge.
- Scenario Minor: very small represented shocks can leave float marks unchanged within the declared gross-value envelope.
- Prior installed-venv CLI mismatch was avoided by using candidate PYTHONPATH; pre-existing E702 in test_ledger_studies.py remains. Exact-manifest omissions reproduced on both parents and are corrected: eight explicit memo/evidence paths, strict equality and count 773.

## Read first

- Root/lane AGENTS.md and docs/skills/implementation-workflow.md.
- docs/decisioning/path.csv and canonical ADR-0278, including the 2026-10-26 amendment.
- docs/memos/2026-10-26-shock-rows-2020-test.md and its publication addendum.
- docs/memos/2026-10-26-mio-high-level-status.md and docs/memos/2026-10-25-prescription-session-results.md.
- configs/run-option-scenario-stress.json and docs/research/scenario-stress/2026-10-26-option-book-repricing.md.

## Do not

- Do not open holdout/2026, pull Theta data, change Path/Current Work, or edit the saved v11 canvas or 2020 evidence.
- WSL2 only; project venv, numerical threads 1. Preserve other worktrees and the saved Fable conversation.
- Do not claim an unrestricted optimum for LP-screened joint rows, or treat historical research gains as promotion evidence.

---

## Archived 2026-10-26 — publication integration: scenario-stress handoff

# RE-ENTRY — index_options

Updated: 2026-10-26 by GPT-6. Previous note: docs/archive/re-entry/index_options.md.

## Now

- JSON scenario/stress diagnostic: `configs/run-option-scenario-stress.json` declares a synthetic same-expiry index condor and five forward/IV/time/rate scenarios. Generic `dskit.pipeline.option_pricing.OptionScenarioReprice` fully reprices each leg and reports hypothetical P&L and worst declared loss; never decision-eligible.
- Reviewed candidate `a2b9f0a2` against base `857d9a6e`. Fresh correctness and integration lenses (`/root/scenario_final_correctness_a2`, `/root/scenario_final_integration_a2`) each found zero unresolved Critical/Major. Shared Black-76 and smile bodies match base.
- Focused pricing, child config and docs checks: 174 passed, 6 skipped. Related shared callers: 638 passed, 10 skipped. WSL CLI validate/plan/run succeeded and persisted the JSON report. Ruff and diff checks passed. Full suite not run.
- Synthetic sample's largest declared loss is $7,492.72 at the expiry selloff. This is a model-mark what-if, with no probability, fill, fee, liquidity or margin claim. Research: `docs/research/scenario-stress/2026-10-26-option-book-repricing.md`.
- ADR-0278 full-DTE v11 remains a separate completed audit: net −$7,804.40, 34/53 timeout skips; best prior funded M05 net +$6,800.05 with $403.80 stress. Details: `docs/memos/2026-10-26-mio-high-level-status.md` and `docs/memos/2026-10-25-prescription-session-results.md`.

## Next

1. Edit the synthetic JSON book and named shocks for another hypothetical scenario; preserve the numeric refusal envelope and quote-currency units. Do not use the diagnostic as trading approval.
2. Continue the separately authorized Fable 5.1 MIO/methods/speed investigation from its saved session; check its current service status before acting. Do not duplicate its job.
3. Audit MIO concentration, quote artifacts, near-zero-debit books, fill failures and timeout selection before any further 2019 tuning. Predictive packet six under proposed ADR-0277 stays separate.

## Blocked / owner decisions

- Minor review backlog: extremely small represented IV/rate shocks may survive input arithmetic yet leave the final float mark unchanged. The 1e9 gross-value envelope bounds the effect to float noise; no decision eligibility is claimed.
- The child exact-manifest test omits two unrelated memo files already present at base `857d9a6e`; this predates the scenario build. No full suite rerun was requested.
- Owner decisions for ADR-0278/Fable and the locked Path A0001–A0008 remain in force. Holdout 2024–25 and 2026 are sealed.

## Read first

- Root and lane `AGENTS.md`; `docs/skills/implementation-workflow.md`.
- `children/index_options/README.md` and `configs/run-option-scenario-stress.json`.
- `docs/research/scenario-stress/2026-10-26-option-book-repricing.md`.
- `docs/memos/2026-10-26-mio-high-level-status.md` and the detailed prescription memo.
- `docs/decisioning/path.csv` and canonical ADR-0278 in `docs/architecture/decision-log.md`.

## Do not

- Do not open holdout/2026, pull Theta data, alter owner-only Path/Current Work or delete other studies' evidence.
- WSL2 only; use the project's venv. Preserve other workloads and Fable's saved session.

## Archived 2026-10-26 — publication integration: Fable MIO handoff

# RE-ENTRY — index_options

Updated: 2026-10-26 by Claude Fable 5.1. Previous note: docs/archive/re-entry/index_options.md.

## Now

- Prescription is canonical ADR-0278 (historical sealed labels ADR-0276); prediction ADR-0276; proposed tuning ADR-0277. The 2026-10-26 amendment ("build now") records the MIO speed candidate, the beta-shock control and the 2020 test.
- Reviewed candidate bf39ae97: `TransportPortfolioSolve.group_screen` "lp" (exact LP group screen), weekly-study method keys `reserve_per_contract` and `short_notional_fraction` (reserve floors), generic `joint_rows` (linear bounds across groups) and the method key `shock` (moves, loss_fraction of funding, beta_lookback; one joint row per common move on beta-shocked terminal loss). Two Sonnet lenses per slice, four Majors fixed, re-reviews PASS, Minors carried in the memo. 627 focused tests pass.
- Cause of the v11 timeouts: zero-reserve parity books (short boxes/conversions at displayed size, 90% unfillable). With screen plus short-notional 0.2 the eight rebuilt v11 weeks certify in 0.4–11 s (v11: 50–940 s, five timeouts).
- 2020 validation-year test (fitted M51 fold 2, same funding and policies, both methods replayed): no shock −$8,908 net, TWR −29.6%, drawdown −75.5%; shock rows (±5/10%, 10% of funding) +$4,197, TWR +12.1%, drawdown −37.6%; equal-weight buy-and-hold of the 17 names +$7,354, +16.6%, drawdown −36.6%. Seven BA books carry both years' totals. Memo: docs/memos/2026-10-26-shock-rows-2020-test.md; evidence docs/memos/data/2026-10-26-shock-rows-2020/.
- Earlier results stand: old M05 rho .03 at 28–32 DTE +$6,800 (stress $404); full-DTE v11 −$7,804 with 34/53 timeouts. Runtime/report canvas and v11 artifacts unchanged. Prediction leaders remain M51/M53.

## Next

1. Owner: where the 2020 run document lives in configs/ (now only the resolved params JSON in the memo data directory); whether to register it.
2. Owner: exact screen with hedges (keep every group, slow) versus the documented restriction (hedge groups without standalone value are dropped); a `screen` exemption per group is the cheap middle path.
3. A 2019 rerun with screen, short-notional 0.2 and shock rows, as v12, then both years side by side; calibrate loss_fraction and moves before, not after, reading 2020 again.
4. Carried Minors: tests for beta_lookback, `max(0, funding)`, the min-pairs threshold and timeout-None losses; an upper bound on moves; mark a restricted certificate.
5. Forecast sanity gate for directional books with implausible modeled returns (HON 69% in two months in 2019).

## Blocked / owner decisions

- Owner approved the build and the 2020 test on 2026-10-26; merge/push of the candidate was requested with the wrap.
- Holdout 2024–25 stays closed; 2026 sealed. 2021–2023 validation years unopened by this lane.
- American assignment, broker margin and intraday fills unmodeled; the 0.2 short-notional charge is a stand-in.
- Known unrelated test failure: `test_the_module_runs_as_a_command_and_reports_exit_codes` (installed venv dskit lacks option_structures); E702 at test_ledger_studies.py:1878 predates this work.

## Read first

- Root/lane AGENTS.md and docs/skills/implementation-workflow.md.
- docs/decisioning/path.csv: locked A0001–A0008 (A0003 windows: 2020–2023 validation).
- docs/memos/2026-10-26-shock-rows-2020-test.md, then docs/memos/2026-10-26-mio-high-level-status.md.
- ADR-0278 and its 2026-10-26 amendment in docs/architecture/decision-log.md.

## Do not

- Do not open holdout/2026, pull Theta data, modify Path/Current Work, or edit the v11 canvas or its artifacts.
- WSL2 only; /home/russell/dskit/.venv/bin/python -B, numerical threads 1; one heavy study worker.
- Do not treat the lp-screened certificate as the full optimum when joint rows are present.

## Archived 2026-10-26 — pre-scenario-stress wrap note
## Archived 2026-10-26 — Fable MIO candidate and 2020 shock-row test

# RE-ENTRY — index_options

Updated: 2026-10-26 by GPT-6. Previous note: docs/archive/re-entry/index_options.md.

## Now

- Prescription is canonical ADR-0278; historical sealed labels remain ADR-0276. Prediction is ADR-0276; proposed tuning ADR-0277.
- High-level memo: docs/memos/2026-10-26-mio-high-level-status.md. It includes all 11 traded tickers and 17 dated books from the best funded MIO. Detailed history: docs/memos/2026-10-25-prescription-session-results.md.
- Best completed funded experiment: old M05 rho .03 at 28–32 decision DTE; net $6,800.05, stressed $403.80, equity $41,800.05 on $35,000 contributed, time-weighted return 13.44%, marked drawdown 65.88%. Four of ten old methods completed; six unscored. Same-year screen and base-MLP fallback limit interpretation.
- Full-DTE v11 COMPLETED: all 53 weeks/252 sessions; 17 selected, 34 timeout skips, one cash, one ineligible. 13/127 selected books filled; 256 contracts, eight tickers. Net −$7,804.40, stressed −$10,406.65, equity $27,195.60, TWR −16.29%, drawdown 62.18%; no open positions/errors.
- Independent saved-record replay passed. Parent reconciled dates, quantities, fees, P&L/stress, deposits, NAV/drawdown and source identities. All 34 skipped weeks had positive feasible incumbents with gap above $50. Native bounds trusted as approved.
- Service index-options-2019-full-dte-v11.service ended 2026-10-26 13:36:49 UTC. Peak memory9.5G/swap3.0G. All sources/tests/report remain unchanged; no optimization/full suite rerun for memo closeout.
- Runtime/report: /home/russell/.cursor/projects/home-russell-dskit/canvases/index-options-2019-condor-oracle.canvas.tsx. Raw value hash a4186a8c359d6cef1b206ce71d16bd05d346a105f4aa76bb6397e3a26773a25c. Code checkpoint82ac1ee1, approved activation565e6a28c22ce307559d1b30b8361f388b0fa0295b6fa06ce7b6da5eb0aca61b; both final code reviews C0/M0,123 focused tests/13 embedded families.
- Prediction leaders remain M51 +0.68435% and M53 +0.69034% twCRPS versus recalibrated market, positive all five regimes; M57/M64/M65 did not improve them. The trading runs use base wide-MLP64 fallback, not fitted M51.

## Next

1. Both memos landed at3aaff025 and wrap completed. Claude/Fable launched14:07:03UTC in /home/russell/wt/index-options-mio-fable-20261026; session09563c01-7415-4275-a466-2db186f3c75d, actual modelclaude-fable-5-1 verified.
2. Fable investigates candidate methods, additional MIO work and solve speed; deliver recommendations and a minimal benchmark plan. Preserve flexible leg/quantity choices and cash. Research/proposals only; no new long runs or implementation.
3. Fable service index-options-mio-fable-20261026.service is active at handoff. Prompt/model/launch receipts and eventual research-report.md live in /home/russell/.local/state/index-options-mio-fable-20261026/. Pause the completed study heartbeat; do not duplicate the Fable job.
4. Audit concentration, quote artifacts, large near-zero-debit books/boxes, fill failures and timeout selection. New universe/DTE/tie-break/timeout policies prevent attribution to DTE alone. Predictive packet six under ADR-0277 stays separate.

## Blocked / owner decisions

- Owner approved offline2019 build/ADRs/execution, local native-bounds trust, $50 gap,900-second skips, both memos before wrap, and subsequent Fable investigation; do not ask again.
- Deferred minors: tuple/list cleanup compatibility and auxiliary LP thread configuration. Quote-spread rounding boundary remains documented. American assignment/broker margin/intraday fills are unmodeled.
- Holdout2024–25 stays closed; eventual January2024 then monthly testing only after rules freeze. 2026 stays sealed.

## Read first

- Root/lane AGENTS.md and docs/skills/implementation-workflow.md.
- docs/decisioning/path.csv: locked A0001–A0008.
- docs/memos/2026-10-26-mio-high-level-status.md and detailed session memo.
- docs/memos/2026-10-21-edge-methods-round5-results.md and completion addendum.
- Canonical ADR-0278 and historical review locks in docs/architecture/decision-log.md.

## Do not

- Do not open holdout/2026, pull Theta data, modify Path/Current Work, or delete pilot/report data.
- WSL2 only; /home/russell/dskit/.venv/bin/python -B, numerical threads1; one heavy study worker; C:≥30GiB.
- Preserve completed evidence and other workloads. Fable must not silently substitute another model.


## Archived 2026-10-26 — v11 completion and Fable handoff

# RE-ENTRY — index_options

Updated: 2026-10-25 by GPT-6. Previous note: docs/archive/re-entry/index_options.md.

## Now

- Prescription is canonical ADR-0278. Its historical ADR-0276 labels remain in sealed artifacts; upstream prediction is ADR-0276, proposed tuning ADR-0277.
- Session memo: children/index_options/docs/memos/2026-10-25-prescription-session-results.md. It covers condors, caps, free integer books, funded runs, failures, next steps and all 17 fills from the best completed account run.
- Completed funded 28–32DTE: M05 rho .03 net $6,800.05, stress $403.80, final $41,800.05 on $35,000 contributed; TWR13.44%, max drawdown65.88%. Four of ten older methods completed; others unscored. 2019 base-MLP fallback, same-year screen; no forward-performance claim.
- Latest v11 full-DTE run is active: 17 pre-2019 screened tickers, supported positive DTE≤60, M05 rho .03, $10k plus $1k every14days, weekly decisions. One profit solve, $50 absolute gap, relative0,900seconds; unresolved native timeouts skip new orders and continue existing positions/deposits.
- Code checkpoint82ac1ee1; activation lock565e6a28c22ce307559d1b30b8361f388b0fa0295b6fa06ce7b6da5eb0aca61b.123 focused tests and13 embedded families passed. Both fresh final lenses passed C0/M0/new Minor0/Nit0.
- Runtime/report: /home/russell/.cursor/projects/home-russell-dskit/canvases/index-options-2019-condor-oracle.canvas.tsx. Worktree: /home/russell/wt/index-options-harvest-20261022. No source/artifact edits while service active.
- Prediction leaders remain M51 +0.68435% and M53 +0.69034% twCRPS versus recalibrated market, positive all five regimes; M57/M64/M65 completed upstream and did not improve the leaders. See round-five memo/addendum.

## Next

1. Monitor index-options-2019-full-dte-v11.service, launched 2026-10-26 03:22:52 UTC; journal confirms initialization and START M05 W1 .03. PID2713844, invocation bc5e40558c1844f08a8097651e6d1ebd. No duplicate execution.
2. When the service ends, verify raw completion plus independent audit; append results, timeout counts, P&L/drawdown/stress and full trade history to the session memo; wrap that result addendum. Hourly thread follow-up finish-2019-options-run-memo is active; pause it after final delivery.
3. Review quote artifacts, near-zero debit/high-count books, boxes, fill shortfalls and payoff concentration before more 2019 tuning. New universe/DTE/count/timeout policies prevent attribution to DTE alone.
4. Predictive packet six under proposed ADR-0277 remains separate; no new M66–M70 work here.

## Blocked / owner decisions

- Owner approved build/ADRs, offline2019 execution, trusted local native bounds, $50 gap and900-second unresolved-week skips; do not ask again.
- Saved replay independently verifies positions/caps/values/cashflow/chronology, but coherent forged native bounds are outside this approved study contract.
- Deferred minors: tuple/list cleanup compatibility, auxiliary LP thread configuration; earlier quote-spread rounding refusal remains documented. American assignment/broker margin/intraday fills are unmodeled.
- 2024–25 stays closed; owner intends eventual January2024 then month-by-month testing only after rules freeze. 2026 stays sealed.

## Read first

- Root/lane AGENTS.md and docs/skills/implementation-workflow.md.
- docs/decisioning/path.csv: locked A0001–A0008.
- docs/memos/2026-10-25-prescription-session-results.md.
- docs/memos/2026-10-21-edge-methods-round5-results.md and completion addendum.
- Canonical ADR-0278 and historical review locks in docs/architecture/decision-log.md.

## Do not

- Do not open holdout/2026, pull Theta data, modify Path/Current Work, or delete pilot data.
- WSL2 only; /home/russell/dskit/.venv/bin/python -B, numerical threads1; one heavy study worker; C:≥30GiB.
- Keep the active worktree while the background run needs it. Runtime edits invalidate its pinned identity.

## Replaced at prescription wrap, 2026-10-25

# RE-ENTRY - index_options

Updated: 2026-10-22 by GPT-6. Previous notes in docs/archive/re-entry/index_options.md.

## Now

- ADR-0276 is the canonical strike-screen ID (initially ADR-0270; the statistical-arbitrage ADR-0270 keeps that number). Latest evidence: children/index_options/docs/memos/2026-10-21-edge-methods-round5-results.md, including the 2026-10-22 completion addendum. Prediction only.
- Path A0002/A0003/A0005/A0007/A0008 stays locked. Ranked validation is 2020-23; 2019 warm-up is unranked; the 2024-25 holdout and 2026 remain sealed.
- M51 (90-input MLP 64, quantile average by market-dispersion bucket) scores +0.68435% twCRPS versus the recalibrated market, gate 233/831 versus 35.72 expected luck. M53 (plus 21-day refits) scores +0.69034%, gate 200/831. Both positive in all five regimes.
- Completed after disk relief: M57 bag blend +0.58167%, M64 66-input blend +0.54946%, M65 106-input blend +0.57846%; gates 245/241/236 of 831. Standalone 66/106-input fits +0.11294/+0.23925%, one seed each. No new blend beats M51/M53.
- Pilot root /home/russell/data/index_options/theta-strike-screen-20261018; packet 5 wall 9,554/14,400 s; scores/ 37,968,358,276 of 40,000,000,000 bytes; C: 113 GiB free after completion. Existing comparison CSVs preserve historical rows from offloaded folders.

## Next

1. Owner approval of proposed ADR-0277, then register five JSON-only tuning variants M66-M70 around M51/M53, run focused validation and A0007 analyses under the 50 GiB C: guard and 40 GB evidence cap.
2. Keep M51/M53 as leaders unless a variant meets ADR-0277's pre-registered comparison rule. Seek a separate owner decision before the 2024-25 holdout; 2026 stays sealed.
3. Later: recalibrated market inside the scorer and a serving document for the chosen four-CDF weight table.

## Blocked / owner decisions

- ADR-0277 is proposed. Root AGENTS.md requires ADR approval and permission before new config files. No packet-6 work starts until approval.
- The known pipeline purity failure predates this lane (dskit.onboarding.snapshot import in parquet.py); no code in that area changed.

## Read first

- Root and lane AGENTS.md; children/index_options/docs/decisioning/path.csv; the round-5 memo and its completion addendum; ADR-0276/0277 in docs/architecture/decision-log.md.

## Do not

- Do not read 2026 records or the 2024-25 holdout, claim trading/P&L, pull Theta data, change owner-only Path/Current Work, or delete pilot data.
- WSL2 only; /home/russell/dskit/.venv/bin/python -B, PYTHONDONTWRITEBYTECODE=1, CUBLAS_WORKSPACE_CONFIG=:4096:8 for CUDA; one heavy process at a time.


## Archived 2026-10-22 (replaced after the round-5 completion)

# RE-ENTRY - index_options

Updated: 2026-10-21 (wrap) by Claude Fable 5.1 (earlier work Opus 5.5, Sonnet 5.5). Previous notes in docs/archive/re-entry/index_options.md.

## Now

- ADR-0270 strike screen, predictability only, wrapped after round 5. Latest: children/index_options/docs/memos/2026-10-21-edge-methods-round5-results.md (M51-M63, seeds, patterns across rounds; CSVs in docs/memos/data/2026-10-20-edge-methods/ cover M01-M63 with ticker x DTE x zone tables). Before: round4-results.md (M40-M50), round3, round2, edge-methods-results.md (round 1), adjustments-results.md, walkforward-results.md.
- Path (locked): A0001-A0008 (twCRPS score, (ticker, expiry rank) cell, simple gate, yearly retraining).
- Best family: quantile average of model + recalibrated market + pooled + per-name baseline, weights learned on earlier years, on the wide MLP 64 (90 Theta chain inputs, hidden 64, dropout 0.3). M53 (weights per market-dispersion bucket, refit every 21 days) +0.69% twCRPS over the recalibrated market (t 9.8); M51 (dispersion buckets only) +0.68% (t 10.7), gate 233/831 vs 36 luck, 91 of 110 tickers positive, 21 all four years; M48 (per DTE week) +0.64%. Positive in all five regimes, 2022 +0.40%. Edge peaks at 43-49 DTE and in the right shoulder/wing; only 50-60 DTE in 2022-23 still loses.
- Standalone fits: wide MLP 64 seed 29 +0.20% over the recalibrated market, seed 11 +0.12%, seed 47 -0.02%; the three-seed bag alone +0.29%. Seed spread 0.22% is the largest uncontrolled effect: compare fits with three seeds or a bag. TCNs do not profit from the wide inputs; Greeks as weight features or post-hoc corrections never helped (rounds 3-5).
- Not run (C: drive at the owner's 30 GiB floor; documents committed and validated): M57 (recipe on the seed bag), fits mlp64-d03 (66 inputs) and wider-mlp64 (106 inputs) with M64/M65.
- Node dskit/pipeline/libs/cdf_grid_methods.py (GridCDFMethod); documents configs/run-edge-method-01..65-*.json (+31a, 33a, 50a, 57a) and configs/run-strike-screen-fits-wf-*.json / run-strike-region-scores-wf-*.json (placeholder form, resolved copies in the pilot root documents/study/); analysis_wf.py --method-rows --candidate for the gate; collect.py and summ*.py (session scratchpad) build the memo tables.
- Pilot root /home/russell/data/index_options/theta-strike-screen-20261018 (49 GB): fits/wf-*, scores/strike-region-scores-wf-*, scores/edge-method-*, analysis/, superseded/ (3.1 GB of replaced outputs). Packets: p3 13,488, p4 9,838, p5 4,454 of 14,400 s. Evidence 34.4 of 40 GB (owner cap). Host C: 30 GiB free: nothing more runs until the owner frees space.

## Next

1. Owner frees C: space, then run M57, the two fits and M64/M65 (one packet).
2. Holdout 2024-25 once, opened by the owner, for M51 and M53 (lineage M48, M29), with the seed bag in the model slot if M57 confirms.
3. Recalibrated market inside the scorer; a serving document (four CDFs + weight table per dispersion bucket + 21-day refit schedule).
4. ADRs before any of: shrunk per-ticker term in the weight law, buckets on panel columns, strike-node surface as a sequence input, scorer parallelization.

## Blocked / owner decisions

- C: drive at the 30 GiB floor (WSL vhdx grows with evidence; deleting inside WSL does not shrink it). Purge candidates listed in the wrap message; nothing under /home/russell/data is deleted without the owner.
- Push to main is refused by the session policy; owner runs: git push origin HEAD:main (branch claude/strike-fast-scan-20261018 is pushed).
- tests/pipeline purity failure predates the lane (dskit.onboarding.snapshot in parquet.py, on main since 2026-10-08).

## Read first

- CLAUDE.md; docs/decisioning/path.csv (locked rows bind: cite the id); the round-5 memo, then round 4; the last ADR-0270 entries of docs/architecture/decision-log.md.
- docs/research/distribution-modeling/2026-10-20-strike-screen-technical-design.md (design) and the 2026-10-18 records.

## Do not

- Never read 2026 market records or the 2024-2025 holdout before the owner opens it; no profitability claim.
- Never write options-* stores, start/stop Theta pulls, call 25503, or delete under /home/russell/data.
- WSL2 only; /home/russell/dskit/.venv/bin/python -B; PYTHONDONTWRITEBYTECODE=1; CUBLAS_WORKSPACE_CONFIG=:4096:8 for CUDA fits; one heavy process at a time (host memory guard kills at about 14 GiB); keep C: at or above 30 GiB free.
- Owner-only Path/Current Work; R5 and the R6 packet untouched; no new architecture or input work without an owner ask.
- Every document that runs (fit, scoring, method) is saved in children/index_options/configs/ in the committed placeholder form and registered in tests/test_configs.py (owner rule 2026-10-20).

---

# RE-ENTRY - index_options

Updated: 2026-10-20 by Claude Opus 5.5 (earlier work Sonnet 5.5, Fable 5.1). Previous note in docs/archive/re-entry/index_options.md.

## Now

- ADR-0270 strike screen. Latest: children/index_options/docs/memos/2026-10-20-edge-methods-round2-results.md (20 methods; CSVs in docs/memos/data/2026-10-20-edge-methods/). Before: edge-methods-results.md (round 1), adjustments-results.md (R1/R2), walkforward-results.md.
- Path (locked): A0001-A0008 (twCRPS score, (ticker, expiry rank) cell, simple gate, yearly retraining).
- Best: M16 quantile average of model + recalibrated market + pooled + per-name baseline, weights per DTE week, learned on earlier years: vs recalibrated market +0.55% twCRPS (t 9.6), raw market +0.66%, per-name baseline +2.6%; positive in all five regimes; gate 238/831 vs 28 luck. Rolling 21-day stacks M11/M12 +0.50%, 2022 positive. Seed 29 reproduces the stack (M20). Edge largest at 36-49 DTE and in the right tail; 2022 beyond 4 weeks still loses.
- Node dskit/pipeline/libs/cdf_grid_methods.py (GridCDFMethod: pit_map, linear_pool, best_component, binary_gbm, beta_pool, quantile_average; rolling refits, recency weights, external components); documents configs/run-edge-method-01..20-*.json; analysis_wf.py --method-rows for the gate.
- Pilot root /home/russell/data/index_options/theta-strike-screen-20261018: scores/edge-method-*, analysis/edge-method-*, fits/wf-r1s29 (seed 29; fold 1 skipped). Evidence 14.9 of 16 GB (owner raised the cap); superseded sets moved under scores/superseded-*.

## Next

1. Rolling quantile average per DTE week (M16 + M12); a regime input for long-DTE weights in rate shocks; raise the warm-up fold ceiling so seed 29 / R2 have 2019.
2. Holdout 2024-25 once for M16, rolling M16, M08 (owner opens it).
3. Recalibrated market inside the scorer; a serving document for the stack (four CDFs + weight table per DTE week).

## Blocked / owner decisions

- git push fails from this session (GitHub credentials; WSL-Windows interop down). Owner runs: git push origin claude/strike-fast-scan-20261018 && git push origin HEAD:main.
- tests/pipeline purity failure predates the lane (dskit.onboarding.snapshot in ParquetStreamRows, on main).

## Read first

- CLAUDE.md; docs/decisioning/path.csv (locked rows bind: cite the id); the adjustments memo; the last ADR-0270 entries of docs/architecture/decision-log.md.
- docs/research/distribution-modeling/2026-10-20-strike-screen-technical-design.md (design) and the 2026-10-18 records.

## Do not

- Never read 2026 market records or the 2024-2025 holdout before the owner opens it; no profitability claim.
- Never write options-* stores, start/stop Theta pulls, call 25503, or delete under /home/russell/data.
- WSL2 only; /home/russell/dskit/.venv/bin/python -B; PYTHONDONTWRITEBYTECODE=1; CUBLAS_WORKSPACE_CONFIG=:4096:8 for CUDA fits; one heavy process at a time (host memory guard kills at about 14 GiB).
- Owner-only Path/Current Work (edit only with explicit owner permission); R5 and the R6 packet untouched.

---

## Archived 2026-10-21 (replaced by the round-4 note)

# RE-ENTRY - index_options

Updated: 2026-10-20 by Claude Fable 5.1 (earlier work Opus 5.5, Sonnet 5.5). Previous note in docs/archive/re-entry/index_options.md.

## Now

- ADR-0270 strike screen, predictability only. Latest: children/index_options/docs/memos/2026-10-20-edge-methods-round3-results.md (39 methods, six fitted variants, training diagnosis, Theta Greeks check; CSVs in docs/memos/data/2026-10-20-edge-methods/). Before: round2-results.md, edge-methods-results.md (round 1), adjustments-results.md (R1/R2), walkforward-results.md.
- Path (locked): A0001-A0008 (twCRPS score, (ticker, expiry rank) cell, simple gate, yearly retraining).
- Best family: quantile average of model + recalibrated market + pooled + per-name baseline, weights learned on earlier years. M29 (weights per market-dispersion bucket) +0.59% twCRPS over the recalibrated market (t 9.4); M26 (21-day refits per DTE week) +0.58%; M33 (eight-variant model bag in the model slot) +0.56%, gate 241/831 vs 28 luck; M16 was +0.55%. Seven methods positive in all five regimes. Edge peaks at 43-49 DTE and in the right shoulder/wing; 2022 beyond 4 weeks still loses.
- Standalone models: none beats the recalibrated market (MLP +0.03%, R1 TCN -0.13%, GRU -0.32%, wide 90-input -0.26%); best epoch is 1-2 in 22 of 36 fold fits; the limit is the inputs, not capacity or optimizer. Inside the stack every model gives the same +0.55%.
- Theta Greeks/volume/OI/depth/own IV: 24 panel inputs omitted by the 66-input arm were tried as model inputs (M36) and as conditioning features (M37 -1.26%, M38 -0.99%, M39 +0.35% vs M34 +0.54%). No added information. The node reads panel columns for any kind via feature_source.
- Node dskit/pipeline/libs/cdf_grid_methods.py (GridCDFMethod: pit_map, linear_pool, best_component, binary_gbm, beta_pool, quantile_average, location_scale; rolling refits, level bands, feature weights, external components and feature_source); documents configs/run-edge-method-01..39-*.json (+31a, 33a); analysis_wf.py --method-rows --candidate for the gate.
- Pilot root /home/russell/data/index_options/theta-strike-screen-20261018: fits/wf-{r1,r1s29,gru,mlp,mix5,l3,s47,wide}, scores/strike-region-scores-wf-*, scores/edge-method-*, analysis/. Refused warm-up folds: seed 29, seed 47, GRU 1 and 3, wide 3 (monitor still improving at 150 epochs). Packets: p3 13,488/14,400 s, p4 2,708 s. Evidence 22 of 24 GB (owner cap).

## Next

1. Combined recipe: quantile average, weights per dispersion bucket, refit every 21 days, MLP or the eight-variant bag in the model slot. Candidate for the holdout.
2. Holdout 2024-25 once, opened by the owner, for that recipe and M29/M33.
3. Recalibrated market inside the scorer; a serving document (four CDFs + weight table + refit schedule).
4. Owner decision: raise the warm-up-fold ceiling (about one packet) so every variant has 2019 rows.

## Blocked / owner decisions

- git push fails from this session (GitHub credentials unreachable). Owner runs: git push origin claude/strike-fast-scan-20261018 && git push origin HEAD:main.
- tests/pipeline purity failure predates the lane (dskit.onboarding.snapshot in parquet.py, on main since 2026-10-08).

## Read first

- CLAUDE.md; docs/decisioning/path.csv (locked rows bind: cite the id); the round-3 memo; the last ADR-0270 entries of docs/architecture/decision-log.md.
- docs/research/distribution-modeling/2026-10-20-strike-screen-technical-design.md (design) and the 2026-10-18 records.

## Do not

- Never read 2026 market records or the 2024-2025 holdout before the owner opens it; no profitability claim.
- Never write options-* stores, start/stop Theta pulls, call 25503, or delete under /home/russell/data.
- WSL2 only; /home/russell/dskit/.venv/bin/python -B; PYTHONDONTWRITEBYTECODE=1; CUBLAS_WORKSPACE_CONFIG=:4096:8 for CUDA fits; one heavy process at a time (host memory guard kills at about 14 GiB).
- Owner-only Path/Current Work (edit only with explicit owner permission); R5 and the R6 packet untouched; no new architecture or input work without an owner ask.
- Every document that runs (fit, scoring, method) is saved in children/index_options/configs/ in the committed placeholder form and registered in tests/test_configs.py; the pilot root documents/study/ holds only the resolved copies (owner rule 2026-10-20).

---

## Archived 2026-10-21 (replaced by the round-5 wrap note)

# RE-ENTRY - index_options

Updated: 2026-10-21 by Claude Fable 5.1 (earlier work Opus 5.5, Sonnet 5.5). Previous note in docs/archive/re-entry/index_options.md.

## Now

- ADR-0270 strike screen, predictability only. Latest: children/index_options/docs/memos/2026-10-20-edge-methods-round4-results.md (M40-M50: Greeks/wide inputs with other architectures; CSVs in docs/memos/data/2026-10-20-edge-methods/ cover M01-M50). Before: round3-results.md, round2-results.md, edge-methods-results.md (round 1), adjustments-results.md (R1/R2), walkforward-results.md.
- Path (locked): A0001-A0008 (twCRPS score, (ticker, expiry rank) cell, simple gate, yearly retraining).
- Best family: quantile average of model + recalibrated market + pooled + per-name baseline, weights learned on earlier years. New best M48 (wide MLP 64 in the model slot, weights per DTE week) +0.64% twCRPS over the recalibrated market (t 11.1), positive in all five regimes incl. 2022 +0.32%, gate 252/831 vs 31 luck, 21 tickers positive all four years; the 2022 long-DTE loss is gone. M47 (wide MLP 32) +0.60%; M29 (dispersion buckets) +0.59%; M26 (21-day refits) +0.58%; M33/M50 (model bags) +0.56%. Edge peaks at 43-49 DTE (M48 +1.20%) and in the right shoulder/wing.
- Standalone models: the wide MLP 32 (90 inputs) is the first above the recalibrated market, +0.18%; wide MLP 64 +0.12% (at par in 2022); 66-input MLP +0.03%; every TCN/GRU below (R1 -0.13%, wide TCN 16 -0.26%, wide TCN 32 -0.10%). The wide inputs help an MLP, not a TCN. Best epoch still 1-2 in most folds; standalone gates at luck.
- Theta Greeks/volume/OI/depth/own IV as weight features (M39-M42, M46: +0.32% to +0.53%) stay below M34's three market-shape features (+0.54%); as post-hoc corrections they lose (M37, M38, M43 on the M29 stack -0.31%, M44 -1.39%, M45 -1.27%). Stop that line. The node reads panel columns for any kind via feature_source.
- Node dskit/pipeline/libs/cdf_grid_methods.py (GridCDFMethod: pit_map, linear_pool, best_component, binary_gbm, beta_pool, quantile_average, location_scale; rolling refits, level bands, feature weights, external components and feature_source); documents configs/run-edge-method-01..50-*.json (+31a, 33a, 50a) and configs/run-strike-screen-fits-wf-*.json / run-strike-region-scores-wf-*.json (placeholder form); analysis_wf.py --method-rows --candidate for the gate.
- Pilot root /home/russell/data/index_options/theta-strike-screen-20261018: fits/wf-{r1,r1s29,gru,mlp,mix5,l3,s47,wide,wide-mlp,wide-mlp64,wide-tcn32}, scores/strike-region-scores-wf-*, scores/edge-method-*, analysis/ (round-4 analyses under the short name edge-method-NN), superseded/. Refused folds: seed 29, seed 47, GRU 1 and 3, wide 3, wide TCN 32 fold 1. Packets: p3 13,488/14,400 s, p4 9,838/14,400 s. Evidence 29.3 of 32 GB (owner cap, raised 2026-10-20).

## Next

1. Combined recipe: quantile average, weights per dispersion bucket (M29), refit every 21 days (M26), wide MLP 64 in the model slot. Candidate for the holdout with M48 and M29.
2. Seeds 29 and 47 of the wide MLP 64, and a hidden-64 dropout-0.3 fit on the 66 inputs (three fits) to pin the input effect. Then the holdout 2024-25 once, opened by the owner.
3. Recalibrated market inside the scorer; a serving document (four CDFs + weight table + refit schedule).
4. Owner decision: raise the warm-up-fold ceiling (about one packet) so every variant has 2019 rows.

## Blocked / owner decisions

- Branch pushes work from this session; the push to main is refused by the session policy. Owner runs: git push origin HEAD:main.
- tests/pipeline purity failure predates the lane (dskit.onboarding.snapshot in parquet.py, on main since 2026-10-08).

## Read first

- CLAUDE.md; docs/decisioning/path.csv (locked rows bind: cite the id); the round-4 memo (then round 3); the last ADR-0270 entries of docs/architecture/decision-log.md.
- docs/research/distribution-modeling/2026-10-20-strike-screen-technical-design.md (design) and the 2026-10-18 records.

## Do not

- Never read 2026 market records or the 2024-2025 holdout before the owner opens it; no profitability claim.
- Never write options-* stores, start/stop Theta pulls, call 25503, or delete under /home/russell/data.
- WSL2 only; /home/russell/dskit/.venv/bin/python -B; PYTHONDONTWRITEBYTECODE=1; CUBLAS_WORKSPACE_CONFIG=:4096:8 for CUDA fits; one heavy process at a time (host memory guard kills at about 14 GiB).
- Owner-only Path/Current Work (edit only with explicit owner permission); R5 and the R6 packet untouched; no new architecture or input work without an owner ask.
- Every document that runs (fit, scoring, method) is saved in children/index_options/configs/ in the committed placeholder form and registered in tests/test_configs.py; the pilot root documents/study/ holds only the resolved copies (owner rule 2026-10-20).


---

## Previous note — 2026-10-27 (before full-year warm-up launch)

# RE-ENTRY — index_options

Updated: 2026-10-27 by GPT-6 Luna. Previous note archived in docs/archive/re-entry/index_options.md.

## Now

- Owner-approved executable MIO packet steps 1–3 are complete on ab9b6a445c1f40a4a7ffcd1d138cc3090d36eb9e; code, tests, contracts and dependencies match reviewed candidate 83efeedc8481e4deef778f7ad811fd2d4c2b8e87 byte-for-byte. Only commit metadata was repaired; merge tree is also unchanged (3c9d41e51d86dbb1f8f4a92071f85f30ff65c70a).
- Final Luna correctness and integration/adjudication reviews completed on the same candidate. Final disposition: C0/M0/m1/N0. The first report’s comparison-order Major is retained and resolved by independent adjudication as not proven; comparison-order wording remains a deferred Minor. Reports: /root/mio_luna_correctness_final, /root/mio_luna_integration_final.
- Correctness review ran 7 focused tests, all passed. Integration/adjudication completed its static matrix and retained-check inspection without independent tests. Prior implementation check: 130 focused passed, 128 deselected; known base purity failure remains reproduced and unchanged.
- Current pins describe the same exposed 2020-02-24..2020-03-09 development packet: selection 2d8fc34f, debug 535c4d43, comparison ea48c192; all four methods completed exact replay. This is engineering evidence only, not a promotion or profit claim.
- TDD records 227 windows, 18 config pins, 14 run records; selected model-zoo output M53 is pinned. 2019 admission remains deferred. The historical original onboarding bytes remain unattested.

## Next

1. Owner decision for step 4: choose the first fresh packet’s dates and frozen cohort; decide whether and how to admit 2019.
2. After that decision, prepare the bounded packet for review. Stop before freezing or opening any new data window.

## Blocked / owner decisions

- Step 4 requires owner choices for first fresh packet dates/cohort and the 2019 admission criterion. No such packet is frozen or opened.
- No additional aggregate comparison attestation prerequisite was adopted; comparison remains descriptive. Close and explicit review enforce their attested receipt contracts.

## Read first

- docs/architecture/decision-log.md — executable MIO evidence and final review adjudication.
- children/index_options/docs/decisioning/path.csv and technical-design.json.
- children/index_options/configs/mio-selection.json and mio-debug.json.
- docs/plans/mio-json/study.json.

## Do not

- Open or read protected windows, run another study, or begin step 4 before the owner decision.
- Treat comparison as a winner-selection gate or claim MIO profitability/promotion.
- Change the locked Path decisions, refresh saved outputs, or touch other worktrees.

---
