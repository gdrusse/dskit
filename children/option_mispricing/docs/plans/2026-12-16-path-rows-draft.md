# Path rows drafted for option_mispricing

Drafted 2026-12-16 by Claude Fable 5.2 for the owner (ADR-0344). **Nothing here is in force:**
only the owner adds Path rows. Text, files and lock are copied unchanged from
`children/index_options/docs/decisioning/path.csv`; the IDs are that journal's.

## A0003: Procedural windows

- **Locked:** Y
- **Purpose:** Development 2017-01-03..2019-12-31 (fit plus last cal_n origins as early-stop band); validation 2020-01-02..2023-12-31 reported also by sub-period; holdout 2024-01-02..2025-11-28 sealed and opened once for promoted recipes; 2026 sealed forever; a row is on the earlier side of any boundary only if its label settles before it (label_reaches)
- **Relevant files:** `children/index_options/docs/research/distribution-modeling/2026-10-18-strike-screen-windows-lead-time-cells.md`

## A0009: Ticker universe

- **Locked:** Y
- **Purpose:** Owner 2026-12-02: the universe is chosen by a point-in-time rule using only information dated before the period it is used for (for example the prior December's option volume), keeps names that later delisted, were acquired or went bankrupt, and passes the fifth-panel validation (fill reports, written drop rules, independent audit) before use. The 166-name full-span list (SHA-256 8eae0a07...) is retired: requiring survival through 2025 builds in survivorship (measured 2026-12-02)
- **Relevant files:** `children/index_options/configs/locked-ticker-list.json`, `children/index_options/configs/locked-ticker-list-exclusions.csv`, `children/index_options/index_options/ticker_lock.py`

## A0011: Current direction: option mispricing

- **Locked:** Y
- **Purpose:** Owner 2026-12-02: find, confirm and size option mispricing that survives costs, with pre-registered tests (studies/market-calibration/PREREGISTRATION.md) inside the A0003 windows. Finding so far: far out-of-the-money wing options are overpriced and selling them held to expiry earns after bid/ask in many names (confirmed out of sample, on rule-chosen and delisted names), but it is a short-tail trade (the COVID window took back about 59% of the gains; takeover jumps hurt the call side). Holdout opening is an owner decision
- **Relevant files:** `children/index_options/docs/research/volatility-zoo/`

## A0012: Cell selection per year

- **Locked:** Y
- **Purpose:** Owner 2026-12-07: for a scored year, the assessed cells are those flagged by the option miscalibration test (false discovery level 0.10, sell and buy as separate families) run on all bets expiring from 2017-01-01 to 31 December of the prior year. Nothing from the scored year or later enters the choice. One JSON per window; only dates change.
- **Relevant files:** `children/index_options/configs/stage1-cell-test-w2020.json`, `children/index_options/configs/stage1-cell-test-w2021.json`, `children/index_options/configs/stage1-cell-test-w2022.json`, `children/index_options/configs/stage1-cell-test-w2023.json`, `children/index_options/docs/explanations/option-miscalibration-test.pdf`

## A0014: Joint scenarios (copula)

- **Locked:** Y
- **Purpose:** Owner 2026-12-07, updated 2026-12-11: first model is a Student t copula from julia/DskitCopulas (Gaussian and independence as controls). For a scored year, dependence is measured on daily stock returns from 2017-01-01 to 31 December of the prior year, using all of a stock's sessions (dependence only); a stock needs 125 trading days. Shrinkage and degrees of freedom are chosen by forward quarterly holdout, the same rule every year. Mixed expiries: daily correlation times the square root of shorter over longer horizon. Payoffs: the ITM forecast (A0015) on flagged options decides crossing; depth comes from pooled prior-year history. Built (ADR-0331 amendments 2-3) and scored on 2020 and 2021 with the retired classifier: Student t beats independence in both years and Gaussian in 2020 only; not production-ready. Next: register the A0015 predictions and rerun 2020-2023. No forecast, the market's included, tracks the quarterly swings of the in-the-money rate, so those are tested in the dependence model (joint tails, recent-data correlations), chosen on earlier years only. 2024-2025 stays sealed.
- **Relevant files:** `julia/DskitCopulas`, `children/index_options/docs/explanations/joint-scenarios-design.pdf`, `children/index_options/docs/memos/2026-12-10-joint-scenarios-2020-2021.md`, `children/index_options/index_options/joint_runs.py`, `children/index_options/configs/joint-scenarios-w2020.json`, `children/index_options/configs/joint-scenarios-w2021.json`, `children/index_options/configs/joint-scenarios-w2022.json`, `children/index_options/configs/joint-scenarios-w2023.json`

## A0015: ITM forecast

- **Locked:** Y
- **Purpose:** Owner 2026-12-11: puts = smile market probability (straight-line implied-volatility fit per chain, nothing fitted on outcomes); calls = that plus the correction of a LightGBM started from the flat market probability (46 features, setting sobol_03, fitted each year on rows quoted and expired before it). Scored by log loss against the flat market on flagged cells: year-equal means, errors clustered by expiry week. Chosen on 2018-2022, not proven; quarters may be lost to the market for a higher average; no further tuning on 2018-2023; scored once on 2024-2025 when unsealed.
- **Relevant files:** `children/index_options/docs/explanations/itm-forecast.pdf`, `children/index_options/docs/memos/2026-12-11-itm-forecast-final-proposal.md`, `children/index_options/configs/decisions/itm-w2022/choice-features.json`, `children/index_options/configs/decisions/itm-w2022/choice-hpo.json`
