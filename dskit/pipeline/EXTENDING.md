# EXTENDING.md — dskit.pipeline

The extension points and the gotchas of the engine, moved out of
`CLAUDE.md`/`AGENTS.md` on 2026-10-10 so the orientation file stays one
screen. Read the section for the seam you touch; `README.md` says what the
package does and what ships, `CLAUDE.md` how to work in it.

## Extension points

- **Node kinds** — subclass `Node`, then `register_node_kind(name, cls)`
  at import, or reference `pkg.module:Class` directly (no registration;
  an import path can never be `owned`). Project-specific kinds belong in
  a child package (`children/README.md`), NEVER here — and the child is
  the WHOLE adapter unit (ADR-0032): `pipeline_<venue>` sibling packages
  are retired; do not reintroduce the pattern in code or prose.
- **Trainable kinds** — a `train`/`signal` role subclasses
  `TrainableNode` (ADR-0038), the only role a document may give
  `mode`/`artifact`. `run` and `validate_inputs` are TEMPLATE methods:
  implement `run_train`/`run_load` (both abstract) and the
  `validate_common_inputs`/`validate_train_inputs`/`validate_load_inputs`
  hooks; set `default_mode = "load"` for a kind that only ever loads and
  make `run_train` its refusal. `default_mode` is graded against
  `document.MODES` by `node_class_errors`, beside the `role` check — the
  grammar and the dispatch read ONE vocabulary. Never override either
  template method — the conformance bar checks both still resolve to the
  base. Resolving a
  pin is `Node.pinned_artifact` (node-level pin → declared param → wired
  port) plus `Node.pin_port_problems`; they sit on `Node`, not the
  trainable base, because `sb3-eval` (role `score`) needs them too.
- **Library packs** — `libs/<lib>.py`: name the library only inside a
  method (`run()` for node packs); expose a `NODE_KINDS` tuple +
  `register()` — `libs/mlflow.py` keeps `NODE_KINDS` empty and its
  `register()` claims a `SINK_KINDS` entry instead; ship abstract
  bases with a small hook (`build_module`, `build_model`, `apply`) so
  tier-3 code writes the domain, not the plumbing. The DECLARED kinds
  (`torch-train`/`torch-predict`, `transformers-fit`) go further: the
  document names the library class, `library_path_problems` /
  `import_library_class` (base.py) validate it at plan time. The
  PRETRAINED kinds (`transformers-encode`/`-classify`/`-forecast`,
  ADR-0083) never name a hub: they pin an acquired snapshot by manifest
  hash (`root`/`snapshot`/`stream`) and resolve it once per PIN per
  instance through the read seam's `verified_payload_dir`, imported at
  function depth like `scan_stream`; `build_model` / `build_tokenizer` /
  `vectors` / `column_names` / `context_length_of` / `forecast` are their
  hooks. `transformers-forecast` claims only the models whose forward
  takes `past_values` alone and returns `prediction_outputs` (PatchTST,
  PatchTSMixer) — a load-time probe refuses everything else BY NAME, and a
  Chronos- or TimesFM-shaped forecaster is a subclass supplying the hooks.
  Loads are `output_loading_info=True` + `use_safetensors=True`: a
  non-empty `missing_keys` refuses, unused weights are only logged.
- **Kronos** — `libs/kronos.py` is the non-Transformers-model counterpart:
  a clean source revision and two verified WORM snapshots produce frozen,
  causal session hidden states in one shared content-verified cache (ADR-0102).
- **Reading an acquired stream** — the `observations` kind
  (`libs/observations.py`, ADR-0077) fronts `dskit.onboarding`'s
  `scan_stream`: children subclass `ObservationRows`, narrow `_PARAMS` to
  the knobs their domain decides (`key_fields` is a fact about the stream,
  not a document knob), and override `project()` to turn the deduplicated
  rows into their record envelope. The scan is memoized per INSTANCE, so
  `fingerprint()` at resolve and `run()` at execute see one snapshot;
  `scan_stream` is imported inside the scan, never at module top. Two
  more seams (ADR-0187): the accessor hooks `keep_values()` / `admit()`
  forward the seam's own intake bounds (default `None`, no new
  semantics), and a subclass that sets `reuse_snapshot = True` shares ONE
  stamped, pre-projection snapshot per class across instances whose
  canonical params and store token (`dskit.onboarding.observations.
  stream_members`) agree — a walk-forward then parses a large stream once
  per process instead of once per fold. `project()` still runs per
  instance and MUST return fresh objects; the scan refuses a projection
  that hands the shared list itself downstream. The base never reuses.
- **CDF experiment preprocessing** (ADR-0341) — optional
  `CDFExperiment.prepared_cache` is an absolute directory shared by trial
  templates. It reuses float32 feature arrays and fit-only imputation medians
  across model settings. Inputs, row/band/feature/group order, preprocessing
  code, dependencies and bounds identify each entry; a POSIX file lock
  coordinates builders (WSL2/Linux/macOS). Every hit verifies content and schema and maps arrays read-only.
  Incomplete/corrupt entries refuse; this is cooperative-writer integrity,
  not authentication against a rewritten manifest. Register the cache and
  reserve its output/scratch peaks under storage policy before real trials.
  Executing module bytecode and loaded dependency versions distinguish workers
  surviving source/package replacement; custom private preprocessing overrides
  use the uncached path.
  Existing configs stay opt-out. Changes to pinned source still require
  refreshed, approved provenance; cache hits do not bypass those checks.
- **Metrics** — `register_metric` (`metrics.py`); `logloss`/`brier` ship.
- **Distribution forecasts** (ADR-0168) — a forecast is a SAMPLE SET per
  row (`samples`), scored in the document's reference units by
  `distribution_scores.ScoreDistributions`. A new model rung subclasses
  `distribution_models.EmpiricalLocationScale` (a `FittedTransform`) and
  overrides `relative_scale`; never change `scale_field` between rungs,
  or they stop sharing outcomes. A FITTED-scale rung subclasses
  `ScaleModelLocationScale` instead (ADR-0181: `fit_scale`/`predict_scale`
  in log space) — it standardizes the shape by the PREDICTED scale, which
  overriding `relative_scale` alone would not, double-counting spread.
- **Admitting an uncertainty artifact at a decision** —
  `uncertainty_intake.py` (ADR-0165). The producing modules
  (`false_signal`, `mean_interval`, `outcome_interval`) say what a number
  IS; this one says whether it may be USED at the decision in front of
  you. `AttestedUncertainty` binds one artifact CLASS to one estimand, so
  "mean confidence" and "realized outcome" are different TYPES rather than
  different strings, and a consumer states what it needs by naming a
  class. `problems`/`admit` are templates `__init_subclass__` refuses to
  let a member override; five screens, one per `REFUSAL_REASONS` code.
  **The rule is `admission_problems`/`admit_uncertainty`, module
  FUNCTIONS, not the same-named methods** — a method resolves through the
  envelope's own class, which is the thing under suspicion, so a consumer
  sizing capital calls the function. It answers from the REGISTRY: which
  registered intakes have `expected` in their real `__mro__` (never
  `issubclass`, which `ABCMeta.register` forges), whether this envelope IS
  one of them by identity, and then re-reads the artifact and attestation
  from the instance at every call so a post-construction swap is caught.
  `ProbabilityUpperBound` is the family a genuine bound would join and **no
  registered intake answers it**; that, not the subclass hook, is what
  refuses every artifact. `CLOSED_FAMILIES` + `_FINAL_METHODS` remain as
  accident-and-drift protection and are **not a boundary** — three review
  rounds found a subclass, `ABCMeta.register`, a hook-widening subclass, a
  reattaching metaclass and a mutated `_artifact`, and sealing closed none
  of the structural ones. The module MEASURES NOTHING and is NOT a root of trust:
  `CoverageEvidence` records what a producer attests, the floor it is
  compared against (`DecisionDemand.min_measured_coverage`) is the
  consumer's with no default, and the `unknown_producer` screen narrows
  "any object of the right shape" to "one whose attestation and self-report
  agree on a producer this package has registered" — real narrowing, not
  provenance. An admitted artifact is not evidence that a calibrated
  estimator produced it (ADR-0122's Correction: a Python check cannot be a
  root of trust).
- **Uncertainty sets** — `register_uncertainty_set`
  (`uncertainty_set.py`); `probability`/`mean`/`outcome` ship. Subclass
  `BudgetedUncertaintySet` and supply three declaration hooks
  (`worst_case_sense`, `component_bounds`, `coefficient_domain`); the four
  templates (`worst_case`, `protection`, `counterpart`, `realizations`) are
  final and `__init_subclass__` refuses a subclass that replaces one. Nominal
  values, BOTH deviation halves and the budget are arguments with no defaults,
  and a half the geometry can never read must be passed as zero. The budget is
  tuned by rolling validation — no interval identifies it. `realizations()`
  weights are a uniform CONVENTION over the points emitted, never an estimated
  measure; `worst_case`/`counterpart` are the exact doorway.
- **Corrections** — `register_correction` (`stats.py`);
  `bh`/`bonferroni`/`none`/`weighted-bh` ship. `needs_weights` metadata
  gates the stat_test `weights` input port (plan-time mirror in
  `planner.py`; the stage-list grammar refuses weighted corrections).
  The STATISTIC itself (`METHODS`: plain | studentized) is a closed
  tuple by owned-kind doctrine — never registrable.
- **False-signal probability** — `register_false_signal_estimator`
  (`false_signal.py`, ADR-0152); `grenander-local-fdr` ships. The
  registry holds CLASSES, not functions: a family is a
  `FalseSignalEstimator` subclass supplying `fit` /
  `null_proportion` / `density`, and `estimate` is a TEMPLATE
  `__init_subclass__` REFUSES to let a member override — not a
  documented convention, a class-definition-time error. `density`
  MUST be non-increasing in `p`, so the template SCREENS every
  evaluated point and refuses a member that rises.
  `independent_units` is required and never defaulted: signals
  fitted on overlapping time are not independent, and a limit at the
  signal count is anti-conservative. `min_family` refuses a family
  too small to be a family. The consumer contract
  (`pi_hat <= pi_widened`, both in `[0, 1]`, all three maps
  read-only) lives on `FalseSignalEstimate.__post_init__` and its
  refusal names the ESTIMATOR, not the field.
  **`pi_widened` is NOT a confidence bound** — measured coverage of
  the true local fdr is 0.53–0.82 against a 0.95 nominal, because
  both widened inputs price only binomial error and the Grenander
  density's error is unpriced and dominates. Read the module
  docstring's table before feeding it to anything that calls itself
  a chance constraint. Nothing is wired: no node kind reads it yet.
- **No-information / h*** — `no_information_test` /
  `max_informative_horizon` (`stats.py`, ADR-0057). One time-ordered
  `(y, ŷ)` series vs a mean; Newey–West `lags` is overlap in **steps**.
  Not a `stat_test` `method`. A panel is the caller's to collapse or
  test per unit. `clark_west_series` can feed `cluster_bootstrap_t`
  when the independence unit is a cluster. `newey_west_mean` and
  `across_fold_t` share ONE no-variance rule (`stats.NO_VARIANCE_RTOL`,
  relative to the largest magnitude): a float-noise-constant series has
  `t` None, never ~1e16. Do not restate that tolerance in a caller.
  `NeweyWestInterval` inherits it: a float-noise-constant sample is refused
  ("no spread") like an exactly constant one, never bracketed a few ulps wide.
- **Mean intervals under dependence** — `mean_interval.py`. The doorway
  is `MeanIntervalEstimator`; `interval` is a TEMPLATE method a member
  never overrides — `__init_subclass__` refuses the class at definition
  time, the `production/leg.py` idiom — and a member supplies
  `result_class` / `independent_units` / `mean_and_se` / `bounds`.
  `ClusterBootstrapInterval` and `NeweyWestInterval` ship;
  `register_mean_interval_estimator` / `MEAN_INTERVAL_ESTIMATORS` /
  `mean_interval_estimator` mirror `register_correction` but hold
  CLASSES, and spell the subject out because a bare `estimator` already
  means a dotted path to an ML model in `libs/sklearn.py`. Three rules
  bite. The DEPENDENCE IS NEVER DEFAULTED: `MeanEvidence` refuses to
  construct without `units` (per-observation independence-unit labels,
  held to `records.cluster_ok`) or `overlap_steps` (the
  `newey_west_mean` `lags` idiom), because the only available default —
  independence — is the answer that is too narrow, which is the whole
  defect the module exists to stop. **THE LEVEL IS NOT A CONFIDENCE
  LEVEL UNLESS A MEMBER EARNED IT** (ADR-0151, corrected 2026-09-17):
  `result_class` is abstract with no default, and a member returns
  `ConfidenceInterval` only if MEASURED to deliver its nominal level —
  `ClusterBootstrapInterval` over genuine independence units did
  (94.6–96.3%), `NeweyWestInterval` did not (86.9–91.1% at a nominal
  95%, flat in n, ~81% on an AR(1) at `dm_lags`) and returns
  `WidenedInterval`. Do not "fix" that by discounting the block count:
  the shortfall is dominated by `newey_west_mean`'s Bartlett kernel
  attenuating the SE to ~0.82 of the truth, which no df correction
  repairs. The claim is pinned by a `slow`-marked Monte Carlo in
  `tests/pipeline/test_mean_interval.py`. And it is FAIL-CLOSED: an
  unclaimable bound RAISES, where `stats.cluster_bootstrap_t` returns
  `None`. That divergence is deliberate — a `None` beside a p-value is
  descriptive, a `None` reaching a robust constraint reads as "no
  uncertainty". The arithmetic is NOT re-derived here: every replicate
  is `stats.cluster_bootstrap_t`'s and every long-run variance is
  `stats.newey_west_mean`'s. The one thing added is the HAC bracket
  that never existed, and its Student-t critical value takes df from the
  INDEPENDENT-UNIT count, never `n - 1`. `stats.student_t_sf` was made
  public for that inversion, remains the only Student tail, and enforces
  its own `df > 0` precondition.
- **Realized-outcome uncertainty** — `outcome_interval.py` (ADR-0155) is a
  plain value API, not a node kind. `BlockResiduals` REFUSES to exist
  without explicit block labels: the dependence statement is an argument
  and never a default, because the only available default is the
  too-narrow answer. It is `attempts.py`'s session doctrine in argument
  form, so `utc_day`'s integer day index is an accepted block id where
  `records.cluster_ok` would take only a string — a deliberate, documented
  widening, not a second opinion. `OutcomeCalibrator.calibrate` and
  `.scenarios` are FINAL (`__init_subclass__` raises); a member supplies
  `achievable_level` / `offsets` / `draw_blocks` and the templates SCREEN
  each answer (a level below the requested coverage, a missing component,
  an inverted or non-finite bound, an unknown block, a short draw). The
  conformal correction counts BLOCKS, not rows, and RAISES when the
  coverage is unachievable rather than clamping. Scenarios are COPIED
  rows of whole blocks, so the joint cross-component vector survives by
  construction. Coverage is claimed as APPROXIMATE under weak dependence
  and is measured by `@pytest.mark.slow` tests, never asserted in prose.
  `MAX_SCENARIOS` mirrors `libs/pyomo.HARD_N_SCENARIOS_CEILING` (tier 1
  cannot import tier 2) and the two are pinned to agree.
- **Split policies** — `register_split_policy` (`split_policy.py`);
  `record` / `event-open` / `event-close` ship. An event policy needs a
  data node implementing `event_bounds()`, and the driver refuses when
  none supplies it — never a silent fall-back to `record`.
- **Stage-list seams** — `register_transform_kind`,
  `register_optimizer_kind` (empty by design), `register_sink_kind`,
  `BackendRegistry` (zero venues ship — the mechanism is the product).
- **Fitted transforms** — subclass `FittedTransform` (`fitted.py`) and
  implement `fit(rows, params) -> state` + `apply_state(state, rows,
  params) -> rows`. The base owns the rest: the `fit_split` selection,
  the JSON sidecar, the restore under `mode="load"`, the purity screen,
  and the metrics. It is `TrainableNode`'s subclass, so `mode` is never
  yours to handle. Two rules bite: `apply_state` must be PURE and
  ROW-INDEPENDENT (the screen re-applies it to one row alone), and the
  `rows` port carries EVERY input row — `fit_split` says what was
  LEARNED from, never what is emitted. Override `state_problems(state)`
  when a knob DESCRIBES the state rather than sitting beside it (the
  scaler's `features` does): under `mode="load"` a document may restate
  what a state is and never misdescribe it, and a knob `apply_state`
  never reads is where train/serve skew hides. Override
  `sidecar_problems(payload)` (ADR-0160) when a restore must be refused on
  a fact the base does not own: the base compares `fit_split` only when the
  DOCUMENT declared one, and ADR-0040 lets a load omit it, so a member whose
  state is meaningful from exactly one split has nowhere else to say so. It
  is asked UNCONDITIONALLY in `_sidecar` and defaults to `[]` — every
  pre-ADR-0160 member keeps that default, pinned in `test_fitted.py` and
  `test_selector.py` on their existing fixtures. Override
  `row_problems(rows)` for the member's own INPUT shape: it is asked on
  both doorways — this node's stream and the second stream an
  `apply-transform` wires its carrier to — so the sibling half cannot
  validate clean and die inside `apply_state`. A knob `validate_params`
  can judge belongs THERE and not in `state_problems`: the scaler's
  duplicate `features` used to fit and write a sidecar, then have the
  same document refuse its own artifact on the load-mode rerun. The
  screen's comparison is nan-equal (`_same`), so a member may mark an
  absence the way the rest of the repo does. The family's BASE knobs are
  UNSEARCHABLE (`planner.unsearchable_space_why`, ADR-0044): a trial
  override is never plan-checked, so a space addressing `fit_split`
  would fit on the split its objective scores. A member's own knob is
  searchable — that is owner flow 2. `fit_split` must name a split the document
  actually CARVES, not merely one in the vocabulary — `fit_split: "cal"`
  under a splits section with no cal band refuses at plan, where it used
  to reach run and refuse naming the ROWS. And the fit rows arrive in
  `order_field` order only so far as they can: a DECLARED `order_field` a
  fit row cannot answer refuses by name, while a merely defaulted one
  under a cluster-keyed cut (which reads no instant at all) leaves them
  in the stream's order.
- **Feature selectors** — subclass `FeatureSelector` (`fitted.py`,
  ADR-0042) and implement ONE hook, `surviving_features(rows, params) ->
  names`. `fit`/`apply_state` are the BASE's and are already written: the
  state is `{candidates, features}`, the projection drops only the
  REJECTED candidates (a row stripped to its features could neither be
  trained on nor cut), and survivors are canonicalized to the order the
  document DECLARED — return them in any order you like. The extra
  `features` output exists because the surviving list cannot be written
  into a document; the model below reads `"$select.features"`. Need more
  than rows (importance off a fitted net)? Declare the port in
  `validate_train_inputs` and read it with `wired(port)` — the hook's
  signature is the family's and does not change. Two packs ship members:
  `sklearn-select` (any selector by import path — `get_support` is the
  whole requirement) and `torch-importance` (input-gradient sensitivity
  over a wired `signal`). The family's other sklearn member,
  `sklearn-segment` (ADR-0160), is NOT a selector: it is a plain
  `FittedTransform` whose catalog is deliberately CLOSED
  (`kmeans`/`minibatch_kmeans`/`birch`) because it persists EXTRACTED
  centers and labels as JSON instead of a pickled model, and only those
  three are known to expose them. It carries no
  `serving_load_audited` licence — ADR-0160 adds no production authority —
  so `serving_effect` answers `forbidden`. ADR-0044 made a member's own knobs searchable,
  so owner flow 2 (a space over `select.n` / `select.selector`) plans
  and runs; the family's three leakage knobs still refuse.
- **Fold execution** — `BoundedFoldRunner` (`folds.py`, ADR-0093). Subclass
  it and override `spawn(index, argv, cwd, env)` to change how ONE fold runs
  — never the pooling; the override runs on a pool thread and must be
  thread-safe. The cap is the caller's (`memory_limit_bytes`, no default
  here, never divided); the width is the environment's (`env_var`, unset =
  1, empty refused, an explicit `workers` wins, never a document's).
  `measure_one` reads the peak in a fresh measuring interpreter whose one
  child is the fold, so any stage may call it, in any order; an override
  must run its fold through the default `spawn` or there is no reading.
- **Model benchmarks** — `benchmarks.py` is a protocol over ordinary
  candidate documents, never an estimator registry (ADR-0097). Candidate JSON
  owns representation, leakage-safe feature policy, inner HPO, seeds, and
  compute class. `BenchmarkPlan` must remain read-only and reject duplicate
  identities, contract drift, and generic search nodes under walk-forward;
  `BenchmarkApproval` must bind the exact reviewed inventory hash before
  `BenchmarkRun`, the only zoo-executing stage (`DocumentWalkRun`, ADR-0185,
  runs ONE walk a prior stage materialized through `BenchmarkRun._execute` —
  never a second execution path); `BenchmarkCompare` reads
  paired outer folds and never promotes a winner. Disabled candidates name a
  prerequisite and do not count as attempts. `BenchmarkSelect` (ADR-0106)
  joins several completed zoos' pinned `compare.json` artifacts and names one
  winner by a config-declared `decision_metric` + `select` direction; it
  reads only the emitted `ranking` rows, refuses incomplete sources, and
  never promotes. Until walk-forward records a
  portable resource contract, call `compute_rank` declared—not measured.
- **Generic search values** — `CandidateInventory`, `TrialLedger`, and
  `OneStandardErrorSelector` (`kinds_search.py`) are plain values, not
  nodes. Reuse canonical grid ordering; callers own the eager
  `max_candidates` cap, evidence fields, SE units, and simplicity.
  `TrialLedger` binds an exact `CandidateInventory` value; standard
  errors are nonnegative at admission (negative zero canonicalizes to
  0.0); a rejected ledger row must leave no consumed member behind
  (ADR-0113). Its concurrency contract is public, not incidental — the
  class docstring is the source of truth (thread-safe/process-local,
  reserve→freeze→commit atomicity, duplicate-admission and
  interruption/retry behavior); every clause there has a test in
  `TestTrialLedgerConcurrencyContract`. `SelectionRecord` has no public
  constructor — `SelectionRecord(...)` always raises; only
  `OneStandardErrorSelector.select()` builds one, via the internal
  `_build`/`_seal` factory that validates the exact nine-field schema
  and cross-checks both digests against the real ledger (never a
  caller-supplied string). Simplicity keys are ordered by
  `_ordering_key`'s canonical tagged total order (numbers < strings <
  tuples, recursively) — never raw Python `<` — so two keys of
  different types are always comparable and never silently tied.
- **Multi-head estimator bundles** — `write_bundle`/`load_bundle`/
  `EstimatorBundle` (`libs/sklearn.py`, ADR-0114 Phase 2) generalize
  `SklearnFit`'s single-estimator `sklearn-joblib-v1` artifact to an
  ORDERED, caller-NAMED mapping of many fitted estimators ("heads") in
  one joblib file plus one JSON manifest — a plain value API, not a
  node kind, so a caller that already fitted N estimators (one per
  final-model lead, say) persists and reloads them together without a
  document round-trip. The digest is the single-estimator artifact's own
  S2-A rule widened to the whole manifest (joblib bytes + every
  schema-bearing field — `sha256`/`library_versions` excluded, the same
  provenance-never-identity split `_UNHASHED_SIDECAR_FIELDS` already
  makes); load additionally REPLAYS the manifest's own deterministic
  `predict_fixture` through the restored heads and refuses on a
  `predict_checksum` mismatch, catching a restored head that does not
  reproduce write-time beliefs even when the on-disk bytes verified
  clean (a hostile or corrupted in-memory deserialize, not a file edit).
  A head name is a plain identifier (`_HEAD_NAME_RE`) so it can never be
  used to escape the bundle's own directory. `node.atomic_write` (moved
  here from `kinds_table.py`, which now imports it — one owner, per
  CLAUDE.md's duplication rule) is what makes the joblib write itself
  atomic; `SklearnFit`'s own single-estimator `joblib.dump` stays
  unchanged (out of this ADR's named scope). `driver._atomic_write_text`
  remains a separate, deliberately inlined text-writing copy — not an
  import-graph barrier (`driver.py` already imports from `node.py`),
  just outside this ADR's authorized file list and serving an unrelated
  purpose (one JSON node record, not a multi-file bundle).
- **Run attestation** — `RunAttestation` (`driver.py`, ADR-0119) is a
  read-only, fail-closed reader over an already-recorded run dir:
  `completed()`, `node_completed(key)`, `binds_document_identity(hash)`,
  `node_output_for_document(key, hash)`. Every method returns `False` on
  anything missing or malformed — it never raises, so "cannot read this
  run" never looks different from "this run did not happen".
  `binds_document_identity` does not trust `resolved.json`'s stored
  `document_hash` alone: it also rebuilds a `PipelineDocument` from
  `config.json` via `from_obj` and recomputes `.hash` independently, and
  both must agree. **A caller MUST NOT AND `completed()` +
  `node_completed()` + `binds_document_identity()` together as a stand-in
  for the composed guarantee** — a skeptic review (2026-09-10) proved that
  naive composition forgeable: a genuine `config.json`/`resolved.json`
  pair for document A, dropped wholesale into a genuinely-completed run
  of a DIFFERENT document B, satisfies all three (each reads the
  directory in isolation) while every node record inside is entirely B's
  evidence. `node_output_for_document(key, document_hash)` is the actual
  atomic composed check: it additionally requires `key`'s own record to
  carry `document_hash` — a field `_write_node_records` now stamps on
  every record from the SAME `document.hash` value `resolved.json` was
  built from, at the moment the node actually ran, never re-derived from
  `resolved.json`/`config.json` (which is exactly what the forgery
  substitutes). **Residual, disclosed gap:** nothing hash-chains
  `nodes/*.json` records to one another or to `resolved.json`, so an
  attacker who directly hand-edits a node record's `document_hash` field
  (rather than substituting `config.json`/`resolved.json` around a
  genuine record) is undetectable by any method here — closing THAT needs
  a write-time chain or signature over the node records themselves, out
  of this fix's scope. `content_identity(run_dir, manifests)` is the
  sibling module-level function (one pure rule, no state of its own): it
  resolves every named manifest through `resolve_json_artifact` and
  hashes the DECODED CONTENT, sorted by name — never the manifests' own
  paths or digests — so it changes when the underlying data changes even
  if a path does not, and a manifest whose digest does not match its file
  raises before it can enter the combined identity.
- **Attested values and row-set identity** (ADR-0166) —
  `RunAttestation.attested_output(key, output, document_hash)` answers WHAT
  a completed, document-bound node recorded for one output, and returns
  `None` unless `carry.json` carries an equal value under the same node and
  name. It composes evidence the driver already writes; it does not
  authenticate it, and the ADR-0119 residual gap above is unchanged.
  `row_set_identity(rows)` is the module-level, order-INDEPENDENT sha256
  over one materialized row set's own content — reach for it, not
  `CandidateInventory.digest` or `observations.stream_digest`, whenever
  re-materializing the same rows in another order must identify as the same
  rows. Both are additive and wired into no generic node. All of this is
  read-only and additive to `run_document`'s own lifecycle (the one
  write-side change is the new `document_hash` field on each node record).
  No GENERIC node consumes it; the one consumer is the child adapter
  `intraday_equities.final_model.FinalRefit`, which composes
  `attested_output` and `row_set_identity` under ADR-0166. (The earlier
  wording here — "none of it is wired into any node ... separate,
  unauthorized work" — was written in the same commit that did the wiring
  and was false on arrival.)
- **One name per shared vocabulary.** `node.class_ref(cls)` is the
  `module:QualName` an artifact sidecar RECORDS and load mode compares —
  three modules used to write that f-string out, and a divergence there
  orphans stored artifacts rather than returning a wrong number.
  `split_policy.SPLIT_NAMES` is the split vocabulary (`document.py`
  re-exports it as the document's), because the score nodes, the sb3
  pack and the straddle report all ask it and `cal` was added to it once
  already. `records.number_ok` is "a non-bool int or a finite float" —
  `price_ok`/`lead_frac_ok` narrow it, the numpy pack lifts cells and
  order keys by it, and `fitted.py` reads instants and features by it; a
  private copy is how one record lifts on one side of a wire and is
  refused on the other. `planner._carved_splits(document)` is which
  split names a document's cuts actually PRODUCE (`cal` only where a
  band is declared), asked by the `score` reader and the
  `fitted_transform` fitter alike.
- **Conformance** — point `conformance_suite(registry=, probes=,
  expected_roles=)` at any pack; probes are behavioural, not optional
  (`require_probes=False` is a written-down decision).

## Static optimization formulation

Use this template to describe one parameterized optimization problem before
choosing an implementation. Fix the supplied inputs, including any initial
state, to get one instance. Time- or scenario-indexed decisions can belong
to that instance. Describe how to run successive instances separately.

### 1. Purpose

State what one solve chooses, what is supplied, and what a solution means.

### 2. Sets and indices

Give each set's members, range or membership rule. Name each index and
its set. Specify admissible tuples for sparse relationships and list
subscripts in order. Two indices can range over the same set.

### 3. Given quantities

For each supplied quantity, give its symbol, index order, meaning, units
and value domain. Include any inherited state that is fixed for this solve.
Use `1` for dimensionless quantities and state the instance values separately
from the domain.

### 4. Decision variables

For each quantity the solver chooses, give its symbol, index order, meaning,
units, domain and bounds. Use real, integer or binary domains and make
decision-dependent restrictions explicit in the constraints. An auxiliary
unknown is a decision and needs its own linking constraints.

### 5. Derived expressions

Define each abbreviation with its units, index order and a formula in
terms of given quantities, decisions and other abbreviations. Keep these
dependencies acyclic. State which indices are bound by sums or other local
operations. An empty index list denotes a scalar.

### 6. Objective

State whether to minimize or maximize, what the value measures and its
units. Give one scalar expression and bind each index that it uses.

### 7. Constraints

State each admissibility condition with its two sides, relation, quantified
indices and interpretation. Specify when a feasible solution exists and
whether an optimum is attained before reporting an optimum. Use a membership
relation when several quantities must belong to a set together.

### Worked facility example

The [facility declaration](../../examples/pipeline/formulation-facilities.json)
opens facilities A and B with binary decisions $y_i$ and chooses nonnegative
outputs $x_i$ in kg. Each capacity constraint is $x_i \le u_i y_i$, and
$x_A + x_B = 3.5$ meets demand. Capacities are $(4, 3)$ kg, fixed opening
charges are $(1, 4)$ credits, and variable costs are $(2, 1)$ credits/kg.

```math
\min \sum_{i \in \lbrace A, B \rbrace} (f_i y_i + c_i x_i)
```

With neither facility open or only B open, supply falls short of demand.
A alone supplies 3.5 kg for 8 credits. With both active, use B up to its
3 kg capacity and supply the remaining 0.5 kg from A, for 9 credits.
A alone attains the minimum.

### Validate the declaration

From the checkout root, run the validator on the worked example.

```bash
python -m dskit.pipeline.formulation examples/pipeline/formulation-facilities.json
```

The standalone JSON has an integer `schema_version` of `1` and the seven
sections above. Each expression has `text`, `refs` and `over`. List declared
symbol IDs in `refs` and locally bound index IDs in `over`. `axes` declares
the free indices of a quantity and `forall` declares the indices of a row.
Local binders cannot shadow either. A decision's additional bound can be
a finite number, `null` or an expression depending only on fixed quantities.

Call `dskit.pipeline.formulation.validate_formulation(obj)` on decoded JSON.
It returns `None` or raises `ConfigError` with field locations. Read
[ADR-0329](../../docs/architecture/decision-log.md#adr-0329--declare-and-validate-one-static-mixed-integer-optimization-formulation-accepted-2026-11-27)
for the exact keys and vocabularies. The validator checks those declarations,
references and scopes. Formula text stays opaque. A mathematical review
checks the formulas, units, feasibility and attainment.

### Version 2: a declared update chain

`schema_version: 2` adds a clock, carried state, kernels, boundary files, ordered
updates and an algebra tree (`{num}`, `{ref, at, when}`, `{op, args}`, `{sum, over}`,
and so on). One file then generates both the LaTeX fragments and the Julia:

```bash
python -m dskit.pipeline.formulation_build write examples/pipeline/formulation-chain-tiny.json --tex DIR --julia DIR
python -m dskit.pipeline.formulation_build check examples/pipeline/formulation-chain-tiny.json --tex DIR --julia DIR
```

`check` names every file that differs by a byte. The neutral
[example](../../examples/pipeline/formulation-chain-tiny.json) shows every section.
Read ADR-0329 amendment 1 and ADR-0334 for the rules. A version 1 file validates
as before.

## Julia programs in child projects

A child can put its optimization model in JuMP and expose it as an ordinary
pipeline node. Keep the model, its Python adapter and the run document in the
child. The adapter prepares data and checks the reply. The Julia worker owns
model state and runs the solver.

### 1. Pin the environment

Use WSL2 with Julia `1.13.4` for the worker pinned here. Install the child and
DSKit in an isolated WSL2 Python environment, with DSKit installed editable from the
chosen source checkout. A source checkout supplies the worker's committed
[Project.toml](../../julia/DskitJuMP/Project.toml) and
[Manifest.toml](../../julia/DskitJuMP/Manifest.toml). Pin the DSKit revision
alongside the child revision.

Instantiate once from those pins before starting a worker. Run the following
under your storage and RAM guard, budgeting the writable Julia depot, caches
and temporary files. Set `DSKIT_CHECKOUT` to the pinned DSKit source directory.

```bash
julia --startup-file=no --project="$DSKIT_CHECKOUT/julia/DskitJuMP" \
    -e 'using Pkg; Pkg.instantiate()'
```

Keep the frozen source and environment pins intact. Resolve changes in a new
environment and start a new worker for the revised code or packages. For a
wheel deployment, include the child's `worker.jl` as package data and deploy
a pinned Julia `Project.toml` and `Manifest.toml` with `DskitJuMP` and `JuMP`
available to the entry script. Set `worker_command` to the Julia executable,
`--startup-file=no`, `--project=<absolute project path>` and the absolute
path to `worker.jl`. `JuliaWorker.default_command()` finds the in-tree
project and is the source-checkout recipe.

### 2. Define the child worker

Put this in `yourproject/worker.jl`. The example chooses at most one row and
maximizes its value. The immutable `Program` descriptor declares the schema
and group names. Typed data and mutable JuMP references belong to each model.
The nine qualified methods are the required hooks. The final two hooks
enable in-place objective edits.

```julia
import DskitJuMP as D
using JuMP

struct ChildPick <: D.Program end

const PICK_SCHEMA = D.Schema(
    [D.FieldSpec("ids", "string", ["item"]),
     D.FieldSpec("value", "float64", ["item"])],
    ["item" => "ids"],
)

D.program_name(::ChildPick) = "yourproject_pick"
D.schema(::ChildPick) = PICK_SCHEMA
D.variable_groups(::ChildPick) = [D.GroupSpec("pick", ["item"], "binary")]

function D.typed_data(::ChildPick, columns::D.Columns)
    return (ids = D.column(columns, "ids", String).values,
            value = D.column(columns, "value", Float64).values)
end

function D.typed_params(::ChildPick, raw::Dict{String,Any}, attached::Vector{String})
    isempty(raw) || throw(D.Refusal("bad_request", "yourproject_pick takes no program params"))
    return nothing
end

function D.build!(model, ::ChildPick, setup::D.Setup)
    values = setup.data.value
    x = @variable(model, [1:length(values)], Bin)
    count = AffExpr(0.0)
    score = AffExpr(0.0)
    for i in eachindex(x)
        add_to_expression!(count, 1.0, x[i])
        add_to_expression!(score, values[i], x[i])
    end
    cap = @constraint(model, count <= 1)
    @objective(model, Max, score)
    return (x = x, cap = cap)
end

D.variables(::ChildPick, state) = Any[state.x]
D.constraint_groups(::ChildPick, state, setup) = ["cap" => [state.cap]]

function D.solution(::ChildPick, state, setup, at)
    picked = isnothing(at) ? nothing :
             [setup.data.ids[i] for i in eachindex(state.x) if at(state.x[i]) > 0.5]
    return Dict("picked" => picked)
end

D.has_update(::ChildPick) = true

function D.update!(model, ::ChildPick, state, old::D.Setup, new::D.Setup)
    for i in eachindex(state.x)
        if old.data.value[i] != new.data.value[i]
            set_objective_coefficient(model, state.x[i], new.data.value[i])
        end
    end
    return nothing
end

D.register_program!(ChildPick())
D.serve()
```

`item` gets its stable labels from `ids`; group `pick` addresses variables
by those labels. `solution` distinguishes a feasible empty selection (`[]`)
from the absence of a feasible point (`null`). Register the program once at
startup and leave stdout for protocol replies. Restart the worker to change
its registrations. The
[program contract](../../julia/DskitJuMP/src/program.jl) defines group shapes,
optional components and `direct_mode` for models that need solver bridges. A program
whose params are an exact set declares `param_names` and calls `exact_params` from
`typed_params`; one with a guard on the exact recompute of its outcome adds a
`check_outcome` method (the default accepts).

### 3. Connect the Python node and JSON document

Add the following to `yourproject/nodes.py`.

```python
from pathlib import Path

from dskit.pipeline.libs.jump import (
    OPTIMAL_TERMINATION, JuliaWorker, JumpSolve, WorkerRefusal,
)


class ChildPick(JumpSolve):
    role = "transform"
    outputs = ("picked",)
    program = "yourproject_pick"
    worker_command = [
        *JuliaWorker.default_command()[:-2],
        str(Path(__file__).resolve().with_name("worker.jl")),
    ]

    def payload(self, inputs, params):
        rows = inputs["records"]
        return {"ids": [row["id"] for row in rows],
                "value": [row["value"] for row in rows]}

    def extract(self, solution):
        record = self.solve_record
        if record.termination != OPTIMAL_TERMINATION or record.status != "FEASIBLE_POINT":
            raise WorkerRefusal(self.program, "termination", "optimal feasible point required")
        return {"picked": solution["picked"]}
```

Add `"yourproject-pick": ChildPick` to the existing `NODE_KINDS` mapping.
Importing `yourproject` registers that mapping. The `worker_command` keeps
the default executable, startup flag and project, then replaces `-e` and
its expression with the child script. The class imports and plans without
starting Julia.

`solver` and `solver_options` are inherited JSON knobs for the optimizer.
For additional program knobs, extend `_PARAMS` on the subclass by appending
to `JumpSolve._PARAMS`. Extend `validate_params` using `super()` for the
inherited rules. Have Julia `typed_params` validate the same wire object and
construct typed values, then read `setup.params` in `build!` and apply any
supported numeric edits in `update!`. See the
[budgeted selection program](../../julia/DskitJuMP/src/programs/budgeted_select.jl)
for a typed budget and row updates.

Save this as `configs/run-pick.json` in the child.

```json
{
  "name": "yourproject-pick-run",
  "notes": "Synthetic one-record selection example.",
  "pipeline": {
    "sample": {"uses": "yourproject-sample"},
    "pick": {
      "uses": "yourproject-pick",
      "inputs": {"records": "$sample.records"},
      "params": {"solver": "HiGHS", "solver_options": {"threads": 1}}
    }
  },
  "outputs": {"run_root": "/absolute/registered/run/path"}
}
```

### 4. Plan, run and verify

Choose an output location outside the checkout, plan and register it in the
storage catalog, then replace the `outputs.run_root` placeholder with the
returned absolute path. From the child root, plan the document first. Obtain
storage and RAM admission for the run and its output, cache and scratch peaks
before executing it. For larger inputs that cross the Arrow threshold, point
the adapter's `scratch_root` at the admitted scratch directory and install
PyArrow in its Python environment.

```bash
python -m dskit.pipeline plan configs/run-pick.json --adapter yourproject
python -m dskit.pipeline run configs/run-pick.json --asof 2026-01-01 --adapter yourproject
```

The skeleton values are `10.0`, `11.5` and `9.75`, so the unique optimum
picks `sample-0002` with objective `11.5`. The run's `carry.json` should
contain `"pick": {"picked": ["sample-0002"]}`. A plan checks the node wiring.
Call `node.describe()` on a `ChildPick` instance to check the worker's
registration and schema. To exercise build and solve, add this native
integration test to the skeleton's `tests/test_nodes.py` using its existing
imports and `CHILD_ROOT`.

```python
def test_run_pick_document_end_to_end(tmp_path):
    path = os.path.join(CHILD_ROOT, "configs", "run-pick.json")
    document = load_document(path)
    document = replace(document, outputs=OutputsConfig(run_root=str(tmp_path)))
    result = run_document(document, asof="2026-01-01")
    assert result.state == "ran", (result.state, result.error)
    assert result.outputs["pick"]["picked"] == ["sample-0002"]
```

The `tmp_path` override is for this test only. Under the same admission,
direct `TMPDIR` to the admitted scratch directory and run `python -m pytest tests/test_nodes.py::test_run_pick_document_end_to_end`.
At the model seam, assert feasibility and the recomputed objective against
a tiny independent oracle. Exercise malformed data or invalid params, then
compare a same-shape update with a fresh solve of the changed data. Check
`timings.path` and record build, update and solve time plus peak memory
under the same inputs and solver settings before claiming a speed improvement.

### 5. Use a live handle when the child needs it

`JumpSolve.run()` defaults to a fresh solve. `node.open(inputs)` gives an
explicit handle for repeated operations. `update(data=...)` merges named
fields. `params=...` replaces the whole program params object and
`components=...` patches the named on/off flags. With an update hook,
same-shape edits report `updated`. Without the hook, a changed setup reports
`rebuilt`. A `shape_changed` refusal requires opening a fresh handle with
the complete new data, including changed dimension labels.

```python
with node.open(inputs) as model:
    model.update(data={"value": [10.0, 12.0, 9.75]})
    model.fix({"pick": {"sample-0001": 1}})
    fixed_solution, fixed_record = model.solve()
    model.free({"pick": ["sample-0001"]})
    model.start({"pick": {"sample-0002": 1}})
    solution, record = model.solve()
    search_solution, search_record, rounds = model.search(
        "fix_and_reoptimise", params={"free": 1, "stall": 1},
        limits={"rounds": 2}, seed=0,
    )
node.close()
```

Here `node` is a `ChildPick` instance and `inputs` contains the three original
skeleton records. `start` supplies a hint. A null `timings.start_accepted`
means the solver did not report whether it used it. A solve's bound includes
the active caller fixes. A search's top-level bound uses the model under the
caller's fixes before round restrictions. A trajectory row's bound applies
to that round's restricted problem.

Caller fixes apply to the current handle. An update hook sees the
program-owned bounds and fixed equalities. A held update checks retained
caller fixes against the updated domain. A conflicting fix refuses the update
and leaves the previous setup committed. `free` and search round cleanup
preserve program-owned fixed equalities. Reopening a pooled model clears
the previous handle's caller fixes and start. The example edits only
objective coefficients.

Keep authoring review scoped to the child model's contract, adapter and
evidence. After three failed correction cycles, pause for an independent
checkpoint and reassess the approach before revising again.
[Skeptic review procedure](../../docs/skills/skeptic-review.md#convergence-checkpoint).

## Gotchas

- **Journal (ADR-0056).** ``run_document`` / ``run_walk_forward``
  function-import ``dskit.journal`` after RECORD. Module-level is
  still illegal. Folds pass ``journal=False``. Pytest is a no-op.
  An uninitialized child refuses.
- **`_Trackers` SWALLOWS every sink exception** (`driver.py:139-153`) so
  telemetry can never kill a run. Deliberate, and never to be "fixed" —
  the consequence is that a misconfigured sink logs nothing and SAYS
  nothing, so a sink must validate LOUDLY where the swallow cannot
  reach: `validate_params` (runs in `SinkConfig.__post_init__`, i.e. at
  plan) and the constructor (`_open_sinks` runs before the node loop).
  `libs/mlflow.py` is the worked example — default-deny knobs plus a
  stdlib reachability probe of the tracking URI, both at plan time; its
  module docstring carries the whole rationale.
- **…but a sink that RAISES at construction kills the run.**
  `run_document` calls `_open_sinks` one line ABOVE the `try` that wraps
  `_resolve_run`, so a `ConfigError` from a sink
  factory aborts the run before a single node executes. That is right
  for a MISconfiguration and wrong for a destination having a bad day,
  and the two look identical from inside the `except`. `libs/mlflow.py`
  splits them by whose fault they are: mlflow missing, a non-active
  experiment or a store family the installed mlflow refuses raise —
  each names something a human can change; a degraded `http`/`https`
  server that passed the TCP probe, and a LOCAL store that is merely
  BUSY (sqlite lock contention, read off the DBAPI's error classes),
  disable the sink and log a warning. "The probe already proved it
  writable" does NOT make a later local failure the document's fault —
  contention is the ordinary cost of a shared store, and treating it as
  misconfiguration kills correctly configured runs. A new sink pack
  must make the same split, and must bound its own remote calls — a
  telemetry destination that HANGS stalls the run just as fatally as
  one that raises, and no swallow catches a hang.
- **A store family owns BOTH its probe and its failure semantics.**
  `libs/mlflow.py` keeps them in one class-level table
  (`MlflowTracker._DESTINATIONS`: scheme -> `(probe, remote)`) read by
  `probe_destination` and `destination_is_remote`. The version that
  advertised only the probe hook, and decided remote-ness from a private
  module table, handed every subclass failure semantics it never chose.
  If you extend a seam, extend all of what the extension decides.
- **`Tracker.close()` carries no status** and the driver calls it from a
  `finally` on every path, so a sink cannot tell a crashed run from a
  clean one — an mlflow run reads `FINISHED` either way. Giving it one
  is core's change (`protocols.py` + both call sites + the `memory`
  sink), i.e. an ADR; a pack must not guess from `sys.exc_info()`. What
  a pack CAN do, and `libs/mlflow.py` does, is create its remote run
  lazily on the first log, so a run refused before execution leaves no
  empty `FINISHED` run behind at all.
- **Tracking config is hash-EXCLUDED, and excluded a second way.**
  `tracking` is in `DOC_NON_IDENTITY_SECTIONS` (and in base's
  `NON_IDENTITY_SECTIONS`) beside `env`/`outputs`/`schedule`: WHERE
  metrics land is placement, and identity grades what a run COMPUTES.
  But `to_obj` emits a `"tracking"` key for EVERY document, and the
  recipe REMOVES an excluded key — so removing it would have moved
  every hash in the repo, sink or no sink, orphaning every run dir and
  stored artifact. Excluded sections named in `NULLED_IDENTITY_SECTIONS`
  are therefore rendered UNDECLARED (`null`) instead of removed, which
  excludes them just as completely and leaves the canonical JSON
  byte-identical — the same reasoning as `walkforward`'s emit-only-when-
  present. Adding a section to an exclusion list AFTER documents exist
  always needs that treatment. Pinned in
  `tests/pipeline_libs/test_mlflow.py::TestHashPlacement` (identity and
  a golden hash), `test_env_outputs.py` and
  `test_driver.py::test_the_run_hash_ignores_the_tracking_section` —
  the driver keeps its own copy of the recipe.
- **The numpy pack registers no kinds** — `ArrayMap`/`ArrayFeatures`
  (and the concrete `ReturnWindows`) subclasses wired by import path only.
- **An overridden numpy accessor NARROWS `_PARAMS`** (ADR-0040). Answer
  `fields()`/`max_gap()`/… from your own vocabulary and you must drop that
  knob with `narrow_params`, or default-deny approves a value the run
  discards. It is a REFUSAL, not a convention:
  `accessor_narrowing_problems` reports through `validate_params`, so the
  class fails to construct — and it is DERIVED from the MRO, never a
  table of knob names, so a knob that gains an accessor (including one
  YOUR subclass invents) is covered the day it exists rather than the day
  someone remembers to list it. The mirror rule: every per-knob check in
  that pack is guarded by `if "<knob>" in cls._PARAMS`, or a narrowing
  subclass would be refused for omitting a knob it does not have.
- **`keep_mask` compacts, and `latest_rows` therefore checks the MASK.**
  Dropping a position makes the survivors adjacent, which is what
  TRAINING wants and what SERVING must not have: a group whose newest
  position was masked out is ABSENT from `latest_rows`, never served the
  newest survivor wearing a one-bar-old stamp. The other half is
  unconditional too: an INCOMPLETE newest row is absent whatever
  `drop_incomplete` says — that knob governs what `run` EMITS, and a
  serving vector half full of warm-up NaNs is not the truth about now.
- **A carried `group` is normalized by the ENVELOPE's rule**
  (`records.cluster_ok`, imported — the `price_ok` precedent). A dict
  record is interchangeable with a `MarketRecord` throughout that pack,
  so a `group` the envelope would refuse rides as absent: a random split
  hashes `"{seed}:{cluster}"`, and passing `5` through would bucket the
  row differently from the envelope's own answer.
- **A row's split identity is `records.cluster_of`, one function.** The
  envelope publishes `cluster` as a PROPERTY, but a feature row carries
  the raw `group`/`contract` it was built from and no `cluster` key at
  all — so a reader that picked one vocabulary silently mis-cut the
  other. `cluster_of` reads `cluster`, then `CLUSTER_FIELD`, then
  `CONTRACT_FIELD`, each held to `cluster_ok`: an unusable id (`""`, an
  int) hashes exactly like a missing one, so it must not become a bucket
  of its own.
- **`keep_mask` drops are COUNTED** (`n_dropped`, and the `array
  features`/`array map` log lines). Compaction destroys the evidence, so
  the count is taken before it — a vendor outage that zeroes prices has
  to be visible somewhere, and "everything is counted and logged" is the
  pack's promise.
- **Base `Node.validate_params` accepts anything.** The deny lives in
  each class (`_PARAMS` + `_reject_unknown`); forget it and typos pass.
- **Owned kinds** (`validate`, `stat_test`, `run-report`): documents
  cannot substitute their class — the statistics are not config-swappable.
- **`$prev` refs are legal inside `params` only**; any other `$`-string
  is refused. `$splits.<field>` reads the materialized split
  (`val_start_ms` appears there ONLY when an embargo is set,
  `cal_start_ms` only when a cal band is declared — ADR-0034,
  `train_start_ms` only when train is bounded — ADR-0050).
- **Trailing splits DO materialize** — from `Node.data_edge()`. Integer
  `train_days` stamps `train_start_ms` (ADR-0050); `"all-prior"` leaves
  train unbounded on the left.
- **`$splits.train_start_ms` appears only when bounded**, same omission
  discipline as `val_start_ms` / `cal_start_ms`.
- **A `clock` section parses but refuses to run** — declared design.
- **Document identity excludes `env`, `outputs`, AND `schedule`**;
  the stage-list grammar excludes only `env`/`outputs`. The
  `walkforward` section IS identity and is EMITTED ONLY WHEN PRESENT —
  same for `val_start_ms`/`embargo_days`/`cal_start_ms`/`cal_days` on
  splits: an always-emitted null/zero would move every pre-ADR-0027
  document's hash. Keep that omission discipline for any future
  optional field.
- **Walk-forward folds are separate run series** — the driver suffixes
  each derived document's name `-wf-<cutoff>`, so a `$prev` carry binds
  within one fold's history, never across folds.
- **HPO inside walk-forward MEASURES the tuning procedure (ADR-0043)** —
  it is NOT nested CV, and no docstring here may imply it is: a fold's
  evaluation window IS its val split, the planner forces every search
  objective onto a `val` score node, and folds refuse a cal band, so
  nothing de-biases a fold's own score. Cost is folds x (one base pass +
  that fold's executed trials + one winner pass) — but the summary's cost
  line prints only what `_search_cost_line` COUNTED off the fold records
  (folds that searched, trials executed, winner passes applied), because
  a fold that halted before the search node, or whose search raised,
  never paid the shape. Shipping is the plain `run`; freezing a winner is
  an EDIT of the document (pin the values, drop the search node) and
  moves its hash by design — there is deliberately no `freeze` knob and
  no `search_mode`, and adding one would be a second way to say it. The
  fold-internal outer band that WOULD de-bias the estimate is deferred,
  not forgotten.
- **The search diagnostic is emitted only when non-empty** — a fold row
  and the aggregate grow a `search` key only when a fold ran a search
  node, and `_walkforward_search_lines` returns `[]` rather than an
  empty section, so an HPO-free summary stays byte-identical
  (`test_walkforward.py::test_an_hpo_free_summary_is_byte_identical`
  restates the whole report independently and pins it). Same omission
  discipline as the optional document fields — for the same reason.
- **A search winner is recorded by PRESENCE, never coerced** —
  `_search_record` copies `best_params`/`best_score` under the run's own
  names (`winner`/`winner_score`) only when the kind emitted the key, so
  "no winner produced" and "a winner of `None`" stay distinguishable; a
  value JSON cannot hold is NAMED in `winner_dropped`, never summarized
  into a printable stand-in the search never chose. It is populated
  BEFORE `apply_winner`, so a winner-flip refusal still reports the
  winner that caused it. `_json_text` is the single JSON-legality rule
  the record and `carry.json` share, and `_SEARCH_WINNER_FIELDS` (read
  back through `_winner_names`) is the single owner of the two spellings
  — a reader that re-spelled `winner` would silently report every fold as
  winner-less. The aggregate row prints the dropped count beside the
  distinct one: without it, "2 folds with a winner, 1 distinct" reads
  exactly like two folds that agreed.
- **Read `document.expanded`, never `document.pipeline`, in the engine**
  (ADR-0039). `pipeline` is what was WRITTEN; `expanded` is what RUNS —
  and with no `foreach` section it IS `pipeline`, the same object, so the
  switch is byte-identical today. `expanded` and `foreach_groups` are
  `init=False` derived fields that `to_obj` NEVER emits, which is what
  makes them provably not hash material (the hash reads `to_obj` alone).
  A new engine site reading `pipeline` would silently skip every
  fanned-out instance.
- **`"$each"` is a reserved token, not a reference** — `is_node_ref`
  excludes it, so every walker composed of that predicate steps over it
  and outside a template it rides through as a literal. Substituted as a
  WHOLE value only; as a params dict KEY it refuses.
- **A `foreach` template may not pin a node-level `artifact`** — which
  refuses `mode: "load"` templates, since the grammar couples the two.
  Rule 3 substitutes into `params` only and whole-value only, so the
  per-instance PATH cannot be spelled at all; a shared pin would bind N
  instances to one stored model while their training half wrote an
  artifact dir each (`Node.artifact_dir` keys on the node key), and only
  the loud half of that asymmetry is visible. The expressible forms are a
  `default_mode = "load"` kind taking its reference from a param or a
  wired port, or longhand nodes. ADR-0039 is silent here; this is the
  reading, and widening it later is additive.
- **A search `space` key is the one node reference spelled without a
  `$`** — an override PATH, `'<node>.<param.path>'` — so the `foreach`
  expansion re-aims it exactly as it re-aims a wire (ADR-0039, "search
  spaces come for free"): at THIS instance inside a template, at EVERY
  instance in a shared node, so N instances take one declaration instead
  of N copies nothing pins. It needs no `__each` opt-in, because a head
  either names a template or does not, where a port's fannability is
  unknowable. The param name is `document.SEARCH_SPACE_PARAM`, imported
  by the planner and the driver; a new params key whose KEYS address
  other nodes must join that rewrite or it will address a template that
  is not a node.
- **A search `space` value's grammar is SPLIT, not the kind's alone** —
  the planner owns the structural rules (key shape, declared params,
  ancestors of the objective, winner-consistency) AND the one shape
  every search kind shares: a LIST value must be non-empty and hold
  JSON scalars (`planner._is_json_scalar` — restated in
  `kinds_search`, the two pinned to agree), and a DICT value must be
  non-empty — `{}` refuses at plan like `[]`. Past that a dict passes
  through untouched: its INTERNALS are the kind's range-spec form.
  `optuna-search` accepts both; `hpo-grid` refuses range dicts and pins
  that refusal itself. Adding a search kind means writing that value
  grammar **within** the list/dict shapes above — a list of objects, or
  an empty value of either shape, is refused by the planner before your
  kind is consulted.
- **A search node's params defer plan-time `validate_params` whenever a
  param carries an unresolved `$`-ref** — the `objective` contract
  normally guarantees one, so a bad range spec usually refuses when the
  node is CONSTRUCTED mid-run, after the upstream nodes executed. The
  deferral is ref-driven, not kind-driven: with no ref anywhere in
  params, the kind's validator DOES run at plan. A guaranteed plan-time
  gate would be a new planner↔kind protocol — ADR first.
- **Spent record streams are released** (ADR-0048). After a node's last
  `$` reader runs, a list of length `>= 256` (or too big to carry) is
  replaced with `_summarize` and the pinned instance is dropped. A
  not-yet-run search still holds its objective's ancestors. `_carryable`
  never `json.dumps` those streams. `flags` is kept. Do not re-derive
  the length floor — `_RELEASE_MIN_LEN` is the one name.
- **Durable JSON is explicit.** Wrap evidence in `node.JsonArtifact`; the
  driver atomically writes canonical content-addressed bytes and substitutes
  the small path/digest/size/media-type manifest before release and RECORD.
  Never raise the carry ceiling or infer persistence from output size.
- **An occupied run dir refuses** — reruns need a new asof or name.
- **`runs.py` reads RECORDS, never `report.md`** — a `metrics` dict is
  summarized out of `nodes/NN-*.json` and recovered from `carry.json`;
  the numeric rule is restated by `driver._node_metrics`, the two copies
  pinned in `test_runs.py::TestMetricRulePin` (same for the run root).
- **Two markdown emitters, ONE pipe-escape.** `runs.py` and
  `driver.py` both print tables and their FORMATS are free to differ —
  a table's shape is taste, which is the ruling that let the second
  emitter ship. Escaping is not taste: a raw `|` ends a cell and hands
  the row a phantom column, so `runs._escape_pipe` is the single owner
  and `driver._md_cell` calls it. What each emitter still decides for
  itself is WHICH values need escaping. Pinned in
  `test_runs.py::TestTableRendering`.
- **Every `RunSummary.note` is PRINTED by the verb** — on refusals too,
  and BEFORE the refusal. `--limit` < 1, a `--metric` nothing scanned
  reported, and a `--param` path nothing scanned declares are refused,
  so a blank cell means "did not measure (or declare) it", nothing else.
- **The run-dir layout is named by `runs.RESULT_FILE`…`NODES_DIR`**;
  `dskit/assets/ingest.py` cannot import pipeline, so its copy is pinned
  in `test_runs.py::TestRunDirLayout`. `resolve.py`'s legacy stage-list
  tree and `{data_root}/pipeline_runs` default are SEPARATE knobs.
- The purity gate (`tests/pipeline/test_purity.py`) fails on ANY
  module-level import outside stdlib + this package — heavy imports go
  inside `run()`.
- The synthetic `stat_test` is owned in DEMO registries only; never
  register synthetic nodes into `DEFAULT_NODE_KINDS`.
- **`predictive_cdf._QUADRATURE_NODES` is shared by training and evaluation**:
  the Torch wing/CRPS terms and `_Curve._segment_integrals` read it, and a test
  pins that they agree. Change it in one place, never per side.
- **`wing_twcrps` is NOT the study's `tail_crps`** (ADR-0236): it weighs each
  wing side by a normalized density (1/4 per unit on `[[-2.5,-.5],[.5,2.5]]`).
  Train on `tail_crps` to match `weighted_crps`; `TorchCDF` and
  `BoostedTorchCDF` share ONE loss through `_CompositeLossCDF` — never copy it.
- **No venue name in a fee model (owner ruling 2026-10-06).** `fee_mechanics.py`
  takes the rate as a call argument and the grid as a policy; a venue's fee-type
  names, rates, multipliers and tick belong to the child's config (ADR-0245).
- **A node sees no document name until `run()`.** `records-write-run` therefore
  refuses a bad `path` at validation but the run-name rule (`run_name_problems`)
  only at run; apply it to `document.name` in a config test (ADR-0247).
- **Binary-market readers take the venue's field map as params** (ADR-0256):
  every `*_field` is required with no default and the vocabularies are params;
  the venue's map lives in the child's config. `instant_ms` restates
  `production.base.parse_utc_ms` (a pack may not import production); a test pins them.
- **`BinaryCoherence` needs a QP-capable solver** (ADR-0257): `solver` has no default; pyomo's
  `appsi_highs` refuses a quadratic objective, `highs` solves it. An LP that is infeasible because the
  declared relations contradict each other raises, it is not a coherence verdict. `tolerance` gates only the
  verdict; leg and relation dust is `LEG_DUST` relative to the largest dual, and an infeasible verdict whose legs
  are empty or cannot profit raises by name. The projection is WHITENED (`u = p / s`); never go back to
  scaling by the largest weight (it hung HiGHS and returned wrong optima). `min_spread` is in
  [`MIN_SPREAD_FLOOR`, `MIN_SPREAD_CEILING`] = [0.01, 1] (below the floor HiGHS returned suboptimal points as
  optimal; above the ceiling every weight is equal), and EVERY projection is certified: `_certify` bounds its
  error by the duality gap of the QP's relation multipliers and refuses a bound above `PROJECTION_BOUND_LIMIT`
  (1e-2) by name; `summary["projection_bound"]` reports it (0.0 on the exact shortcut, None if nothing was
  projected). A multiplier of the wrong sign counts as zero (it can only loosen the bound). HiGHS gets
  `qp_iteration_limit`/`time_limit` defaults under `solver_options`; a stop is refused, never reported.
  One quote reader, `_sides`: a one-sided row stays in its relations, fair None, `bad_quote` (owner ruling B).
- **Binary keys are SCALARS** (`binary_curve.row_key`, ADR-0257): a non-empty str (read by
  `str.__str__`, never `str(x)`; no Unicode normalisation) or a non-bool int (numpy ints and `IntEnum` by
  value). `1` and `"1"` differ. None, absent and `""` are MISSING (`no_chain` / `no_curve`); bool, floats,
  Decimal, pandas NA, lists, tuples, dicts and every other object are REFUSED by name (`bad_chain_key` /
  `bad_curve_key`). Never widen it back to nested values: a composite key is a LIST of columns in config
  (`chain_fields`/`quote_chain_fields`, `curve_key_fields`/`curve_id_fields`, read by `fields_key`).
  `BinaryCoherence` reads every id (rows and relation params) through `row_key`. `DigitalBounds` reads a
  right through ONE method, `_right`, and refuses a nonzero price, strike or discount below `PRICE_FLOOR`
  on its own check (never `records.price_ok`). Never reintroduce a chain-wide tolerance: each edge carries
  its own proven error (module docstring).
- **`ParquetSeries` reads bytes once**: it hashes the bytes it then parses, so
  a file that drifts refuses the run. Its age cap can reach over a missing day;
  `age_ms` reports it (ADR-0243).
