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
