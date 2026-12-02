# RE-ENTRY - index_options

Updated 2026-12-02 by Claude Fable 5.2 (performance pass over the options-edge Python and the MIO Julia chain: audited by Fable, built by Claude Opus 5.5, reviewed and fixed by Claude Sonnet 5.5). The options-edge, MIO chain and zoo state below is carried over unchanged.

## Now

- **Performance pass, merged. Python measured; Julia NEVER RUN.** Behavior-preserving: outputs, refusals and their order equal base `fe030b93`. Two Sonnet lenses per side, zero Critical/Major; every Minor fixed.
  - Python (`82556b7f`, fixes `e537701e`): `HedgePolicyComparison` reads its intake once for all arms (1.73 s to 0.55 s); `DividendSchedule` validates the calendar once (0.72 s to 0.017 s at 212 names x 756 sessions); `DailyStockHedge` re-sums gross only after a fill, one cost model, forward settlement walk, set intake (5.28 s to 1.71 s at 756 x 212); `SynthSmileChain` hoists per-record work and uses the new `VolIndexSmileQuotes.quote_pair` (0.73 s to 0.58 s). The charge-window slice has one owner, `contracts._charge_index`/`_charge_slice` (nodes and mio_greeks call it). Timings are this container's, synthetic inputs.
  - Python evidence: several thousand base-versus-new differential runs equal; 48 mutants, every behavior-changing one killed; the `DailyStockHedge` sha256 pin reproduces on base. Touched test files, docs and purity gates: 948 passed, 6 skipped. Full suites: no new failures versus base (base failures are missing scipy, pyomo, exchange_calendars and owner-machine paths).
  - Julia (`baaf72fb`, fixes `44efdce9`), written without a runtime: `scenario_outcome` split into `scenario_inputs`/`units_wealth`/`wealth_cvar` with `scenario_cvar` for greedy and `scale_to_cvar` (no logs per candidate); one Cholesky per observed pattern in `_origin_terms`; `contract_matrix` typed kernel `contract_row!`; `rows_by_session` groups book rows once; `mixture_quantile` bounds without allocation. New equivalence tests are in the four Julia test files.
- **Options-edge build (ADR-0336..0340), MIO chain (ADR-0333/0334 addendum 1), volatility zoo (ADR-0335):** unchanged; everything synthetic; zoo HPO halted.

## Next (in order)

1. **Run the Julia suites** (DskitJuMP, DskitCopulas, DskitChain, MioChain) on a machine with Julia 1.13.4. Until they pass, treat the Julia changes as unverified; revert `baaf72fb` and `44efdce9` if they cannot be made green.
2. Time the Julia changes there. Greedy is only a constant factor faster: the O(N)-per-candidate incremental wealth update was left out because it is not bit-identical and could flip a near-tie. Owner decides whether to accept that.
3. Owner: the economic protocol for study card 1, then survival accounting on real quotes.
4. A writer for synthetic boundary tables so the ADR-0338 ablation and placebo configs run end to end.
5. Resume zoo HPO as archived (`docs/archive/re-entry/index_options.md`, entry "replaced by the MIO Julia chain wrap", Next 1-3).
6. MIO chain on real inputs only after the owner names the window and stage C's standing.

## Blocked / owner decisions

- Deferred Julia performance items (audit only, not built): `ChainEnv` function barriers and `centre!` re-bucketing, checkpoint and index rewrite per cutoff, search rounds re-fixing every variable, `binding_row` reads, model `update!` and warm starts for the scenario programs, threading.
- Deferred Python items: per (order, day) implied-vol cache across hedged arms; `FundedOptionAccount.remaining`/`admit` list scans; `SynthSmileChain` per-call validation (the remaining cost, kept because it owns the refusals).
- Dividend declaration dates: synthetic or assumed until the owner names a vendor (ADR-0336 question a).
- Dispersion: point-in-time index weights are not onboarded (ADR-0265 B6); screen is synthetic only.
- Not built (need approval): forecast-panel dividend flags, rate/dividend terms in the Julia chain, robust Julia arm, broker margin, simulated assignment.
- Carried over: two recorders enabled at boot (owner's word to stop); zoo source pins skip; load-sensitive `test_uncertainty_set` end-to-end.

## Read first

- [Options edge study](research/strategy-economics/2026-12-01-options-edge.md)
- ADR-0336 to ADR-0340 (with amendments) at the end of `docs/architecture/decision-log.md`
- [Locked Path](decisioning/path.csv)
- `dskit/pipeline/README.md` "What ships"; `julia/DskitChain/README.md`

## Do not

- Rely on the Julia performance changes before their suites have run.
- Read anything dated 2024 or later, sealed data, or the locked quarterly forecasts and their scores. Impute a model input.
- Tune or rank on twCRPS. Use profit, prices or costs to select a forecast (A0002).
- Treat any synthetic run here as evidence of profit, or run these studies on real data before the owner's economic protocol.
- Post a dividend already inside a ledger hedge's P&L as an account dividend line (double count).
- Edit a Path row, the locked ticker list or Current Work; hand-edit generated LaTeX/Julia or decisioning READMEs.
