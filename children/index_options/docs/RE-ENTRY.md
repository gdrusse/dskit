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
