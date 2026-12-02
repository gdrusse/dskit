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
