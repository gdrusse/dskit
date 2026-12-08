# RE-ENTRY - index_options

Updated 2026-12-07 by Claude Opus 5.5 (copula design session, begun on Claude Fable 5.2; (B) carried unchanged from the 2026-12-05 note). Two workstreams share this lane: (A) option-mispricing research: cell test per scored year, ITM classifier scored 2020-2023, copula design decided (nothing built); and (B) the options-edge build, MIO chain and efficiency corrections (other session).

## Now

- **Direction (Path A0011):** find, confirm and size option mispricing that survives costs: (1) statistical tests flag cells, (2) an ML model, (3) the MIO sizes. Stage 3 is not defined: do not anchor on it.
- **(A) Procedure locked by the owner (Path A0012, A0013):** for a scored year Y the cell test runs on bets expiring 2017-01-01 to 31 Dec of Y-1 (sell and buy separate 10% families); the frozen classifier is refitted on all rows up to that date and scored on year Y's rows of those cells.
- **(A) Cells per year (all sell side):** 2020: 2,477; 2021: 1,053; 2022: 1,680; 2023: 2,259. Recomputed independently from the per-test rows, 0 differences.
- **(A) Classifier:** LightGBM, setting `r2_60`, 9 features, both chosen on 2017-2019 only (17 + 65 tuning settings, feature selection 49 -> 9, fit check). Document: `docs/explanations/itm-classifier-training.pdf`.
- **(A) Yearly result (memo `docs/memos/2026-12-07-itm-classifier-yearly-2020-2023.md`):** log loss / AUC: 2020 0.287 / 0.71; 2021 0.319 / 0.81; 2022 0.330 / 0.84; 2023 0.174 / 0.82. Beats the constant guess every year. Puts under-predicted in 2021 and 2022 (2022: 11.3% said, 20.2% realized). Per-cell table: `docs/memos/data/2026-12-07-itm-walkforward/cells-2020-2023.csv`.
- **(A) Against the market (memo `docs/memos/2026-12-07-itm-classifier-vs-market.md`):** model vs Black-76 N(d2) at mid, paired log loss by expiry week: 2020 −0.019 (t −1.3; Brier t −3.3), 2021 +0.011 (t 0.5), 2022 +0.025 (t 2.2, market better: puts), 2023 −0.008 (t −5.0). Model wins on calls 2020-2022 and puts 2023. Market probability is risk-neutral and skew-free: approximate.
- **(A) Copula decided by the owner (Path A0014, document `joint-scenarios-design.pdf`):** Student t from `julia/DskitCopulas` on daily returns 2017..Y-1 (all of a stock's sessions, dependence only), 125-day minimum, shrinkage and nu by forward quarterly holdout, sqrt(shorter/longer) across expiries, crossing from the classifier on flagged options, depth from pooled overshoot history; checks per days-to-expiry range on 2020-2023. Built on branch `opus/copula-test-20261208` (`joint_runs.py`, `joint_checks.py`, ADR-0331 amendment 2); nothing run on real data.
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
5. Graduation candidates (review nit, 2026-12-08): `HorizonTable` and `DailyCloses` in `index_options/joint_runs.py` use no index_options concept; move them into dskit when a second project needs them.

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
