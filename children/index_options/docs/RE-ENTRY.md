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
