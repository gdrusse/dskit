# index_options

Offline options research with synthetic fixtures, onboarded market-data
readers, predictive distributions, quarterly forecast tooling and MIO account
studies. S0 remains the synthetic ingestion/instrument/cashflow scaffold;
the later research tracks are described below. There is no broker execution
or serving loop, and research results are not evidence of an executable edge.
Read [the lane note](docs/RE-ENTRY.md) and the owner-locked
[study path](docs/decisioning/path.csv) before running a study. Forecast and
MIO authorizations, sealed periods and source pins remain binding; experimental
work on other branches is not part of this checkout.

## Install and test (WSL2)

The separate ADR-0189 CDF comparison is optional research work:
`python -m pip install -e '.[cdf]'`, then
`python -m index_options.cdf_study configs/run-predictive-cdf-comparison.json`
from this child directory, with the configured archives/caches available.
The checked-in configuration explicitly requires CUDA for the MLP; a CPU run
must explicitly change its `device` knobs. Output directories refuse overwrite.
`index_options/cdf_study.py` owns exact-expiry assembly and condor diagnostics;
`dskit.pipeline.libs.predictive_cdf` owns fitting/scoring. The fixed planned
calendar ignores future exceptional closures; actual settlement remains the
outcome and reporting date. This does not authorize trading or serving.

ADR-0190 HPO uses `configs/run-predictive-cdf-hpo.json` through the same CLI:

```bash
python -m index_options.cdf_study configs/run-predictive-cdf-hpo.json --stage search --partition separate
python -m index_options.cdf_study configs/run-predictive-cdf-hpo.json --stage search --partition pooled
python -m index_options.cdf_study configs/run-predictive-cdf-hpo.json --stage search --partition heads
python -m index_options.cdf_study configs/run-predictive-cdf-hpo.json --stage select
python -m index_options.cdf_study configs/run-predictive-cdf-hpo.json --stage evaluate --partition development
python -m index_options.cdf_study configs/run-predictive-cdf-hpo.json --stage evaluate --partition early
python -m index_options.cdf_study configs/run-predictive-cdf-hpo.json --stage evaluate --partition middle
python -m index_options.cdf_study configs/run-predictive-cdf-hpo.json --stage evaluate --partition late
python -m index_options.cdf_study configs/run-predictive-cdf-hpo.json --stage report
```

ADR-0211 supplies configs/run-predictive-cdf-qqq-torch-zoo.json (12 candidates)
and configs/run-predictive-cdf-qqq-torch-smoke.json (two candidates, two epochs).
Use the same CLI with search partitions mlp/gru, select, evaluate partitions
development/later, then report. JSON chooses generic TorchCDF encoders and
composite decision-focused losses; paired listed-strike skill is primary and
guards apply only at decision regions. Each process needs the hard 1740s/6GiB/
no-swap systemd envelope documented in
[the standalone memo](docs/memos/2026-10-01-qqq-torch-decision-cdf-zoo.md).
Both completed finalists failed acceptance; the smoke config was not executed.

ADR-0191 compares QRF, Normal-CRP NGBoost and empirical–MLP blends with the
same CLI and `configs/run-predictive-cdf-methods.json`. Search partitions are
`forest`, `ngboost` and `blend`; evaluation partitions remain `development`,
`early`, `middle` and `late`. Each invocation is externally capped at 1800
seconds/6 GiB and uses the deterministic environment declared in the config.

The additive ADR-0191 refinement uses
`configs/run-predictive-cdf-refinement.json`. Its search partitions are
`weight`, `small`, `regularized` and `mixture`; each selects one development
finalist before the same four evaluation partitions. The fixed raw 25% blend
is the incumbent. Both empirical and incumbent controls disable calibration,
deliberately duplicating raw rows; deterministic selection chooses raw. Compare
the four group finalists with that incumbent on development before any later
evaluation.
Abort a capped stage rather than reducing the declared three-component search.

The downside iteration uses configs/run-predictive-cdf-downside.json. Its
floor group tests symmetric softplus scale floors and its heads group tests
index-specific output heads; each yields one development finalist. The modeled
quantity remains dimensionless terminal log return divided by reference scale,
not a z-scored residual. An external recorded protocol freezes the primary from
the two winners and raw incumbent before evaluation; the CLI evaluates those
winners and all three controls.

ADR-0192 uses `configs/run-predictive-cdf-option-surface.json` to test causal
entry-snapshot surface features, a proper left-tail CDF score and a
calibration-only adaptive empirical–MLP gate. Search partitions are `surface`,
`tail`, `adaptive`, `surface_tail`, `surface_adaptive` and `combined`; they keep
the three isolated mechanisms distinct from their combinations. Exact actual
DTE is calibration cell-weighting metadata only and is excluded from every
predictor. Run each partition through the same CLI and external resource caps,
then `select`, the four declared evaluation partitions, and `report`.

Use `timeout 1800` around each execution partition to enforce the research cap.
An interrupted directory is incomplete and cannot be selected; preserve it and
use a new declared output root for a fresh full experiment. Do not manufacture a
completion marker or silently omit a candidate. The pooled-head HPO search has
24 neural candidates; the ADR-0192 search has 13 candidates in six groups,
both plus repeated controls. Choices use exactly 133 pre-2019 cells
(QQQ/IWM day 26 absent); combined later evaluation requires all 135. Controls
must agree across partitions. Features, task mappings, years, resolutions and
all hyperparameters live in JSON, not custom execution scripts. Cached input
paths are local and must point to the real archive/artifacts before execution.

From this child directory, use a dedicated environment with a trusted DSKIT
checkout. Replace the placeholder with that checkout's absolute path:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e /absolute/path/to/dskit -e . pytest
python -m pytest tests -q
```

The synthetic demo needs no heavy dependencies. Do not install this child into another project's active
environment. After graduation, the same child and installed DSKIT suffice;
there is no import from a parent repository path.

## Temporary public-CLI demo

With that environment active, start in the child root. This uses only original
synthetic fixtures; every demo gets a fresh store, cursor and journal.

```bash
(
set -euo pipefail
index_options_child="$PWD"
index_options_demo=$(mktemp -d)
cp -R configs fixtures "$index_options_demo/"
cd "$index_options_demo"
export DSKIT_JOURNAL_ROOT="$index_options_demo"
python -m dskit.journal init --root .
python -m dskit.onboarding init --root ./ob
python -m dskit.onboarding register-source index-fixture \
  --catalog-source index-fixture-src --connector localfiles \
  --config @configs/source-fixture.json --activate --root ./ob
for stream in contracts quotes settlements; do
  acquired=$(python -m dskit.onboarding acquire --source index-fixture \
    --stream "$stream" --mode backfill --root ./ob)
  snapshot=$(python -c 'import json,sys; x=json.load(sys.stdin); assert x["records"] > 0; print(x["snapshot"])' <<< "$acquired")
  python -m dskit.onboarding validate --suite configs/suite-fixture.json \
    --snapshot "$snapshot" --root ./ob
done
python -m dskit.pipeline run configs/run-fixture.json --asof 2026-02-21
python - <<'PY'
import json
from pathlib import Path
from dskit.pipeline.driver import resolve_json_artifact
path = next(Path("pipeline_runs").glob("**/nodes/*-diagnostic.json"))
record = json.loads(path.read_text())
report = resolve_json_artifact(str(path.parent.parent), record["outputs"]["report"])
print(json.dumps(report, indent=2))
assert report["net_pnl_usd"] == "252"
PY
unset DSKIT_JOURNAL_ROOT
cd "$index_options_child"
)
```

The demo directory is retained for inspection. Field validation must pass on
each snapshot; expected counts are contracts=4, quotes=4, settlements=3. The
suite checks row fields, not presence of the other streams in a one-stream
snapshot. The complete automated demo asserts those counts, pass results,
artifact digest, output and real journal recording:

```bash
python -m pytest tests/test_integration.py::test_public_cli_round_trip_and_positive_journal_isolation -q
```

## Interfaces and limits

- `index_options.rl_env:OptionEntryEnv` is the tier-3 entry-only policy adapter.
  One episode chooses a complete feasible integer allocation, then uses the
  existing `WeeklyOptionPortfolioStudy.policy_steps` admission, fills and expiry
  settlement. Both fill modes retain the paired MIO rules. Cash is action zero;
  unused discrete slots also mean cash. Oversized catalogues refuse, never prune.
- Reward is settled net profit minus the filled book's Wasserstein uncertainty
  deduction and configured MAD charge, divided by a fixed dollar scale. Deposits
  earn no reward. Under the frozen nominal model and identical execution,
  expected unscaled reward is the MIO objective; historical averages need not be.
- `OptionEntryCompare` subclasses DSKit's bounded SB3 episode evaluator. It
  restores a pinned policy, records dollar diagnostics, and runs MIO with the
  same cohort seed and settings. Its reward difference is RL minus MIO. Cohorts
  settle independently; this first control measures entry selection, not a
  sequential account or discretionary exits.
- `configs/rl-entry-synthetic.json` runs a tiny PPO fit, policy restoration and
  paired validation through the normal pipeline. Inputs, source owners, action
  bounds, splits and settings are pinned in JSON. Source changes require an
  intentional reviewed re-pin. Inline synthetic data is a fixture, not a market
  data intake route. Real-data use is limited to the separately approved extension below; Path A0003's
  sealed windows remain inaccessible.
  Run from this child in WSL with the parent environment and optional SB3/Pyomo
  dependencies: `PYTHONPATH=../.. python -m dskit.pipeline run configs/rl-entry-synthetic.json --asof 2026-11-02`.
  The shipped config completed all three nodes in the 2026-11-02 CLI smoke
  (32 PPO training steps and two validation episodes); this is synthetic
  lifecycle evidence, not policy quality or trading profitability.


### Full-universe structured-policy extension (ADR-0278 amendment, 2026-11-02)

The original `OptionEntryEnv` approval and `configs/rl-entry-synthetic.json` remain
the synthetic-only smoke control. A separate owner approval covers one bounded
real-data extension: train policies on earlier, already-saved M53 forecasts with
labels mature before 2020-01-01, then compare the frozen policies on 2021 Q2, Q3
and Q4 using the saved inference rows and attested quarter outcomes. It does not
authorize predictor retraining or rescoring, new provider pulls, reopening a
completed MIO claim, or any sealed window.

- `dskit.pipeline.libs.sb3.StructuredDecisionEnv` represents integer portfolios
  as bounded coordinates instead of enumerating their Cartesian product. The
  fixed `MultiDiscrete` action is `[finish, coordinate, quantity]`; each edit
  replaces one coordinate, a finish action submits the complete vector, and
  `max_edits >= max_coordinates` keeps every bounded vector reachable. An
  out-of-padding or over-capacity edit submits cash immediately. Complete-vector
  constraints and economics remain child-owned.
- `index_options.rl_env:OptionStructuredEntryEnv` is the option adapter. It uses
  `TransportPortfolioSolve.candidate_screen` so the policy sees the same groups
  as MIO: retain LP group bounds strictly above `parity_tolerance`; if none pass,
  retain the highest-bound group as the existing fallback. This is a documented
  screening limitation: a group that only helps in combination may be screened.
  `TransportActionScore.check_feasible` checks the completed proposal against
  the full portfolio constraints. No prefix feasibility mask or repair solver
  narrows or rewrites the policy action.
- Training episodes end at one policy request. The settled new-book net profit
  is reduced by the existing uncertainty and configured risk deductions, scaled
  by a fixed reward scale, with `gamma=1`; deposits earn no reward. A frozen
  policy's `index_options.rl_env:OptionQuarterEval` rolls through each quarter's
  chronological requests while one funded account carries positions, deposits
  and expiry settlements. It never retrains during evaluation. Report entry
  decision scores separately from quarter account P&L, drawdown and measured
  runtime.
- The closed `index_options.mio_contract:OptionPolicyStudyContract` binds the
  training/evaluation declaration and pinned policy receipt. Its
  `OptionPolicyTrainPacket` and `OptionPolicyEvalPacket` wrappers use the
  existing `MIOPacketInputs`, shared `MIOPacketStudy.validate_intake`, and
  `StudyPacketOpen` / `StudyPacketClose` protocol. `option-structured-cohorts/v2`
  shares one bounded payload across decision cohorts; indexed payloads carry a
  canonical plan and run-local artifact root. The index helper validates
  descriptors only; the quote-index owner checks artifact bytes when reading.
- `OptionPolicyDimensionsPacket` and `MIOPacketDimensions` measure every
  authenticated weekly request through the shared policy request/scoring path,
  advancing only with zero quantities. Their scalar manifests include explicit
  no-request weeks and call neither the integer portfolio optimizer nor an RL
  model; the separate exact-recipe feasible reset is still required before fit.
- Keep the requested universe at all 212 names and reuse the same three MIO
  methods (`w1_003_shock10_lp`, `nominal_lp`, `w1_003_lp`) and economic settings
  for each policy/quarter pair. Missing forecasts are availability exclusions,
  not an outcome-selected smaller universe. The saved 2019 H2 training source
  omits SMCI; 2021 Q4 has its separate approved eligibility-v2 exclusions for
  the reviewed IBM/O cases (92/30 source counts).
  Each quarter starts an independent account and evaluates entry selection only;
  it does not add discretionary exits. The existing three methods are applied
  independently. The MIO input source is pinned as
  `mio-broad-2019-inputs-full-20261027`; H1/H2 producer fit cutoffs precede
  their 2019 forecast origins. H2 has no SMCI forecast, an availability gap
  within the all-212-name declaration. Q4's separate approved eligibility-v2
  source excludes the reviewed IBM/O cases (92/30 source counts). The
  original producer did not attest output bytes at run time; current onboarded
  bytes are pinned and preparation checks pass.
- `StructuredDecisionEnv.training_diagnostics()` retains completed episodes,
  actual cash submissions, invalid bounds, accepted coordinate edits and the
  finite sum of scaled terminal rewards across reset/close. The option adapter
  adds domain-infeasible and executed-cash counts; generic diagnostics do not
  interpret child domain flags.
- Build and run evidence is limited to focused synthetic fixtures. The generic
  structured environment's warm construction/reset microbenchmark measured
  0.344 ms at 212 coordinates and 0.688 ms at 2,120, with 1.8 KiB and 16.6 KiB
  observations respectively; this measures adapter shape only. No representative
  real-data build, exhaustive-catalogue timing comparison, policy fit, or
  quarter evaluation has run, so there is no empirical runtime or ETA. The
  implementation tests were partly RED-first: the generic diagnostics and
  shared MIO intake helper tests failed before their APIs existed; the option
  packet/quarter tests were added alongside implementation, not all in a
  pre-implementation red pass. Focused counts and any later reviews are recorded
  in the decision log.


- LocalFilesConnector supplies acquisition. source-fixture.json names the path
  and effective-time field; no child connector exists.
- ContractRows, QuoteRows and SettlementRows retain only root, source and the
  optional as_of_acquisition_ms from ObservationRows. Fixed stream, revision
  keys and timestamp accessors are tested. All three are forbidden for serving.
- CondorPayoffDiagnostic takes three record lists and exact corpus/leg/quote/
  settlement references, positive count, and whole-outcome fees_usd. Its report
  is a JsonArtifact persisted by the parent driver. It too is forbidden for
  serving. Decimal strings are required for prices, strikes, levels and fees;
  multiplier/count/quantities are integers, never booleans.
- The report is synthetic_ex_post_diagnostic and decision_eligible=false.
  Long legs pay ask; short legs receive bid. This is a hypothetical package,
  not evidence of a fill. Settlement is deliberately an ex-post outcome.
- Quotes share one instant, precede last trade, and cover every leg's size.
  Contracts explicitly declare the settlement instant; no exchange calendar
  is inferred. The glossary gives the cashflow arithmetic.
- Readers use the parent's latest-eligible-acquisition winner per revision key;
  identical winning repeats pass, conflicting winning ties refuse. Every
  winning row is domain-validated. Direct selected references must be unique.
  Suite results are independent evidence, not a hidden reader gate.
- Event time, known_at and actual acquired_at are different clocks. Acquisition
  cutoff filters only the last. Fresh-root pulls are mandatory for this demo;
  strict effective-time cursor resumption does not capture backdated revisions.
- Fingerprint and execution share the parent's frozen snapshot. A new instance
  reads new bytes. No defense against hostile Python controlling the interpreter
  is claimed.

- Distribution harness (ADR-0168, synthetic only): `configs/run-synthetic-distribution.json`
  wires dskit's GJR path, realized-vol features, horizon label, a sample-set
  model and proper scores to `CondorDistributionReport`, which evaluates a
  condor declared in standardized strikes (`strikes_z`) under each forecast.
  Run `python -m dskit.pipeline walkforward configs/run-synthetic-distribution.json --asof 1978-06-01`
  (journal initialized). Swap the `model` node to test another rung; never
  decision-eligible.
- Implementation survival (ADR-0337, synthetic only):
  `configs/run-implementation-survival-synthetic.json` runs twenty put credit
  spreads on a seeded GJR path with literal smile quotes through
  OptionStructureLedger, ImplementationAttribution and dskit's ControlArms
  (cash, fixed-size, CVaR-matched, capital-matched; no winner) and records the
  family `implementation_survival` in `docs/decisioning/attempts.jsonl`. Run
  `python -m dskit.pipeline run configs/run-implementation-survival-synthetic.json --asof 2001-05-25`.
- Deployment stress (ADR-0317 Decision A): copy
  `configs/mio-deployment-stress-template.json`, replace every `REPLACE` pin and
  the `methods` / `sessions` zeros from one attested quarter's result, set
  `criteria` (an empty list reports `UNJUDGED`), then run
  `python -m index_options.mio_execution_stress <document>`. It replays the saved
  selections under fifteen cases, never solves, and writes `summary`, `shocks.json`
  (every volatility and beta estimate), `verdict.json` and `pins.json` to a fresh
  output root. A `PASS` needs a criterion on every statistic; any unsupported case
  is `FAIL`. Development evidence only: it opens nothing from 2024 on.
- Scenario and stress diagnostic: `configs/run-option-scenario-stress.json`
  declares a synthetic same-expiry index condor and named shocks. Run
  `python -m dskit.pipeline run configs/run-option-scenario-stress.json --asof 2026-10-26`.
  `forward_return` is a fraction; `iv_shift` and `rate_shift` are absolute
  decimal-point changes; `days_elapsed` is calendar days. Omitted shocks are
  zero. The `currency` covers every leg; the multiplier converts one forward
  point into that currency. `days_elapsed` cannot pass the earliest leg expiry.
  Dskit's `OptionScenarioReprice` fully revalues each leg with Black-76
  (intrinsic at expiry; IV and rate shifts have no payoff effect) and reports
  each scenario and the worst declared loss.
  These are model-mark changes, not fill P&L or a probability-based risk bound.
  Invalid or numerically unsafe JSON is refused: before expiry, total IV ×
  square-root years must be 1e-4–3, absolute standardized moneyness ≤3 and
  absolute rate × years ≤10; gross model value per state must stay ≤1e9 in
  the declared currency, and integer counts must fit within 2^53. Subnormal
  levels, marks and exposures are refused.
- Distribution zoo (ADR-0181): `run-synthetic-har.json` (log-HAR scale) and
  `run-synthetic-lightgbm.json` (needs the `lightgbm` extra) differ from the
  harness only in `model`; `python -m dskit.pipeline staged
  configs/run-distribution-zoo.json --asof 1978-06-01` plans them, waits for
  the pasted inventory hash in `approval`, then runs and compares all three.
- Hedge policy comparison (ADR-0339, synthetic only): `configs/run-hedge-policy-synthetic.json`
  runs one short-straddle book on seeded `SynthGbmPaths` through `SynthSmileChain`;
  `HedgePolicyComparison` compares unhedged, daily, every_n and band_delta arms;
  `python -m dskit.pipeline run configs/run-hedge-policy-synthetic.json --asof <YYYY-MM-DD>`.
- Dispersion cost screen (ADR-0340, synthetic only): `run-synthetic-dispersion-cost.json`
  runs dskit's `DispersionCostBreakEven` on three synthetic members and a synthetic index;
  `python -m dskit.pipeline run configs/run-synthetic-dispersion-cost.json --asof 1972-11-25`.
- Put spread, wing split and delta benchmark (ADR-0193, offline, never
  decision-eligible): `PutSpreadQuoteBacktest` is `CondorQuoteBacktest` on the
  put wing alone (same knobs, books and walk; two legs of fees; American put
  carry only; it enters where the condor's call side is unquotable). Every
  entered cell of either backtest carries `side_pnl_usd` (`put`/`call`, summing
  to `pnl_usd`; metrics `<book>_<side>_{total_pnl_usd,mean_pnl_usd,hit_rate}`)
  and a delta-matched stock benchmark (`delta`, `equity_pnl_usd`; metrics
  `<book>_delta_equity_total_usd`, `_residual_mean_pnl_usd`, `_residual_t`,
  `_pnl_t`, `_n_no_delta`; Black-76 hedge ratio at rate 0, an approximation
  that ignores dividends and early exercise). The 14 SPY/QQQ cells ship
  generated `configs/grid/<cell>-put-spread.json` (`short_q` 0.16, `wing_z`
  0.65). Run: `python -m dskit.pipeline walkforward configs/grid/spy-30-45-put-spread.json --asof <today>`.
  Two things to know when reading the numbers. Every `*_t` is the `lags=0`
  Newey-West t, mean / (sd / sqrt(n)) with the standard deviation on divisor
  n, so it overstates a sample-sd (n - 1) t by sqrt(n / (n - 1)) (1.22 at n =
  3, 1.02 at n = 30); a series with no variance in the stats owner's sense (spread
  at most `dskit.pipeline.stats.NO_VARIANCE_RTOL` of its largest magnitude, i.e.
  constant to float noise) reads 0.0 rather than a rounding artifact. And the delta
  benchmark reads `dividend_amount` (the cash paid on ex-dates in the window),
  so even the put spread refuses an underlying series without it; only its
  American charge (put carry) is dividend-free.
- Entry-gate study (ADR-0194, offline, annotate-only, never decision-eligible):
  does standing aside when the VIX curve is inverted, or when the variance
  premium is not positive, remove losing entries? `VolRegimeSignals` takes the
  model's `rows` and the VIX3M closes (`term`, an `IndexCloseRows` over
  `cboe-index-wide`) and, per instrument in `asof_ms` order, gives every row
  `vix_term_ratio` (VIX / VIX3M), `vix_term_ratio_pct` (its
  `dskit.pipeline.stats.expanding_percentile` among the instrument's EARLIER
  ratios; null before `min_history` 252), `vrp` ((VIX/100)^2 less
  `periods_per_year` 252 x realized variance, `rv_22` being per-session) and
  the booleans `gate_term_inverted` (ratio >= `inverted_at` 1.0),
  `gate_term_high_pct` (percentile >= `high_ratio_pct` 0.8),
  `gate_vrp_nonpositive` (`vrp` <= 0) and `gate_any` (true if any is true; null
  if none is and any is null). A missing or non-positive input gives null,
  never false. **Every value is read from the PREVIOUS session's row**
  (`lag_sessions` 1) and that day's VIX3M close: the 16:15 ET VIX close of day
  t cannot inform a 16:00 ET entry on day t. All knobs are optional and
  default-deny (the shipped documents write every one out, so a document's
  identity hash covers the thresholds); the node is forbidden for serving. All three backtests
  (`CondorBacktest`, `CondorQuoteBacktest`, `PutSpreadQuoteBacktest`) take an optional `gate_fields` (distinct row-field names,
  bool or null): each ledger entry then records `gates` from its ENTRY row (a
  non-bool value, or a declared field the row lacks, refuses) and every book
  adds, per gate, `<book>_<gate>_closed_n` / `_closed_mean_pnl_usd` /
  `_closed_t` (gate true: it would have stood aside), the same three `_open_*`
  (false) and `_unknown_n` (null) over its traded cells. **No entry is
  skipped**: the trades are those of the same document without `gate_fields`, so
  the metrics say what standing aside would have removed, not what a gated
  strategy earns. The 14 put-spread documents now carry the study (they had
  never been run) and each SPY/QQQ cell ships `configs/grid/<cell>-gate.json`,
  its condor document with the study; the study appends its description to the
  source document's notes and the put-spread documents keep their own names. It needs VIX3M in the store
  (`source-cboe-index-wide.json`, history from 2007-12):
  `python -m dskit.pipeline walkforward configs/grid/spy-30-45-gate.json --asof <today>`.
- Payoff selector (ADR-0195, offline, never decision-eligible):
  `PayoffSelectQuoteBacktest` is `CondorQuoteBacktest` where the forecast also
  picks the structure. At each entry every candidate (`candidate_structures`
  from `put_spread` / `call_spread` / `condor`, their order breaking ties, x
  `candidate_short_q` in (0, 0.5) x `candidate_wing_z` > 0) is snapped at the
  horizon scale, priced at bid/ask less fees, dropped if a credit gate refuses
  it (band, quotability, geometry, `nonpositive_credit`,
  `credit_not_below_width`) and scored `E_P[pnl] / max_loss`: `E_P` over the
  forecast draws, `max_loss` the widest vertical in USD less the credit. The
  best score wins, an exact tie going to the earlier declared candidate;
  `model` enters it when `E_P` > `min_edge_usd`, `always` regardless, and
  `implied` stays the VIX-implied condor at `short_q` / `wing_z` (both stay
  required); with no scorable candidate the first two skip as
  `no_scorable_candidate`. Each model/always cell records `selected`
  (`structure`, `short_q`, `wing_z`, `score`, `n_candidates_scored`); metrics
  add `<book>_n_<structure>` and the side metrics cover the traded cells that
  hold that side; the report kind is `archived_quote_payoff_select_backtest`.
  The 14 SPY/QQQ cells ship `configs/grid/<cell>-select.json` (har-vix) and
  `<cell>-empirical-select.json`, both with the ADR-0194 study and the
  pre-registered 45 candidates (`grid.SELECT_*`: the three structures x
  short_q {0.10, 0.16, 0.20, 0.25, 0.30} x wing_z {0.35, 0.65, 1.0}). **Reading
  them:** the empirical rung's forecast is the unconditional standardized shape
  scaled by TRAILING realized vol, so its selector sees the quotes plus a
  trailing-vol forecast (not the quotes alone), while the har-vix selector sees
  the conditional forecast. The har-vix minus empirical DIFFERENCE of the model
  books (one chain, one candidate set, the same rules) measures the
  conditional-forecast increment over that baseline, never either run's level;
  `always` is the same comparison without the edge gate.
  Run: `python -m dskit.pipeline walkforward configs/grid/spy-30-45-select.json --asof <today>`
  and the `-empirical-select` twin.
- Volatility-scaled sizing study (ADR-0196, offline, annotate-only, never
  decision-eligible): how MUCH to sell. `VolSizingWeights` (beside
  `VolRegimeSignals`, on the same one-session lag, both subclassing
  `_LaggedRowSignals`) reads the previous row's `implied_field` (`iv_index`) and
  `realized_field` (`rv_22`) and gives every row three weights against the
  expanding median of the EARLIER readings
  (`dskit.pipeline.stats.expanding_quantile`): `size_inv_implied_var`
  (median VIX^2 / VIX^2, the volatility-managed direction),
  `size_inv_realized_var` (the same on realized variance) and `size_implied`
  (VIX / median VIX, the opposite bet), each clipped to [`min_weight` 0.25,
  `max_weight` 4.0] and null before `min_history` 252 earlier readings or on a
  missing or non-positive input. Every backtest takes an optional `size_fields`
  (distinct row-field names; a positive finite weight or null; a declared field
  the row lacks, or another value, refuses): each ledger entry records `sizes`
  from its ENTRY row and every book adds, per field and over its traded cells
  that have a weight, `<book>_<field>_n`, `_mean_weight`, `_total_pnl_usd` (sum
  of w x pnl), `_pnl_per_weight` (that over the sum of w: comparable to the
  unsized mean), `_t`, `_cvar_usd` and `_max_drawdown_usd` (on the w x pnl
  sequence) and `_unknown_n`. **No trade changes**: one contract stays one
  contract, so this says what sizing would have done, not what a sized strategy
  earns. The 56 gate, put-spread, select and empirical-select documents gain a
  `sizing` node right after `signals` (every knob written out, so the hash covers
  it) and `size_fields`, through `grid.sizing_study_document`; each of them now
  ends its notes with ONE run sentence for its own file.
- Allocation study (ADR-0196, read-only, never decision-eligible): where to
  sell. `python -m index_options.ledger_studies allocate <walk dir> <walk dir>
  [...] [--book model]` takes the walk-forward summary directory of each
  underlying (SPY first wins ties; two or more, one instrument each), reads every
  fold's backtest record and report (`runs.walk_fold_dirs`,
  `driver.resolve_json_artifact`) and gathers the book's entered cells (`model`
  by default, or `always`). The ex-ante score of a cell is its entry's
  `model_expected_pnl_usd / max_loss`, `max_loss` being
  `contracts.structure_max_loss` (for a condor or a spread `multiplier x the
  widest vertical - credit_usd`; the legs: the report's own, or
  `selected.structure` for the selector). **Every series is over the SHARED
  dates**, those on which EVERY walk entered: `allocate` takes, on each, the cell
  with the highest score (a tie goes to the earlier argument), `equal` the mean
  P&L of the walks, and each underlying is also listed `alone:<SYMBOL>` on those
  dates. Three blocks are printed: `n_shared` and that table
  (`series n mean_pnl_usd t cvar5_usd max_drawdown_usd`, from the backtests' own
  owners of those statistics); `walks` (each one's instrument, folds, entries and
  first and last entry date); and, labelled NOT comparable with the first, the
  same rows over the UNION of the dates (a series may then cover dates another
  lacks, as SPY's 2008-2010 against QQQ's start). It refuses, with one `error:`
  line and exit 1, a walk whose summary or any fold is not `ran`, a walk whose
  folds do not all declare the same `dte_min` / `dte_max`, a report that is not
  an archived-quote backtest and any cell that cannot be scored; it writes
  nothing.
- Debit structures (ADR-0197, offline, never decision-eligible): the
  positive-convexity side the credit structures sell.
  `DebitStructureQuoteBacktest` (abstract over `_target_strikes` and the member's
  own `LEGS`, `SIDES`, `REPORT_KIND` and `UNITS`: a member that leaves one out
  refuses at construction, it never prints a condor-labelled report)
  subclasses `CondorQuoteBacktest`, so the walk, settlement, side split, delta
  benchmark, gates and sizing are the condor's, and prices the DEBIT: long legs at
  the ask, short legs at the bid, plus fees. `credit_usd` stays the signed cash at
  entry (NEGATIVE for a debit, so `<book>_mean_credit_usd` is negative) and P&L
  is the condor's formula. A book refuses `nonpositive_debit` (the maximum loss,
  `contracts.structure_max_loss`, is not positive) and, for a spread,
  `debit_not_below_width` (the debit in USD, FEES INCLUDED, reaches `multiplier`
  x the width: it cannot finish positive); `model` enters
  when `E_P[pnl]` > `min_edge_usd`, `always` every time, `implied` by the
  VIX-lognormal quantile at the chain's ATM iv. **The American charge** on a debit
  vertical's short leg is the inherited ADR-0187 conservative bound, which
  ignores the protecting long leg (assignment can only help the holder of a
  debit vertical): it is a pure penalty there, up to the short strike x
  (exp(`carry_rate` x the time to settlement) - 1) x `multiplier` for a put (the
  dividends for a call), so it biases every debit vertical's P&L, and the hedge
  verdict, AGAINST the sleeve. A straddle holds no short leg and pays `0.0`.
  Members (each with its own
  default-deny knobs; none takes `short_q`): `LongStraddleQuoteBacktest` (the one
  strike nearest the close, within `max_abs_log_moneyness`, where the put AND the
  call can be bought, the lower on a tie; no quantile knob, so all three books
  trade one strike), `LongCallSpreadQuoteBacktest` (long call at the forecast's
  `long_q` quantile, default 0.5, short call `wing_z` standardized units above)
  and `LongPutSpreadQuoteBacktest` (long put at `long_q`, default 0.35, short put
  `wing_z` below; strikes listed low to high). A spread's legs snap OUTWARD (calls
  up, puts down) onto the nearest strike quotable for their side (bought: ask and
  ask size; sold: bid and bid size, strictly beyond the bought one). Report
  kinds `archived_quote_long_straddle_backtest`, `..._long_call_spread_...`,
  `..._long_put_spread_...`; the charge is the short legs' only (a straddle has
  none) and the delta benchmark is ~0 (straddle), positive (call spread) and
  negative (put spread). Run `python -m dskit.pipeline walkforward
  configs/grid/spy-2-3-long-straddle.json --asof <today>` (the straddle on buckets
  1, 2-3 and 5, with the ADR-0194 gate and ADR-0196 sizing studies: the
  hypothesis under test, Johnson 2017, is that it pays when the VIX curve is
  inverted, at short horizons; it is not a finding here. Its notes read a TRUE
  gate as where that hypothesis TRADES, so `_closed_` is the split it would have
  taken and `_open_` the split it would have stood aside from, the reverse of the
  credit structures'; its sizing notes say what a weight means for a buyer, not
  a seller) and `configs/grid/spy-30-45-long-call-spread.json` /
  `-long-put-spread.json` (`long_q` 0.5 / 0.35, `wing_z` 0.65; plain); QQQ twins.
- Hedge-sleeve study (ADR-0197, read-only, never decision-eligible): does a
  bought-convexity SLEEVE earn its place beside a CORE book at the same tail
  risk? `python -m index_options.ledger_studies hedge <core walk dir> <sleeve walk
  dir> [--book model]`; both walks the same instrument and bucket, both fully
  `ran`. It joins the two ledgers' entered cells on entry date (a date in one walk
  only is counted and printed, never joined) and forms core+sleeve per date and
  `k = CVaR5(core+sleeve) / CVaR5(core)`, the scale at which a SMALLER core has
  the combined book's tail. **Reading it:** the table lists `core+sleeve`,
  `k*core` (the same CVaR5 by construction), `core` and `sleeve` over the joined
  dates (n, mean, t, CVaR5, drawdown); the verdict line says the sleeve earns its
  place only if core+sleeve's mean exceeds k*core's, both at the printed cent (a
  sleeve proportional to the core ties, however its float noise falls). A `k`
  above 1 means the sleeve made the tail worse and the matched core is LARGER
  than one contract: a `note:` line says so. A core with no tail loss, or
  a combined book with none (k would not be a positive scale), refuses with one
  `error:` line.
- Executable decision clock and account study (ADR-0258, PROPOSED; never
  decision-eligible). `configs/run-equity-condor-robust-backtest-v2.json` is the
  robust condor replay decided after the close of t and filled at the first later
  session's VWAP: `ExactDteBarChain` `fill_session: "next"` (default `"same"` =
  legacy) joins a `fills` stream, `RobustCondorBatchSelect` reprices each trade
  leg by leg with the ARM's own haircut and liquidity rule
  (`nodes.liquid_leg_haircut`, the one owner also used at the decision),
  all-or-none: a missing t' bar, a failed arm rule or a negative net short price
  makes it `unfilled`, counted by reason and never replaced. `CondorExpirySettle`
  dates entries at `fill_date`, skips `unfilled`, and with
  `exercise_threshold_usd` flags each leg `itm` / `pin_zone` and each condor
  `would_deliver_shares` (disclosure only; P&L stays intrinsic).
  `python -m index_options.ledger_studies account <run dir> --max-concurrent N
  --max-per-symbol N --max-per-date N --max-reserved-fraction F` reads a
  completed (`ran`) replay's run-report evidence (`artifacts/diagnostics/evidence.json`,
  stages `sizing` and `replay`; node records hold only list lengths) and admits
  orders at decision time: priority is ex-ante robust value per reservation
  (decision max loss, fees once), then symbol; a reservation is released at the
  outcome's saved settlement date before that day's decisions, and an order later
  unfilled keeps its slot. Capital is 1, 1/2 and 1/4 of the nominal arm's
  unconstrained peak reservation. It is not a margin, mark-to-market or delivery
  model.

- Grid-CDF prescription bridge (ADR-0276, research only):
  `CDFQuoteCondorSelect` takes bounded saved CDF rows, scored-row spot/scale,
  Theta quotes and daily bars. It projects the CDF to eligible raw strikes,
  delegates one condor or no-trade choice (nominal by default, optionally W1-robust)
  to `RobustCondorSelect`, then
  freezes those legs for the next session's EOD NBBO fill proxy. Its orders and
  raw-basis quote rows go to `OptionStructureLedger`; it reports refusals and
  a 25% extra-spread sensitivity. The 2019 warm-up uses the base-model fallback;
  the January 2020 M51 replay is only a diagnostic, not a profit claim.
- Free-leg prescription bridge (ADR-0276): `CDFQuoteOptionSelect` reviews the
  first scored date each ISO week and delegates to `RobustOptionSelect`.
  Each eligible call/put can be bought, sold or skipped in integer quantities;
  no fixed leg count, order, OTM restriction or strategy template.
  Required solver.max_total_contracts bounds gross contracts; displayed ask/bid
  depth bounds buys/sells. Cash wins a zero-value tie; other ties prefer fewer
  total contracts. Output legs carry quantity and total fee_usd; `structures`
  supplies signed quantities to OptionStructureLedger. Frozen quantities must
  fit next-session depth or the whole book is unfilled, without weekly retry.
  Under `fill_sizing` `available_size` a method result also reports `partial`
  beside `unfilled`: admitted books filled below their selection (ADR-0337).
- The free-leg objective uses the same finite-grid W1 set and explicit NBBO
  costs. Full-domain maximum loss, including unlimited call-tail loss, is
  reported separately. The contract count bound is not a dollar-loss or capital
  limit. Positive profit can consume the entire bound; the forecast alone does
  not determine account size. There is no portfolio risk cap or calibrated radius.
- Post-solve strategy diagnostics (ADR-0276): `option_strategy` labels the actual
  same-expiry option book by rights, signed quantities and strike geometry.
  Common names include iron/reverse iron condors, iron butterflies, verticals,
  ratio spreads/backspreads, straddles/strangles, butterflies, single-right
  condors, synthetic forwards and boxes. Other complete books remain `custom`.
  Quantities normalize by GCD while retaining actual size; e.g. ten short puts
  are `short_put`, units 10. Labels never constrain the optimizer.
- Bridge `summary.strategy_groups` groups by name/variant and separates selected,
  filled, unfilled and cash counts, selected contracts, and selected/filled sums
  of **decision-time robust expected dollar profit**. Skips are excluded.
  Ledger groups use the same anatomy keys and report opened/closed/unsettled/open
  counts, gross contracts, unbounded-loss counts, and **closed-only** option P&L,
  total P&L, fees and option wins/losses/flats, means and win rates. Missing closed
  samples yield null means/rates. Hedging remains separate from option labels.
  These descriptive dollar totals are size-dependent; grouping across tickers,
  dates or regimes and risk-normalized comparisons require a further analysis.
  Persistent forecast/outcome gaps can motivate a bias investigation, but these
  summaries alone do not establish profitability or predictive bias.

> Data rule: every dataset a run reads is an onboarded source and configs name it by catalog
> source, never by an absolute path (repo `CLAUDE.md`, "Data enters through onboarding").
> Inputs that still break it are listed in `docs/plans/README.md`, "Data-source debt".

## Real data: Cboe pull, chain recorder, zoo and VIX-proxy backtest (ADR-0182)

Cboe serves daily SPX/VIX history and a 15-minute-delayed option chain with no
credential (`dskit.onboarding.libs.cboe:CboeConnector`). Two sources, because
the pack's knobs are per source: `cboe-index` (`index_daily`, SPX + VIX) and
`cboe-chain` (`option_chain`, SPX + XSP, roots SPXW/XSP, 70 DTE). The run
configs read `./ob` relative to the working directory; keep the store durable
outside the repo and symlink it (`ob/` is git-ignored and outside the manifest).

```bash
# once: durable store, both sources registered and active
mkdir -p ~/data/index_options
python -m dskit.onboarding init --root ~/data/index_options/ob
python -m dskit.onboarding register-source cboe-index --catalog-source cboe-index \
  --connector cboe \
  --config @configs/source-cboe-index.json --activate --root ~/data/index_options/ob
python -m dskit.onboarding register-source cboe-chain --catalog-source cboe-chain \
  --connector cboe \
  --config @configs/source-cboe-chain.json --activate --root ~/data/index_options/ob
ln -s ~/data/index_options/ob ob

# pull (repeat any day to extend the history; the cursor resumes)
python -m dskit.onboarding acquire --source cboe-index --stream index_daily \
  --mode backfill --root ./ob

# recorder: schedule twice per trading day, 15:50 and 16:20 ET (cron/Task Scheduler)
python -m dskit.onboarding acquire --source cboe-chain --stream option_chain \
  --mode live --root ~/data/index_options/ob

# one rung (walk-forward: yearly val folds 1995 -> the pull date)
python -m dskit.journal init --root .     # once per working directory
python -m dskit.pipeline walkforward configs/run-real-har.json --asof 2026-09-23

# the zoo: first call plans only; paste the printed inventory sha256 and
# approved_by into run-real-zoo.json's approval stage, then run it again
python -m dskit.pipeline staged configs/run-real-zoo.json --asof 2026-09-23
```

- `IndexCloseRows` projects one symbol of `index_daily` into the envelope the
  feature nodes read; the configs key the VIX rows by date with dskit's `keyby`
  (node `vix_by_date`) and join them onto SPX with dskit's `join` (`how: left`),
  so a pre-1990 row keeps `iv_index` null.
- `CondorBacktest` (node `backtest`) reads each rung's forecast rows over val:
  one condor every `hold_steps` = 21 rows (the label horizon, non-overlapping),
  settled at `close x exp(label)`. Books `model` (forecast quantile strikes,
  entered when forecast expected P&L at proxy prices beats `min_edge_usd`),
  `always` (same strikes, every entry) and `implied` (VIX-lognormal strikes).
  Metrics are flat (`model_total_pnl_usd`, `implied_cvar_usd`, ...) per fold
  in `carry.json`; the report holds the per-trade ledger.
- Pricing is `vix_proxy` (dskit's `option_pricing.VolIndexSmileQuotes` at the
  VIX close: Black-76 on a calibrated smile clamped to [5%, 200%] IV, plus a
  half-spread), never a quote, so the report is never decision-eligible;
  absolute P&L is indicative and the model/always/implied comparison on
  identical prices is the signal. Recorded chains later calibrate the proxy.

[Explanations](docs/explanations/README.md) indexes the current documents and
keeps the synthetic instrument example.
[Plan](docs/plans/README.md) describes the separately gated data/ML/MIO work.


### Historical end-of-day chains: options-dataset-hist (ADR-0182 amendment)

The MIT-licensed archive (SPY 2008-2025, QQQ 2011-2025, IWM 2008-2025; one
row per contract per day at the 16:00 ET close) enters the same
`option_chain` stream as the recorder through dskit's `optionshist` pack.
`configs/source-optionshist-chain.json` pins the mirror's commit and every
file's sha256; the pack refuses an unpinned, missing or changed file.

```bash
git clone https://github.com/anahatsingh-ui/options-dataset-hist.git   ~/data/options_archives/philippdubach_full
git -C ~/data/options_archives/philippdubach_full checkout 37f6c456fe1a4775c875673fb8ef907d5cd2fd66
python -m dskit.onboarding register-source optionshist-chain   --catalog-source optionshist-chain --connector optionshist   --config @configs/source-optionshist-chain.json --activate --root ~/data/index_options/ob
# each pull emits at most max_days (63) trading days after the cursor;
# repeat until a pull reports 0 records
python -m dskit.onboarding acquire --source optionshist-chain --stream option_chain   --mode backfill --root ~/data/index_options/ob
```

`quote_time` is the date's 16:00 New York close in UTC (early closes too);
`underlying_price` is the archive's daily close (None for SPY 2024-01-15, a
holiday with two stray rows); `last_trade_time` is None; the archive's
`in_the_money` column is wrong and never read. `acquired_at`, not
`quote_time`, is when this history became known.

The same source's second stream, `index_daily` (ADR-0187), is the archive's
`underlying_prices.parquet`: one row per (symbol, date) with the raw close,
`dividend_amount` and `split_coefficient`. Pull it once per source:

```bash
python -m dskit.onboarding acquire --source optionshist-chain --stream index_daily   --mode backfill --root ~/data/index_options/ob
```

### Multi-horizon ETF grid, archived-quote backtest, zoo and HPO (ADR-0187)

A cell is one underlying (SPY, QQQ, IWM) and one days-to-settlement bucket
({1}, {2,3}, {5}, {7..10}, {14}, {21}, {30..45}; no 0DTE). `configs/grid/`
holds one `har-vix` walk-forward document per cell (`<symbol>-<bucket>.json`),
generated from `run-real-har-vix.json` by `index_options.grid`: the
`underlying` reader (`IndexCloseRows` over the archive's `index_daily`, read
from the first row after the last split), the bucket's label horizon in
`labels`/`fwd` and `scale_multiplier = sqrt(h)`, yearly folds from the first
year the archive lists the underlying, and an embargo of `dte_max + 7` days.
SPY and QQQ cells add `chain` (`ChainQuoteRows`: that symbol's 16:00 ET quotes
bounded at intake to the bucket, the 0.5 strike grid and a log-moneyness band,
parsed once per process) and `backtest` (`CondorQuoteBacktest`: the nearest
listed expiry, strikes snapped outward onto quotable listed strikes, the
implied book from the chain's ATM iv, settlement on the last close within four
days of the settlement date, and a conservative early-exercise charge —
dividends on an in-the-money short call, carry on an in-the-money short put —
because ETF options are American). IWM has no dividend source, so its cells
run labels, forecasts and scores only. A fold in which nothing can enter
records zero trades with every reason counted; the two plumbing refusals are
a split with no forecast rows and an empty chain.

```bash
# the cell documents are generated; edit the base rung or the grid table, then
python -c "from index_options.grid import write_grid; write_grid('configs')"
python -m dskit.pipeline walkforward configs/grid/spy-30-45.json --asof <today>
# every cell: the other rungs, a zoo over the four, and per-fold HPO (owner
# question 4, expanded 2026-09-27 to run on all 21 cells, not one)
python -m dskit.pipeline staged configs/grid/spy-30-45-zoo.json --asof <today>
python -m dskit.pipeline walkforward configs/grid/spy-30-45-hpo-har-vix.json --asof <today>
```

The zoo is the ADR-0097 protocol (plan-only first; paste the inventory sha256
into `approval`). A zoo candidate may carry no search node, so tuning is its
own document: `spy-30-45-hpo-<rung>.json` runs `hpo-grid` over the rung's own
knobs (`model.ridge_alpha`; `model.lgbm_params.*`) with the val twCRPS as the
objective, re-tuned per fold — a measurement of the tuning procedure
(ADR-0043). Ship a winner by pinning it into the cell document.
`index_options.grid.cell_files(configs_dir, cell)` writes the same set for
any other cell. Before the grid runs, measure one bounded `ChainQuoteRows` scan
on the finished ingest (ADR-0187 step 0: at most 30 minutes and 6 GB).

## Layout

```text
pyproject.toml; .gitignore; README.md; AGENTS.md; CLAUDE.md
journal.json
index_options/             # __init__.py, contracts.py, observations.py, nodes.py (CDFQuoteCondorSelect, ADR-0276),
                           # distribution.py (condor under a forecast, ADR-0168);
                           # grid.py (the ADR-0187 cell table + document generator);
                           # ledger_studies.py (read-only studies over walk ledgers: allocate, ADR-0196; hedge, ADR-0197; account, ADR-0258;
                           # MIOPacketStudy `recorded`: a worker's integer actions re-derived and replayed here, ADR-0297);
                           # mio_worker.py (ADR-0297, PROPOSED: MIOMethodBundle stages one study's pinned code and inputs; MIOMethodWorker
                           # solves one method anywhere and returns integer actions plus solver certificates (an objective and a bound, on
                           # disk in sealed directories, never shown); WSL re-derives every value);
                           # (the coordinator is NOT in this package, so a fix never changes a code pin: see tools/ below);
                           # mio_greeks.py (ADR-0310: MIOGreeksDiagnostics, Greeks, stock-equivalent split and exposure over a SAVED closed MIO run; read-only, sealed window; A2 keys quarter, dividends, seal_crossing, cell_by with cadence; per-method direction_read in the summary, quarter on every row, decision-session forward hedge; every parity forward passes contracts.usable_parity_rows, the one filter built on contracts.usable_quote that the quote nodes also call (parity_rows, parity_filter counts in the summary); configs/mio-greeks-template.json);
                           # ADR-0312 A1 S3, hedge stress: python -m index_options.mio_execution_stress <v6 document> (scenarios static_forward_hedge_rNNN[_carry], no solve);
                           # ADR-0317 A, deployment stress: python -m index_options.mio_execution_stress <v7 document> (the seven ADR-0280 cases plus eight severity cases, shocks.json, verdict.json; template configs/mio-deployment-stress-template.json; no solve);
                           # evidence: python tools/hedge_evidence.py <stress root> <formulation> COHORT=YYYYQn... --registry R --out NEW.json [--greeks YYYYQn=greeks-summary.json] [--books YYYYQn=books.csv] [--e4-input walk-summary.json] (read-only, one new verdict file); the program twin: python tools/hedge_evidence.py program <formulation> --controls YYYYQn=doc.json... --programs YYYYQn=doc.json... [--carries YYYYQn=doc.json...] [--timing WEEK=unhedged.json,hedged.json...] --registry R --out NEW.json
                           # joint_checks.py (ADR-0331 amendment 2, Path A0014: PredictionJoin, SnapshotPicker, OvershootTable, LandingRule, SnapshotScores, PairCoItm; the copula joint-scenario checks, report only)
                           # edge_calibration.py (ADR-0311 stage 4 + A4: IndexOptionsEdgeWalk, the weekly MIO's edge-reliability walk as a thin child of dskit's EdgeReliabilityWalk; EdgeItemFeatures is the row seam the study will share; read-only, sealed window, MIO's own _prepare/_usable_quote/_settlements rules pinned by test; template configs/edge-calibration-template.json, no run approved; documents are per quarter via `mio_documents` {quarter: {path, sha256}}, a chain not covering a quarter refuses `chain_not_covered`. RUN: `PYTHONPATH=.:children/index_options python -m dskit.pipeline validate <cfg>.json`, then `... python -m dskit.pipeline run <cfg>.json --asof 2021-06-30` from the repo root; the documents and pins must come from `quarterly_forecasts pin`; outputs under out_dir: map-<t>.json, rows/, the csv tables and summary.json with `reads` and `direction.e4_input`)
                           # mio_run_events.py (ADR-0283: MioRunRows, one method of a saved MIO result.json as event rows; the
                           # report document is configs/mio-report-limited36-available-size-20261029.json)
                           # mio_stress_coverage.py (ADR-0278: pinned opt-in 2019 one-day account mark coverage driver; prepare, execute, aggregate);
                           # theta_exact_expiry.py (ADR-0270: ThetaExactExpiryTables, the frozen Theta chains -> the
                           # exact-expiry surface, lifecycle, chain archive and own_iv series; no model)
                           # strike_region_scores.py (ADR-0270: StrikeRegionScores, saved CDFExperiment fits scored on fit and
                           # validation rows around the listed strikes: model, horizon_empirical baseline and market-implied curves;
                           # rows/cells/curves/summary; no fit, no dskit change)
                           # pricing, tail mean and drawdown are dskit's (ADR-0182)
tools/                     # mio_parallel_queue.py (ADR-0297, PROPOSED): the WSL coordinator, outside the pinned package; run it, never import it from a study
julia/MioChain/            # ADR-0334 addendum 1: the chain generated from configs/mio-chain.json (src/generated, never hand-edit)
                           # and OptionBook (src/option_book.jl); julia --project=julia/MioChain julia/MioChain/test/runtests.jl
configs/                   # source-fixture.json, suite-fixture.json, run-fixture.json,
                           # mio-chain.json (ADR-0334 addendum 1: the chain declaration) + mio-chain-run-template.json and
                           # mio-chain-run-synthetic.json (julia/MioChain run configs; launcher only, authorisation null;
                           # boundary tables written by index_options/mio_chain.py over dskit libs/boundary_writer.py),
                           # mio-chain-run-ablation-synthetic.json and mio-chain-run-placebo-synthetic.json (ADR-0338:
                           # six arms on one profit matrix; the pricing-law placebo; synthetic only, authorisation null),
                           # copula-screen-2019.json, copula-confirm-2020q1-2021q2.json (ADR-0332 stages S and C; refuse: nulls),
                           # run-calibrated-market-error-study.json (ADR-0290; retrospective residual study),
                           # run-option-scenario-stress.json (synthetic what-if repricing),
                           # run-implementation-survival-synthetic.json (ADR-0337: ledger, attribution, control arms),
                           # run-synthetic-distribution.json (ADR-0168 harness),
                           # run-synthetic-har/-lightgbm.json + run-distribution-zoo.json (ADR-0181),
                           # run-synthetic-dispersion-cost.json (ADR-0340: the dispersion cost screen, synthetic only),
                           # source-cboe-index/-chain.json, run-real-distribution/-har/-lightgbm.json
                           # + run-real-zoo.json (ADR-0182); run-real-vix/-har-vix/
                           # -lightgbm-vix.json (VIX as a scale feature); source-cboe-chain-wide/
                           # -index-wide.json (wide recorder + vol indices)
                           # source-optionshist-chain.json (EOD SPY/QQQ/IWM chain archive,
                           # sha256-pinned, ADR-0182 amendment)
                           # run-equity-condor-robust-backtest-v2.json (ADR-0258: the robust
                           # condor replay with fill_session next, a fills stream, exercise flags)
                           # run-forecast-dispersion-ic.json (ADR-0259: T2 of the edge-and-harvest
                           # note, the forecast-dispersion IC on the v2 saved inputs; run 2026-10-10, T2 failed)
                           # run-theta-chain-census.json, run-theta-chain-features.json (ADR-0265: the
                           # H-census and the NBBO chain-day features over the ThetaData sample at
                           # /home/russell/data/thetadata/options-tested, read-only, end_before 2026-01-01)
                           # run-theta-chain-events.json (ADR-0265 node 5: the earnings-like events of
                           # the sample root from the front-IV crush, retrospective labels) with
                           # theta-earnings-labels-2016-2020.json (dev-period announcement dates)
                           # run-theta-exact-expiry-tables.json (ADR-0270: the frozen Theta export through
                           # ThetaExactExpiryTables into surface/lifecycle/archive/own_iv; new output_root per run)
                           # strike-screen-panel-source.json + strike-screen-folds-screen.jsonl (ADR-0270: the arms study repurposed; ONLY materializes the
                           # exact-expiry panel through cdf_study --stage panel; pinned to strike-screen-protocol.json by tests/test_strike_screen_panel_source.py)
                           # run-strike-screen-fits-{L1,L3,timing,control}.json (ADR-0270: the CDFExperiment fit documents, L1 and L3 losses,
                           # the L1 timing pilot and the block-shift label control; placeholder pins; tests/test_strike_screen_fits.py; no fit until registered)
                           # run-strike-region-scores.json + run-strike-region-scores-L3.json (ADR-0270: StrikeRegionScores over one CDFExperiment output each;
                           # placeholder paths)
configs/grid/              # ADR-0187, generated: 21 cell documents <symbol>-<bucket>.json
                           # (har-vix) + every cell's <symbol>-<bucket>-{empirical,vix,
                           # lightgbm-vix,zoo,hpo-har-vix,hpo-lightgbm-vix}.json (owner
                           # question 4, expanded 2026-09-27 from the one worked cell)
                           # + <symbol>-<bucket>-put-spread.json for the 14 SPY/QQQ cells (ADR-0193)
                           # + <symbol>-<bucket>-gate.json for the 14 SPY/QQQ cells; both carry
                           # the ADR-0194 gate study (VIX3M + VolRegimeSignals)
                           # + <symbol>-<bucket>-select.json and -empirical-select.json for the
                           # 14 SPY/QQQ cells (ADR-0195 payoff selector, with the gate study)
                           # (all 56 of these carry the ADR-0196 sizing study: VolSizingWeights)
                           # + <symbol>-<bucket>-long-straddle.json for SPY/QQQ buckets 1, 2-3, 5
                           # (gate + sizing studies) and <symbol>-30-45-long-call-spread.json /
                           # -long-put-spread.json (ADR-0197 debit structures)
fixtures/                  # contracts.jsonl, quotes.jsonl, settlements.jsonl
docs/decisioning/           # actions.csv, owner path.csv, generated README.md; technical-design.json + .html (TDD)
docs/explanations/README.md # index of the explanations; the synthetic condor payoff example
                            # mio-inputs, itm-classifier-training, option-miscalibration-test, joint-scenarios-design (.tex + .pdf): the current documents
                            # archive/mio-chain-20261130/: the retired chain document and its generated LaTeX fragments (never hand-edit)
                            # archive/t-copula-20261127/: the 27 November t copula implementation write-up and its evidence
                            # robust-condor-selection.md (+ .svg): robust selection by hand
                            # mio-glossary.md: plain-language MIO run-report terms (ADR-0283)
docs/plans/README.md        # gated research stages
docs/plans/mio-json/       # study.json + plan/run/compare.template.json (proposed; not executable)
                           # + calibrated-arm / hedged-program-arm / combined-arm / timing-check-arm / timing-check-control .template.json (ADR-0313 I8: new method ids on w1_010_shock10_lp, seal 2021-07-01; NOT run configs: `PYTHONPATH=.:children/index_options python children/index_options/tools/mio_instantiate.py <template> --base <quarter run doc> --name N --output-root DIR [--edge-maps-pin PIN.json] [--decision-week D] --out DOC.json`, then `validate`, then `run`; exact sequence in each `notes`; tests/test_mio_integration_templates.py). MIOGreeksDiagnostics reads a hedged arm: the recompute adds the recorded forward leg, the attribution columns are the OPTION legs, the leg is `hedge_pnl_usd` per book and `forward_hedge_pnl_usd` / `n_forward_hedged` in the summary
docs/memos/README.md        # execution-evidence convention; 2026-09-24 real-data closeout
docs/research/              # README.md, .gitkeep; distribution-modeling/, real-data-backtest/ notes
tests/                     # conftest.py; test_contracts, observations, nodes,
                           # configs, integration, distribution,
                           # synthetic_distribution_run, distribution_zoo, real_data,
                           # quote_backtest, debit_backtest, ledger_studies, theta_exact_expiry, strike_screen_panel_source, strike_screen_fits, strike_region_scores,
                           # mio_run_report, mio_run_report_contract (ADR-0283) (.py)
```

Journal infrastructure starts empty. Only the human owner changes Path or
Current Work. The generated decisioning README shows the full Path and latest
10 Actions; actions.csv retains append-only history. Never hand-edit generated
files. Tests and the demo journal in isolated temporary directories.

## Stock options applicability — approved single-stock child

The ETF quote, four-leg structure, distribution and walk-forward methods here
can also inform listed stock options. For the proposed first stock study, the
physical forecast is trained and selected only on pre-option adjusted stock and
market history; option data later define the optimizer's feasible action set and
decision-time economics. ADR-0212 approved a separate thin
`stock_options` child with AMZN as the first research case and MSFT as the
second-symbol check. The
current generated grid still names only SPY/QQQ/IWM; its VIX feature and split
rules are not ready for stocks. Every stock document must label stock-specific
assumptions and state that the existing American charge does not simulate share
assignment. This child remains index-only; the source and reuse audit is in
docs/plans/README.md. A0626-A0629 retain the audit trail created here before the
stock-options child existed.

## Stock feature tables (workflow-features)

Two keyed tables for the stock study, built by the framework and onboarded as store sources
(`configs/workflow-features.json`; templates `features-stock-daily.json`,
`features-stock-option-trades.json`). `daily` -> source `stock-daily-features` stream
`stock_daily_features`: volume/liquidity (22-bar) and market-relative (1/5/22-bar, 66-bar
beta/corr vs SPY) features, same-day. `trades` -> source `stock-option-trade-features` stream
`stock_option_trade_features`: option-trade features, strict-prior (the row dated t holds t-1's
trades), DTE 30-45 window only. Attach both as `families.keyed` with `strict_prior: false`.

```bash
# once: the benchmark (the archive's SPY ends 2025-12-12; Yahoo SPY matches it to 4e-8 on 2502 shared days)
python -m dskit.onboarding register-source benchmark-daily-bars --catalog-source benchmark-daily-bars --connector httpblobs --config @configs/source-benchmark-daily.json --activate --root <store>
python -m dskit.onboarding acquire --source benchmark-daily-bars --stream files --mode backfill --root <store>
# build + onboard both tables (the steps register-source and acquire their own output)
python -m dskit.pipeline workflow configs/workflow-features.json --args <overlay: store roots, tickers, bars.relpath, options.keep_values, targets> [--only daily|trades]
```

Trades streams the 4.4M-bar stream (`ObservationStreamRows`, `iter_stream`): about 2.5 min and
3.8 GB peak for 116 entities. A re-run needs a fresh work dir and a new source name or store.

Basis and limits. Option strikes are as traded, so the trades step rebuilds an as-traded close
(`AsTradedClose`: adjusted close times later split ratios) as the moneyness reference; spin-off
adjusters the vendor books as splits (GE, HON, FDX, CMCSA, DHR) leave moneyness approximate before
them. In the daily table `vl_log_volume` is a level shifted by ln(ratio) before a split (hindsight
adjustment): use `vl_log_dollar_volume` (invariant) where a level is needed across splits. Strict mode
drops bars labelled on a non-session day (e.g. Saturday 2024-06-01, 1,227 rows). The remaining null
share of `ot_atm_straddle_ratio` is sparsity (no in-band strike with both sides traded). Store roots in
the manifest are relative placeholders; supply real ones in an overlay. `source-benchmark-daily.json`
carries `period2` and `as_of` as configuration (change them to extend the pull).

### Weekly funded portfolio research (ADR-0276)

`ledger_studies.WeeklyOptionPortfolioStudy(params, bounded_inputs).run()` compares fixed methods across up to 17 names, all eligible strikes/expiries in the configured DTE band, weekly decisions and next-session NBBO proxies. It shares open-book capital, recurring deposits, ticker and lagged-correlation concentration caps. Full-domain terminal loss and debit reserves prohibit unbounded call exposure; quantities remain free within displayed side depth. Shared ledger marks/settlements audit account PnL. Output includes all decisions, refusals, books, contributions and flow-adjusted daily equity. The owner-authorized 2019 study uses $10,000 plus $1,000 every 14 days, with ten fixed variants; no protected data or promotion. American assignment and broker margin remain unmodeled. A method may declare `reserve_per_contract` (a USD floor per gross contract) and `short_notional_fraction` (a floor of that fraction of the sold legs' strike notional); both apply to the solver reserve rows, frozen books, fills and the ledger check, stand in for a margin floor on zero-loss parity books and default to 0. A method may also declare `shock` (`moves`, `loss_fraction`, `beta_lookback`): each move adds a joint solver row capping the selection's terminal loss net of premium, with every name shocked by its trailing beta on the equal-weight basket times the move, at `loss_fraction` of funding. Betas are 1.0 until `correlation_min_pairs` earlier returns exist, and each decision records its betas, limit and per-move losses. Optional `shock.scope` `filled_account` (ADR-0278 amendment, research-only) adds every open book, at its fee-adjusted fill credit and the day's close, to the same per-move budget at the signal (a held-only breach solves no batch), then at the next-session fill recomputes the open books plus the surviving fills before admission and declines every surviving new book on a breach (`shock_risk_limit`) or an unusable input (`shock_risk_input`); decisions record `shock` and `shock_admission`. It is conditional EOD backtest admission, not executable cross-symbol atomicity or broker protection. A method may instead declare `kelly` (ADR-0299; mutually exclusive with `shock`, `risk_charge`, `radius_scale`, `short_notional_fraction`; `rho` 0 and fractions 1): `fraction`, `n_tangents`, `core`, `wealth_floor`, `moves`, `beta_lookback`, `cash_buffer`, `gap`, `time_limit`. It maximizes a fractional-Kelly growth of the capital not already committed (funding less open reserves) with no sizing cap beyond the cash rule, which the solve takes at `1 - cash_buffer` of funding and the fill at the whole. Each scenario is one market move (the shock's terms on a finer grid, weighted by a Student t, df 4, on the basket's prior volatility over the week's mean DTE) or the quiet cell; its wealth is that capital plus every candidate's expected profit plus the move's profit against the no-move profit, centred so each book's probability-weighted deviation is zero; a name's own risk is charged at `gamma x (sum over its expiries of sqrt(d) x reserve)^2 / (2 x wealth)`, `d` each book's own variance of profit per reserve squared from its forecast outcomes. The document's solver gaps (all four declared) may be no looser than `gap`, its `time_limit` at least the method's with `timeout_policy` `return`, and a kelly method runs alone in its document. A report document for it must declare `"kelly_risk_input": "hold"` in its `actions`. A name with a nonfinite bar in the window is dropped for the week (recorded); a week it cannot size records `kelly_risk_input`.

CDF quote bridges accept optional same-day basis_factor on bars, requiring positive values and agreement with option quotes. This supports expiry settlement when no eligible option quote remains; absent or changed expiry-day basis still refuses. The 2019 study derives this metadata from only symbol/date/basis_factor projected on 2019 observations, independently of tradable-expiry eligibility.

The weekly study uses one profit solve per eligible decision. The current owner-authorized 2019 policy accepts an absolute gap of at most $50, disables relative-gap stopping, and requests a 900-second HiGHS limit with one worker/thread. Unresolved native timeouts record timeout_skipped, place no new orders, and continue deposits, settlements and later weeks. Generic solver errors still stop the run. Earlier count-minimizing results stay archived under their original identities.

Prescription bridge and funded option-portfolio amendments are canonical ADR-0278 after the wrap merge; their historical ADR-0276 references are preserved in earlier evidence. ADR-0276 now identifies the predictive strike-screen study.

Proposed staged MIO JSON interface: [plan and templates](docs/plans/README.md#8-mio-json-pipeline-design-2026-10-27). Externally selected ticker/DTE pairs, chronological packets and fixed variants; design only, runtime adapters pending.

Current data-use TDD: [open the chart and timeline](docs/decisioning/technical-design.html), backed by the [window registry, mathematics and exact run pins](docs/decisioning/technical-design.json). Open the self-contained HTML locally; GitHub displays its source. Future MIO uses the best model-zoo output; exact winner/pins and other undecided choices remain explicit.

### Executable MIO packets

[Technical design](docs/decisioning/technical-design.html) records the current
windows and exact runs. [Selection JSON](configs/mio-selection.json) pins the
best complete saved model-zoo output. [Development JSON](configs/mio-debug.json)
contains one already-exposed 2020 packet; its two pairs are debug fixtures.
The [2019 warm-up plan](configs/mio-warmup.json),
[registry import](configs/mio-warmup-import.json),
[input source](configs/source-mio-warmup-inputs.json),
[pinned admission](configs/mio-warmup-pins.json) and
[comparison](configs/mio-warmup-compare.json) bind the archived 1–60 DTE
support inventory. The complete supported cohort uses the existing per-decision
quote filters; missing forecast/context roles are recorded as exclusions. This
development packet has no predictive-performance gate.

The executable study is `pipeline.plan.params.study`: explicit sparse pairs,
source snapshot/file pins, predictive receipt, code/dependency pins and three
clocks. Copy that object into the [plan/run/compare templates](docs/plans/mio-json/).
The shared registry must already exist with the pinned UUID/domain. Initialize
once through `StudyProtocolControl` (`action: initialize`, explicit
`prior_exposure` and protected `end_before`). Controls also provide freeze,
same-identity retry, review, abandonment, retirement, append-only extension,
and `import_development` for one explicitly evidenced, already-exposed historical
development packet. That import preserves the existing schedule prefix and fresh
frontier. The outcome-blind `research_universe` admission receipt pins the full
archive-support inventory and existing quote filters; it cannot select by model
score or performance and is refused for fresh packets. Missing/reset registries
refuse; a new output directory never restores freshness.

Use `python -m dskit.pipeline run <rendered.json> --asof <date>` in WSL.
A completed cohort remains pending review. Fresh windows require separate
admission evidence and an explicit next-cohort freeze. Daily basis factors are
bounded date metadata;
option quotes are filtered to selected signal-date expiry bands.


ADR-0314 Amendment 1 adds `index_options.mio_greeks.MIODailyStockHedge`.
It reads one sealed saved MIO account, derives daily held-book Greeks, and
feeds `DailyStockHedge` with prior-session funding minus reserves. Inputs
supply complete raw stock execution/close bars, dividend payment events and
corporate-action coverage. Stock skips MIO and option-fill days. Frozen option
orders never change; incompatible funding refuses the replay. This synthetic
integration writes no files and establishes no economic improvement.


ADR-0314 Amendment 2 adds opt-in raw-stock replay of saved forward-hedged books.
Set MIODailyStockHedge raw_stock=true and quote_iv_field=implied_volatility for
the approved archive; keep iv_source=vendor. Each supplied stock bar includes
positive basis_factor, RAW execution_price and RAW close, with raw close times
factor equal to the pinned adjusted MIO close. The projector converts source open,
close and split-adjusted dividends by dividing by that factor. Existing forwards
remain in net delta; saved option orders, funds and reserves remain fixed.
Every held-leg signal-day quote must pass before the stock ledger runs.

Raw inputs require input_provenance SHA256 values named stock, dividends and
events; operational drivers verify those source payloads and the saved-run close
attestation before invoking the node. The output binds these publisher identities
and the exact supplied projection hash. Optional settlement_sessions is the
market calendar plus date-only settlement tail. The explicit stock policy
defer_unpaid_dividends=true accepts pay_date=null; actual ex-date entitlements
remain nonspendable receivables. Corporate events are symbol/date/kind rows under
coverage.corporate_actions and refuse exposed inventory, including stale targets.
No unsupported spinoff, split or delivery is silently ignored.

The four separately pinned quarters use ratio1, name/gross caps each USD10000,
fee USD0.005/share, half spread5bps, capital charge5% annually and T+2. Costs are
research assumptions. Stock outputs and paired owner reports are separate from
the forward-only MIO. Neither net-profit improvement nor downside reduction is
established by these synthetic checks; actual preflight may refuse the replay.


ADR-0314 Amendment 3: optional non_settlement_dates excludes bank-only holidays
from the T+2 count without removing trading sessions. For the approved 2019Q4
replay these dates are 2019-10-14 and 2019-11-11; other approved quarters use an
empty list. The Nth eligible date strictly after execution is the settlement
date. Insufficient eligible tails refuse actual trades. The raw adapter binds
this date-only input in its projection hash; legacy omitted/empty behavior agrees.

ADR-0314 Amendment 7: set raw_stock=true and explicit_availability=true to
withhold the symbol's entire close signal if a raw held quote is absent.
Present unusable held quotes refuse. The next open skips both sides for that
symbol. Other names use alphabetical funding and caps with no cash reservation
for skipped orders, so their fills can change. An unsupported-action row
without a factor can remain only if stock inventory, prior/current exposure
and a candidate trade are all absent. A nonzero unconvertible dividend refuses.
The summary records unavailable signals, prices and affected opens.

ADR-0314 Amendment 8 applies the held valuation NBBO rule in explicit
availability mode. Parity still uses strict executable quotes. An absent held
quote or zero vendor IV withholds the whole symbol signal. Present malformed
data refuses, including null, negative or nonfinite vendor IV.
