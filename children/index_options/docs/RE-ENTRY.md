# RE-ENTRY - index_options

Updated 2026-12-03 by GPT-6; research status (A) is carried forward from the 2026-12-02 evening note. Workstream (B) records the reviewed efficiency corrections; prior handoffs are archived.

## Now

- **Direction (Path A0011, owner 2026-12-02):** find, confirm and size option mispricing that survives costs, pre-registered, inside the A0003 windows. Path rows A0001-A0009 reworded, A0010 (MIO test plan) retired.
- **(A) Walk-forward zoo:** 33 cells on 2020-2023, listed-strike Brier vs market°; best about +0.56%, none passes A0007; the edge is a bullish skew lean, no direction-free volatility skill. HPO not run. Configs `configs/volatility-zoo-walkforward/`; outputs `/mnt/d/volatility-zoo-wf-20261130/`.
- **(A) Mispricing result** (pre-registration `/mnt/d/volatility-zoo-wf-20261130/studies/market-calibration/PREREGISTRATION.md`, Amendments 1-4): far out-of-the-money wings are overpriced broadly; selling them held to expiry at the bid earns after costs out of sample on the original 32, 63 rule-chosen names, recovered dead names, 72 high-trait and 25 large-cap names (+0.06 to +0.24% of spot per option). Short-tail: the COVID window took back 42-60% of the gains; takeovers hurt the call side. Traits (high IV, wide spread, low price) raise overpricing at mid only.
- **(A) Not tradeable after costs:** delta-hedged volatility premium, surface rich/cheap, weekend effect, five cross-sectional predictors, earnings.
- **(A) Notes:** `docs/research/volatility-zoo/2026-12-01-*`, `2026-12-02-*` (ledger A1656-A1665). Validated data on D: `/mnt/d/survivorship-20261201/` (100 names by Dec-2016 option volume; `next94/` characteristic names; dead names via Alpaca).
- **(A) Code:** evaluator speed fixes in `dskit/pipeline/libs/cdf_metrics.py` (Berkowitz and R1 jackknives vectorised, same values; Opus-reviewed, zero Critical/Major).
- **(B) Efficiency corrections (ADR-0341), reviewed candidate 22d7884:** both fresh GPT-6.1 Terra lenses report zero Critical, Major, Minor or Nit findings. Stable sparse Berkowitz updates and captured cache operations close the demonstrated defects; full-batch prediction restores original arithmetic.
- **(B) Validation:** final authority lens passed 431 focused checks plus 1,200 owner comparisons; integration lens passed 91 focused checks. Synthetic jackknife: 22.62 ms on 4x1,000 rows; 64 sparse deletions on 16x1,000: 0.546 ms. Tiny cache hits were slower (2.726 vs 0.750 ms). Earlier batching memory claims are withdrawn.
- **(B) Cache:** opt-in POSIX path; one captured input/operation, loaded imputer code, canonical publication and verified read-only hits. Custom preprocessing remains uncached. Native Python 3.11/MPS and power-loss behavior remain untested; the numerical guard is empirical.

- **(A) Data jobs running (started 2026-12-02 ~19:30 UTC, owner-approved, D: only):** an Opus agent pulls and validates 2016 option chains (Options Standard starts 2016; 2012-2015 unavailable) for the 191 names into `/mnt/d/survivorship-20261201/y2016/`, plus dividends and SOFR 2016-2023; 2016 carries survivor bias (names chosen by Dec-2016 volume). A second Opus agent re-audits the existing feature columns read-only. Neither result is recorded yet.
- **(A) Fable review of the evidence plan (2026-12-02):** before more pulls, test the rule in real time on 2017-2023 (trailing-window choice, deaths and COVID in, scored on margin); the holdout needs 2024-25 chains for 159 of 191 names first; fill pilot (trade_quote) before older history; dividends/SOFR do not touch T6. Amendment 5 required before any of it is analysed. Owner: holdout not yet; focus on data acquisition and clean features.

## Next (in order)

1. Collect the two agents' results; validate, record with `python -m dskit.journal research`; then restore `host_reserve_gib` to 10 (backup `storage-policy.json.before-owner-reserve6-20261202`). Then about 100 new names by a fixed point-in-time rule (owner asked, if helpful), same validation.
2. (B) Efficiency correction is closed. Measure any further benefit only on a separately approved workload; register/admit persistent caches and refresh approved source pins before a real study. Full-batch inference has no per-call row memory cap.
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
- (B) Review and benchmark evidence: ADR-0341 and reviewed candidate 22d7884; final Terra reports and scope/limitations are retained in the closure evidence.
- (B) [Options edge study](research/strategy-economics/2026-12-01-options-edge.md); ADR-0336..0340 in `docs/architecture/decision-log.md`

## Do not

- Read anything dated 2024 or later, sealed data, or the locked quarterly forecasts before the owner opens the holdout; 2026 sealed forever.
- Impute a model input; clear an alarmed snapshot; use new data before the fifth-panel validation.
- Bypass storage_guard; change reserves without the owner's explicit approval.
- Edit Path rows, Current Work or the ticker universe without the owner's explicit approval of the exact text.
- Treat synthetic fixture timings as end-to-end HPO/solver speed or as evidence of profit; bypass source pins for an unchanged frozen config.
- Post a dividend already inside a ledger hedge's P&L as an account dividend line (double count).
