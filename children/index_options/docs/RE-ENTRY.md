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
