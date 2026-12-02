# Decisioning

CSV is the store (`actions.csv`, `path.csv`). This README is **generated**
— do not edit it. Append a CSV row or run `python -m dskit.journal promote`.

## Process

Many things get tried. `actions.csv` is the full tape; the generated Actions
table shows its latest 10 entries. Path to Production is the owner-selected
linear chain (a subset of those IDs).

```
acquire  →  research  →  execute  →  production
 pull         finding      fit          live
```

1. **Acquire** — `python -m dskit.onboarding` `register-source` /
   `acquire --mode backfill|live` / `validate` / `certify` / `publish`.
   `watch` is one row per process, not per pull. **Automatic.**
2. **Research** — only
   `python -m dskit.journal research "TITLE" --topic T --name N --body-file <draft>`.
   Writes `docs/research/<topic>/<YYYY-MM-DD>-<name>.md` and the row
   together. Default name is `synthesis`. No markdown in the research
   root. Never write that folder by hand. Skills: `record-research`
   and `deep-research` (Cursor, Claude, OpenCode).
3. **Execute** — `python -m dskit.pipeline run|walkforward`.
   **Automatic** after RECORD. Walk-forward is one row, not per fold.
4. **Production** — wrap `live.main` in
   `dskit.journal.hooks.production`. One row per process, not per tick.

The ledger is CSV, not a database. **Database Location** is a pointer
to that action's artifacts (onboarding root, run dir, research file).
MLflow / the asset store hold their own records when used.

**Path to Production** is human-owner-only: only the owner may add or edit a
row, including **Current Work**. Agents and hooks never write it. Every row
has a short label, purpose, relevant evidence files (pipeline run, research
markdown, or other material evidence), and **LOCKED** (`Y` / `N`). Pytest
does not record. A child without `journal.json` refuses acquire / run / live.

## Actions (latest 10)

Display only: `actions.csv` remains the complete, append-only journal.

| ID | Category | Step | Execution Date | Relevant Inputs | Relevant Outputs | Database Location | Notes |
|---|---|---|---|---|---|---|---|
| A1656 | research | volatility-zoo/2026-12-01-edge-over-market | 2026-12-01T17:00:17+00:00 | Zoo edge over market is a skew bet, not volatility skill | docs/research/volatility-zoo/2026-12-01-edge-over-market.md | docs/research/volatility-zoo/2026-12-01-edge-over-market.md |  |
| A1657 | research | volatility-zoo/2026-12-01-avenues-and-test-drafts | 2026-12-01T18:05:14+00:00 | Avenues to beat the market: no volatility skill yet; test drafts | docs/research/volatility-zoo/2026-12-01-avenues-and-test-drafts.md | docs/research/volatility-zoo/2026-12-01-avenues-and-test-drafts.md |  |
| A1658 | research | volatility-zoo/2026-12-01-market-calibration-audit | 2026-12-01T19:45:19+00:00 | Market calibration audit 2017-2023: only direction and spread | docs/research/volatility-zoo/2026-12-01-market-calibration-audit.md | docs/research/volatility-zoo/2026-12-01-market-calibration-audit.md |  |
| A1659 | research | volatility-zoo/2026-12-01-alternative-data-sources | 2026-12-01T19:52:31+00:00 | New data for an edge: Theta signed flow, EDGAR earnings, Alpaca bars | docs/research/volatility-zoo/2026-12-01-alternative-data-sources.md | docs/research/volatility-zoo/2026-12-01-alternative-data-sources.md |  |
| A1660 | research | volatility-zoo/2026-12-01-listed-strike-calibration | 2026-12-01T20:10:48+00:00 | Listed-strike calibration: upside tail underpriced; little survives costs | docs/research/volatility-zoo/2026-12-01-listed-strike-calibration.md | docs/research/volatility-zoo/2026-12-01-listed-strike-calibration.md |  |
| A1661 | research | volatility-zoo/2026-12-01-mispricing-battery | 2026-12-01T20:31:50+00:00 | Mispricing battery: only far-OTM selling in specific names survives | docs/research/volatility-zoo/2026-12-01-mispricing-battery.md | docs/research/volatility-zoo/2026-12-01-mispricing-battery.md |  |
| A1662 | research | volatility-zoo/2026-12-01-earnings-and-crash-risk | 2026-12-01T22:57:05+00:00 | Earnings correctly priced; T6 sell cells lose 42% of gains in COVID | docs/research/volatility-zoo/2026-12-01-earnings-and-crash-risk.md | docs/research/volatility-zoo/2026-12-01-earnings-and-crash-risk.md |  |
| A1663 | research | volatility-zoo/2026-12-02-survivorship-100 | 2026-12-02T02:49:06+00:00 | Survivorship: T6 edge holds on 63 new names; delistings untested | docs/research/volatility-zoo/2026-12-02-survivorship-100.md | docs/research/volatility-zoo/2026-12-02-survivorship-100.md |  |
| A1664 | research | volatility-zoo/2026-12-02-dead-names-and-crash | 2026-12-02T04:17:00+00:00 | Dead names: edge survives; COVID takes back 59%, takeovers hurt | docs/research/volatility-zoo/2026-12-02-dead-names-and-crash.md | docs/research/volatility-zoo/2026-12-02-dead-names-and-crash.md |  |
| A1665 | research | volatility-zoo/2026-12-02-characteristic-94 | 2026-12-02T15:53:12+00:00 | 94 names: sell-wing edge in both arms; traits raise mispricing at mid, not after costs | docs/research/volatility-zoo/2026-12-02-characteristic-94.md | docs/research/volatility-zoo/2026-12-02-characteristic-94.md |  |

## Path to Production

| ID | Label | Purpose | Relevant Files | LOCKED | Current Work (owner only) | Category | Step | Decision Criteria | DB Location |
|---|---|---|---|---|---|---|---|---|---|
| A0001 | Distribution modeling approach | Owner 2026-12-02: forecasting the physical terminal distribution (vol-standardized log-moneyness, centre-neutral publication) stays a tool, not the current goal: the 2026-11/12 walk-forward zoo found no volatility skill over the market (its edge was a bullish skew lean). Current direction: A0011. Earlier wording: model the physical terminal distribution; distribution-regression challenger; drop fixed bins | children/index_options/docs/research/distribution-modeling/2026-09-23-approach.md | Y |  | research | distribution-modeling/2026-09-23-approach | judgemental | docs/research/distribution-modeling/2026-09-23-approach.md |
| A0002 | Distribution evaluation metrics | Owner 2026-12-02 (updating 2026-11-30 and 2026-12-01 decisions): primary forecast score is the listed-strike Brier gain of the centre-neutral forecast over the centre-neutral market (market°), with a direction-free (folded \|z\|) Brier reported beside it; twCRPS and full CRPS are records, not the ranking score. Only proper scores; never choose the evaluation subset by outcomes. Mispricing research (A0011) may measure after-cost edges at bid and ask | children/index_options/docs/research/distribution-modeling/2026-09-23-evaluation.md | Y |  | research | distribution-modeling/2026-09-23-evaluation | judgemental | docs/research/distribution-modeling/2026-09-23-evaluation.md |
| A0003 | Procedural windows | Development 2017-01-03..2019-12-31 (fit plus last cal_n origins as early-stop band); validation 2020-01-02..2023-12-31 reported also by sub-period; holdout 2024-01-02..2025-11-28 sealed and opened once for promoted recipes; 2026 sealed forever; a row is on the earlier side of any boundary only if its label settles before it (label_reaches) | children/index_options/docs/research/distribution-modeling/2026-10-18-strike-screen-windows-lead-time-cells.md | Y |  | research | distribution-modeling/2026-09-23-model-ladder | judgemental | docs/research/distribution-modeling/2026-09-23-model-ladder.md |
| A0004 | Fold rungs | Owner 2026-12-02: screening is the annual walk-forward (warm-up fold 2019, never ranked; expanding refits scored on 2020, 2021, 2022 and 2023, as run 2026-11-30); promotion uses quarterly expanding refits for each quarter of 2020-2023; holdout uses quarterly expanding refits for each quarter of 2024-2025 on the promoted recipe, opened once (replaces the 2026-11-04 single fit through 2019) | children/index_options/docs/research/distribution-modeling/2026-10-18-strike-screen-windows-lead-time-cells.md | Y |  | research | distribution-modeling/2026-09-23-ml-dl-transformers | judgemental | docs/research/distribution-modeling/2026-09-23-ml-dl-transformers.md |
| A0005 | Promotion rule and uncertainty | Owner 2026-12-02: eligible only if skill on the A0002 primary score is above zero on the full validation window and in at least 3 of 4 years, against the market-implied reference and the per-stock baseline; cluster-robust intervals (two-way expiry and symbol, or quote-month clusters where cross-sectional dependence dominates); never the best cell by score | children/index_options/docs/research/distribution-modeling/2026-10-18-strike-screen-windows-lead-time-cells.md | Y |  | acquire | register-source cboe-index | judgemental | /home/russell/data/index_options/ob |
| A0006 | Cell definition | Owner 2026-12-02: forecasting models pool all cells. Stock-level findings use cells = symbol x DTE bucket (8-14, 15-21, 22-35, 36-60 days) x strike bin (0.5 in z) x put or call, found on 2017-2020 and confirmed on 2021-2023 with a multiplicity correction and a chance null (pre-registered T6). Replaces the (ticker, expiry rank) cell | children/index_options/docs/research/distribution-modeling/2026-10-20-strike-screen-technical-design.md | Y |  | acquire | register-source cboe-chain | judgemental | /home/russell/data/index_options/ob |
| A0007 | Eligibility gate | Owner 2026-12-02 (from 2026-12-01): a candidate passes if it beats the centre-neutral market, the raw market-implied distribution and the per-name horizon baseline on the listed-strike Brier score in at least 3 of 4 yearly folds and at least 3 of 5 regimes (S0 pre-crash, S1 covid crash, S2 recovery, S3 rate shock, S4 2023). Report the number passing next to the number expected by luck. The recalibrated market joins when built | children/index_options/docs/research/distribution-modeling/2026-10-20-strike-screen-technical-design.md | Y |  | acquire | backfill cboe-index/index_daily | judgemental | /home/russell/data/index_options/ob |
| A0008 | Training sequence and run | Owner 2026-12-02: the training procedure stays: quarterly expanding retrains, each quarter trained on all history whose labels matured before it starts, weights fixed within the quarter, seeds averaged by linear pool, inside the A0003 windows. No recipe is locked: the 2026-11-05 fixed_loc recipe (tuned on 2019) is retired, because its 2019 gain was a variance tilt (audit 2026-11-29); recipes are chosen on the walk-forward windows (A0004). 2024-2025 stays sealed | children/index_options/configs/quarterly-forecasts-run.json;children/index_options/index_options/quarterly_forecasts.py;/home/russell/data/index_options/full-span-rerun-20261105/quarterly/recipe.json;/home/russell/data/index_options/full-span-rerun-20261105/zoo/zoo-selection.json | Y |  | acquire | backfill cboe-index/index_daily | judgemental | /home/russell/data/index_options/ob |
| A0009 | Ticker universe | Owner 2026-12-02: the universe is chosen by a point-in-time rule using only information dated before the period it is used for (for example the prior December's option volume), keeps names that later delisted, were acquired or went bankrupt, and passes the fifth-panel validation (fill reports, written drop rules, independent audit) before use. The 166-name full-span list (SHA-256 8eae0a07...) is retired: requiring survival through 2025 builds in survivorship (measured 2026-12-02) | children/index_options/configs/locked-ticker-list.json;children/index_options/configs/locked-ticker-list-exclusions.csv;children/index_options/index_options/ticker_lock.py | Y |  | acquire | live cboe-chain/option_chain | judgemental | /home/russell/data/index_options/ob |
| A0010 | MIO test plan (retired 2026-12-02) | Retired by the owner 2026-12-01/02: no MIO is defined or locked; the 2026-11-05 MIO test plan (nine formulations on 2019Q4, 2020Q1, 2021Q1, 2021Q2, then the top 3 through 2023Q4) is archived and binds nothing | /home/russell/data/index_options/full-span-rerun-20261105/PLAN.md;/home/russell/data/index_options/full-span-rerun-20261105/mio-review/formulation-review.md | N |  | acquire | live cboe-chain/option_chain | judgemental | /home/russell/data/index_options/ob |
| A0011 | Current direction: option mispricing | Owner 2026-12-02: find, confirm and size option mispricing that survives costs, with pre-registered tests (studies/market-calibration/PREREGISTRATION.md) inside the A0003 windows. Finding so far: far out-of-the-money wing options are overpriced and selling them held to expiry earns after bid/ask in many names (confirmed out of sample, on rule-chosen and delisted names), but it is a short-tail trade (the COVID window took back about 59% of the gains; takeover jumps hurt the call side). Holdout opening is an owner decision | children/index_options/docs/research/volatility-zoo/ | Y |  | execute | index-options-real-distribution walk-forward | judgemental | /home/russell/wt/index-options-real-data/children/index_options/pipeline_runs/index-options-real-distribution-walkforward-2026-09-23-f7865f91 |
