# RE-ENTRY - index_options

Updated 2026-12-02 by Claude Opus 5.5 (with Claude Fable 5.2 earlier in the session): walk-forward zoo, then the option-mispricing battery, survivorship and characteristic checks; Path updated by the owner.

## Now

- **Direction (Path A0011, owner 2026-12-02):** find, confirm and size option mispricing that survives costs, pre-registered, inside the A0003 windows. Forecast-model tuning is parked.
- **Walk-forward zoo (2026-11-30/12-01):** 33 cells on the 2020-2023 folds, listed-strike Brier vs market°. All cells within one SE (best about +0.56%); no cell passes A0007 (on Brier too: 2 of 4 years, 1 of 5 regimes). The whole edge is a bullish skew lean (+4.8% when the stock rises, -4.6% when it falls); the direction-free (folded) score shows no volatility skill. HPO (135 trials) was not run. Configs: `configs/volatility-zoo-walkforward/`; outputs `/mnt/d/volatility-zoo-wf-20261130/`.
- **Mispricing result (pre-registration `/mnt/d/volatility-zoo-wf-20261130/studies/market-calibration/PREREGISTRATION.md`, Amendments 1-4):** far out-of-the-money wing options are overpriced broadly. Selling them held to expiry at the bid earns after costs, confirmed 2021-2023 on cells found 2017-2020 (sign-flip null 95th about 0): original 32 names, 63 rule-chosen new names, dead names (via Alpaca prices), 72 high-trait and 25 large-cap names. About +0.06 to +0.24% of spot per option.
- **But it is a short-tail trade:** the COVID window took back 42-60% of the gains; takeover jumps hurt the call side. High IV, wide spreads and low price raise the overpricing at mid, but bid/ask eats the extra.
- **Not tradeable after costs:** volatility premium (delta-hedged), surface rich/cheap, weekend effect, five cross-sectional predictors, earnings (correctly priced for these large caps).
- **Research notes:** `docs/research/volatility-zoo/2026-12-01-*` and `2026-12-02-*` (edge-over-market, avenues-and-test-drafts, market-calibration-audit, listed-strike-calibration, mispricing-battery, earnings-and-crash-risk, survivorship-100, dead-names-and-crash, characteristic-94).
- **Data on D: (validated, fifth-panel procedure):** 100-name universe by Dec-2016 option volume `/mnt/d/survivorship-20261201/` (82 kept + 12 dead recovered), 94 characteristic-selected names in `next94/` (68 + 23 dead), study scripts in `/mnt/d/volatility-zoo-wf-20261130/studies/`.
- **Code merged:** two evaluator speed fixes in `dskit/pipeline/libs/cdf_metrics.py` (Berkowitz and R1 jackknives vectorised, same values; Opus-reviewed, zero Critical/Major).

## Next (in order)

1. Owner: open the sealed 2024-2025 holdout once for the sell-wing finding (A0003), or not yet.
2. Small Theta pulls: dividends and SOFR (fix the T1 dividend artifact and the approximate annual rates).
3. Signed option order flow (Theta `option/history/trade_quote`): ADR draft and two reviews from workflow run wf_1cc796b7-3f2 (owner pre-approved); enter it in the decision log, then pilot.
4. Sizing study for the sell-wing trade (crash hedging, takeover screens) if the holdout holds.
5. Option momentum and cross-sectional sorts again on the 191 validated names (power).

## Blocked / owner decisions

- C: is below its 10 GiB reserve (9.6 GiB on 2026-12-02); the guard refuses new jobs until the WSL disk is compacted (`D:\wsl-compact\orchestrate.ps1`, needs the owner at the PC for UAC). The reserve was lowered to 8 for the 94-name finish and restored.
- Theta stock tier is FREE (no stock history): dead tickers use the option chain's underlying cross-checked against Alpaca.
- Recorders `pmquant-poly-updown-wss` and `crypto-polymarket-recorder` run in WSL (the latter crash-loops); not this lane's.

## Read first

- `docs/decisioning/path.csv` (updated 2026-12-02: A0010 retired, A0011 new)
- the pre-registration above and the research notes listed
- `/mnt/d/survivorship-20261201/RESUME-AFTER-COMPACTION.md` (pull layout, drivers, validation steps)

## Do not

- Never read 2024 or later data before the owner opens the holdout; 2026 sealed forever.
- No imputed inputs; alarmed snapshots stay excluded, never cleared; new data passes the fifth-panel validation first.
- Never bypass storage_guard (a guard-skipping launch was blocked as undermining oversight); reserve changes only with the owner's explicit approval.
- Path rows only with the owner's explicit approval of exact text.
