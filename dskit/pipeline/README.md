# dskit.pipeline

The execution engine: **one JSON document declares a whole process** (data →
transform → train → validate → gate → size → report) as a keyed node map, and
**one command runs any such document**. Everything a run does lives in one
hashable document; same hash = same experiment. A run leaves `config.json`,
`plan.json`, `resolved.json`, `result.json`, `carry.json`, a `run.log`,
per-node records under `nodes/`, and a verdict-first `report.md` in one run
directory (`{name}-{asof}-{hash8}`; an occupied directory refuses).

The CLI performs the one JSON read. Public Python execution functions accept
only an in-memory `PipelineDocument`; pass the captured document to
`run_document`, `run_walk_forward`, or `run_staged` (with the CLI path only as
the staged journal label).

Nodes may wrap JSON evidence in `JsonArtifact`. The driver atomically stores
its canonical bytes under `artifacts/json/<sha256>.json`; the output, node
record, and carry retain only the path/digest/size/media-type manifest.

A caller holding a run directory can verify what it claims before trusting
it, rather than reading its files by hand: `RunAttestation(run_dir)` answers
`completed()` (the run reached RECORD in state `"ran"`), `node_completed(key)`
(that one node's own record shows `"ok"`), and
`binds_document_identity(document_hash)` (`resolved.json`'s claim AND an
independent re-hash of `config.json` both agree) — every method fails
closed (`False`), never raises, on anything missing or malformed. Those three
checked in isolation and ANDed together are forgeable (a genuine
`config.json`/`resolved.json` pair for one document, dropped over a
genuinely-completed run of a different one, passes all three): use
`node_output_for_document(key, document_hash)` for the actual composed
guarantee, which additionally requires the node's own record to carry that
`document_hash`, stamped honestly at the moment it ran.
`attested_output(key, output, document_hash)` goes one step further and
returns WHAT that node recorded for one output, but only when the run's own
`carry.json` carries the same value under the same node and name — a record
and a carry are written at different moments, so requiring both means one
edited sidecar no longer decides what a downstream release is built from.
`content_identity(run_dir, manifests)` combines a NAMED set of JSON-artifact
manifests into one sha256 over their verified, decoded content — never over
their paths or digests alone — so it changes if the underlying data changes
even when a manifest's path does not. `row_set_identity(rows)` (ADR-0166) is
its row-set sibling: one sha256 over the CONTENT of a single materialized row
set, independent of row order, so a re-materialized set identifies as the
same rows while one changed value does not.

## The 60-second path

```bash
python -m dskit.pipeline nodemap                                  # full demo run, synthetic nodes
python -m dskit.pipeline run  examples/pipeline/nodemap-minimal.json --asof 2026-01-01
python -m dskit.pipeline plan <doc.json>                          # resolved DAG, no execution
python -m dskit.pipeline validate <doc.json>                      # shape + identity hash
python -m dskit.pipeline run <doc.json> --adapter yourpkg         # import = registration
python -m dskit.pipeline walkforward examples/pipeline/walk-forward.json --asof 1973-08-01
python -m dskit.pipeline runs                                     # every run so far, newest first
```

Exit codes: **0** ran · **3** halted at a NO-GO gate (a halt is a result) ·
**1** error. `--adapter MODULE` (repeatable, on `run`, `staged`,
`walkforward`, `plan`, and `validate`) imports your package only after
document capture and mapping-shape preflight, so its registered kinds resolve
safely. Two more verbs — `demo` (the default) and `synthetic` — drive the
legacy stage-list grammar (below).

## The shape of a run

```
  doc.json { name, pipeline{ key: uses|inputs|params }, splits, walkforward }
      |  python -m dskit.pipeline  run | walkforward | plan | validate | ...
      v                            [--adapter pkg -- import IS registration]
 +--------------------------------------------------------------------------+
 | 1 LOAD    2 IMPORT    3 PLAN      4 RESOLVE      5 EXECUTE      6 RECORD |
 | json ->   uses ->     topo order  fingerprints,  plan order,    every    |
 | document  Node class  role rules  splits, hash   search re-runs outcome  |
 +--------------------------------------------------------------------------+
   `--- a refusal in 1-4 writes nothing ----' `-- run dir opens at 4's end:
      |                                       halts and errors land there --'
      v   the planned DAG -- every $node ref (inputs AND params) is an edge:
   [data]->[gate]->[train]->[score]->[search]->[stat_test]->[capital]->[report]
             |                     ^ the objective param ref --
             |                       params make edges too
             +-> a NO-GO verdict from ANY gate- or stat_test-role
                 node halts every DESCENDANT
      |  every node, on a NodeContext: validate_params ->
      v  validate_inputs -> run -> validate_outputs -> nodes/NN-key.json
   {name}-{asof}-{hash8}/ -- its carry.json feeds the next run's "$prev"
```

- **Document + `$`-refs** — `PipelineDocument`, `NodeSpec`, `ROLES`,
  `parse_node_ref`, `parse_prev_ref`, `load_document` (`document.py`).
- **The verbs** — `main` dispatching `cmd_run` / `cmd_walkforward` /
  `cmd_plan` / `cmd_validate` / `cmd_nodemap` / `cmd_synthetic`, falling
  through to `cmd_demo`; `--adapter` is `_import_adapters` (`__main__.py`).
- **IMPORT + PLAN** — `resolve_uses` against `NodeKindRegistry` /
  `DEFAULT_NODE_KINDS`, guarded by `node_class_errors` (`node.py`); each
  `kinds_*.py` `register` claims its names at package import, `libs/` packs
  only via `register()`/`--adapter`. `plan` → `Plan` (`order`, `edges`,
  `role_of`, `ancestors`, `descendants`) and the role rules: `planner.py`.
- **RESOLVE → RECORD** — `run_document` → `DocumentRunResult`
  Public resolution is `resolve_uses(document, uses, registry=None)`: it
  requires a real ordinary `PipelineDocument` and refuses execution documents
  before import. The retired bare `resolve_uses(uses, registry)` raises a
  migration diagnostic; planner internals alone use the private resolver.
  (`driver.py`; `exit_code` derives from `state`); trailing cuts materialize
  in `_materialize_splits` off `Node.data_edge`, event policies bind in
  `_bind_event_bounds` (both `driver.py`) over `merge_event_bounds`
  (`split_policy.py`).
- **Run attestation and content-derived identity** (ADR-0119) —
  `RunAttestation(run_dir)` (`driver.py`) is a read-only, fail-closed
  evidence reader over an already-recorded run: `completed()`,
  `node_completed(key)`, `binds_document_identity(document_hash)` (the last
  reconstructs `config.json` via `PipelineDocument.from_obj` and re-hashes
  it independently of the stored `resolved.json` claim), and
  `node_output_for_document(key, document_hash)` — the atomic composed
  guarantee, not those three ANDed by a caller. Each node record now
  carries the run's own `document_hash`, stamped when the node actually
  ran, so a record cannot be read as evidence for a document other than
  the one that was resolving at the time — closing the exact forgery a
  naive AND of the three individual checks allows (a genuine config/
  resolved pair for document A dropped over a genuinely-completed run of
  document B). `content_identity` combines a NAMED set of verified
  `JsonArtifact` manifests (resolved through `resolve_json_artifact`) into
  one sha256 over their decoded content, not their paths.
  `attested_output(key, output, document_hash)` (ADR-0166) returns the VALUE
  a completed bound node recorded for one output, `None` unless the run's
  own `carry.json` corroborates it with an equal value, and
  `row_set_identity(rows)` (ADR-0166) is the order-independent,
  content-derived identity of ONE materialized row set — the rule
  `CandidateInventory.digest` and `observations.stream_digest` cannot supply,
  because both hash an ORDERED sequence. Read-only and additive. Residual gap: nothing hash-chains
  `nodes/*.json` records to each other or to `resolved.json`, so a
  directly hand-edited node record (including its `document_hash` field)
  is indistinguishable from genuine — closing that needs a write-time
  chain/signature, out of scope here.
- **The search seam** — `ctx.rerun` is `_SearchSeam` (`driver.py`, driven by
  `HpoGrid`, `kinds_search.py`), for `search` roles only and never an edge:
  each trial re-executes the dirty part of the objective's ancestry, then
  `apply_winner` runs it once more and that pass replaces those outputs.
  What it chose rides out on `DocumentRunResult.search`, node-keyed
  (ADR-0043).
- **Generic search values** - CandidateInventory freezes and hashes one caller-capped grid;
  TrialLedger requires a non-empty caller evidence schema, seals complete evidence, and is
  thread-safe (process-local; full concurrency/interruption contract on its docstring);
  OneStandardErrorSelector orders simplicity keys by one canonical tagged total order
  (numbers, then strings, then tuples) and returns SelectionRecord — which has no public
  constructor, only `OneStandardErrorSelector.select()` can build one — bound to the
  complete ledger and caller-supplied uncertainty and simplicity rules (ADR-0113).
- **Series and folds** — `_find_prev_run` + `_materialize` bind `$prev`;
  `run_walk_forward` + `_fold_splits` → `WalkForwardRunResult` (`driver.py`).
- **Bounded fold execution** — `BoundedFoldRunner` (`folds.py`, ADR-0093)
  runs single-fold documents as child processes under one caller-supplied
  `RLIMIT_AS` cap, at most `$DSKIT_FOLD_WORKERS` (or the caller's own
  variable) at once, results in input order; `measure_one` is its one
  memory reading. `declared_width` is the one width rule (an explicit int,
  else the variable, else 1), which the CDF study's group workers share. `FOLD_FIELDS` / `FOLD_OPTIONAL_FIELDS`, `aggregate_folds`
  and `write_walkforward_summary` (`driver.py`) own the fold-row shape, and
  `single_fold_row` (`runs.py`) reads one back.
- **Reading runs back** — `scan_runs` → `RunSummary` / `RunProblem`,
  `format_runs`, `param_at` (`runs.py`), behind the `runs` verb.

## The document

```jsonc
{
  "name": "my-run",                       // ^[a-z0-9][a-z0-9._-]*$
  "notes": "why this run exists",         // allowed at every level, never hashed
  "pipeline": {
    "<key>": {
      "uses": "<kind or pkg.module:Class>",
      "inputs": { "port": "$other_node.output" },   // wiring; order = topo sort
      "params": { },                                // the class's knobs, default-deny
      "mode": "train"                               // trainable roles: train | load
    }
  },
  "splits": { "kind": "time|random|trailing", ... },
  "outputs": { "run_root": "" }           // "" -> ./pipeline_runs
}
```

- **Refs**: `"$node.port"` wires outputs; `"$splits.<field>"` reads the
  materialized split; `{"$prev": "node.output", "default": X}` (params only)
  carries a value from the previous run of the same series.
- **Splits**: `time` (explicit epoch-ms cuts; optional `val_start_ms` opens
  an EMBARGO band — records between `train_end_ms` and it belong to NO
  split, ADR-0027; optional `cal_start_ms` carves a CALIBRATION band out
  of the val window's tail — `split_of` returns a fourth name, `"cal"`,
  for `[cal_start_ms, val_end_ms]`, ADR-0034), `random` (cluster-hashed;
  `train+val == 1.0` is legal — no test split; never yields `"cal"`),
  `trailing` (windows counted backward from the data's edge
  via `Node.data_edge()`; integer `train_days` stamps `train_start_ms`,
  `"all-prior"` is unbounded; optional
  `embargo_days` carves the band out of train's tail; optional `cal_days`
  carves the cal band between test and val). Time-based splits
  take an optional **`policy`** — `record` (default) | `event-open` |
  `event-close` — deciding WHICH instant assigns a record to a side, so a
  multi-record event never straddles a cut under an event policy. Event
  policies need a data node supplying `Node.event_bounds()`; the driver
  refuses loudly when none does. The defaults are hash-neutral: pre-policy,
  pre-embargo, pre-cal documents keep their identity.
- **Walk-forward** (ADR-0027): an optional `walkforward` section — fold
  cutoffs (explicit list or `first`/`step_days`/`count`), `val_days`,
  `embargo_days`, optional `train_days` / `weight_halflife_folds`, an
  `objective` ref, `select` — and the `walkforward` verb
  runs one derived document per fold, each with its own full run dir:
  splits replaced by that fold's pinned cuts, the declared split `policy`
  riding along (ADR-0031), plus an aggregate summary dir. The section IS
  identity; a fold that halts is a result, a fold that errors stops the
  plan. Folds carry no cal band (ADR-0034 v1) — a parent document
  declaring one refuses pre-flight.
- **Walk-forward + a search node** (ADR-0043): every fold re-tunes on its
  own, so this MEASURES the tuning procedure — rolling-origin performance
  of "search, then fit" — and is never an unbiased estimate of a tuned
  model (nothing de-biases a fold's score: a fold's evaluation window IS
  its val split, which is what the search optimized). **It costs
  folds x (one base pass + the trials that fold executed + one winner
  pass)** — and the summary's cost line COUNTS what the folds paid (folds
  that searched, trials executed, winner passes applied), never what the
  shape predicts they would. The summary prints each fold's winner plus,
  per search node, how many folds chose one, how many DISTINCT ones they
  chose, and how many winners JSON could not hold — that third number is
  what makes the first two add up. Folds may legitimately disagree, and
  that is a number to read, not folklore. **What ships is the plain
  `run`**: freezing a winner means EDITING the document — pin the values,
  drop the search node — which moves its hash by design, because a
  different computation is a different identity. A summary whose folds
  declared no search node is byte-identical to a pre-ADR-0043 one.
- **Model benchmarks** (ADR-0097): a staged JSON composes
  `dskit.pipeline.benchmarks:BenchmarkPlan`, `BenchmarkApproval`,
  `BenchmarkRun`, and `BenchmarkCompare`. The plan stage loads ordinary
  candidate documents,
  pins their hashes, rejects duplicate identities, enforces declared
  within-group contract paths, and refuses generic search nodes whose outer
  validation score would be reused as evidence. The approval stage binds a
  reviewed inventory hash; while pending, run and compare emit no-launch
  evidence. The run stage is the only candidate-executing stage and delegates
  to `run_walk_forward`; the compare stage
  requires identical ordered fold cutoffs and emits paired scores,
  fixed-compute-class rankings, a declared-compute frontier, and provenance.
  Estimators and model-specific preprocessing, feature policy, inner HPO, and
  seeds stay in candidate JSON. Disabled candidates require a named
  prerequisite and are not attempts. `validate` and `plan` do not train;
  `staged` trains only after explicit inventory approval. Current walk-forward
  records do not yet standardize elapsed
  time, peak memory, or inference latency, so the frontier says explicitly
  when it uses the manifest's ordinal `compute_rank`.
- **Cross-benchmark selection** (ADR-0106): `BenchmarkSelect` joins several
  completed zoos' `compare.json` artifacts (each pinned by SHA-256) and names
  one winner by a config-declared `decision_metric` and `select` direction.
  It reads only the `ranking` rows the comparators already emit, refuses any
  source with an empty or incomplete ranking, and never promotes —
  `auto_promote` is always `False`.
- **One materialized walk** (ADR-0185): `DocumentWalkRun` runs the single
  walk-forward document an earlier stage of the same staged run wrote (a
  warmup HPO walk, a frozen-winner retraining walk). It plans the row from
  the document itself and reuses `BenchmarkRun`'s one execution method
  (drift check, checkpoint recovery, evidence seal); it never plans,
  approves, compares or selects.
- **Fan-out** (ADR-0039): an optional `foreach` section — `keys` (a declared
  list, sorted at construction) plus a `pipeline` of TEMPLATE nodes — expanded
  at document construction, so "one model per symbol" stops being N
  hand-copied nodes. A template `t` becomes `t__<slug>` per key; a reference
  naming a template key rewrites to that key's instance; a `params` value that
  is EXACTLY `"$each"` becomes the key string (whole values only — never
  substring interpolation, and never a params KEY); and a SHARED node fans a
  port out only when it opts in by writing it `<base>__each`. A search
  `space` key naming a template — `"qhat.min_train"` — expands the same way,
  to that instance inside a template and to every instance in a shared search
  node, so tuning N instances is ONE declaration rather than N copies nothing
  pins together. `pipeline` may
  be empty when a `foreach` is declared, and a template may NOT pin a
  node-level `artifact` (so no `mode: "load"` template): the pin names ONE
  stored model and the grammar has no interpolation, so every instance would
  silently restore that same one while the training half wrote a dir each —
  restore through a param or a wired port instead, or spell those nodes
  longhand. No expressions, no conditionals, no
  nesting — this is fan-out, not templating. The section IS identity (adding a
  key is a different computation) while the expansion is DERIVED
  (`document.expanded`, never emitted, never hashed), which is why every
  pre-ADR-0039 hash is unmoved. See `examples/pipeline/foreach-fanout.json`.
- **Identity**: sha256 over canonical JSON with every `notes` stripped and the
  top-level `env` / `outputs` / `schedule` / `tracking` sections excluded
  (`DOC_NON_IDENTITY_SECTIONS` in `document.py`).
- **Roles** are declared BY the node class, never by the config:
  `data, labels, transform, tensor, accrual, gate, search, signal, train,
  score, stat_test, capital, report, fitted_transform`. The planner attaches
  rules to roles (data nodes take no inputs, `capital` requires a `stat_test`
  upstream, `search` objectives must read `val`, `fitted_transform` must
  declare the split it fits on, …).
- A `clock` section is parseable but refuses to run — declared design,
  not yet executable.

## What ships

`dividends` (ADR-0336, core): `DividendEvent` (symbol, ex, pay (`None`: not announced),
amount, optional record date and `known_at`) and `DividendSchedule` (ordered, duplicates refused; `known(asof)`,
`in_window`, `present_value` discounting known cash from its pay date at act/365, refusing
an unannounced one). A source
without declaration dates must state `assume_known_sessions_before_ex`; such events are
flagged `declaration_assumed` (a `known_at` after the ex-date refuses). `FundedOptionAccount` refuses a payout that would settle before its own book's premium. `canonical_date` is the one canonical ISO-date test. `discrete_dividend_forward` is `(S - PV(D)) e^{rT}`.
`ParityForward` takes an optional `rate`/`years` per call and `implied_dividend_pv`
reads `S - F e^{-rT}`; rate 0 is unchanged. `libs.option_ledger.FundedOptionAccount`
takes optional `cash_rate` (act/365 on settled cash) and premium/exercise settlement
lags on `DailyStockHedge`'s calendar rule (unsettled cash funds nothing), posts dated
`lines` (premium, payout, fee, interest; `post` adds fee or dividend) and refuses a
day whose cash plus unsettled differs from contributions plus lines. Defaults unchanged.
ADR-0337: `OptionStructureLedger` trades add `open_mid_usd`, `close_mid_usd` (cash at the
mid; a settlement's is its intrinsic) and `execution_cost_usd` (mid less fill, both sides,
a worse fill positive; zero under `fill: "mid"`). Every existing field is unchanged.
`option_exposure.ImplementationAttribution` (by import path) splits each closed trade into
premium and payout at the mid, fees, execution, account financing (interest and dividend
lines, total only) and the stock hedge's P&L (amendment 1; hedge fees stay in fees, counted
once) and refuses unless they equal net P&L within `tolerance`.
`control_arms.ControlArms` (by import path) builds cash, fixed-size, CVaR-matched (checked to
the cent) and capital-matched arms on the treatment's entry dates and reports treatment minus
each with a session-block interval; it never names a winner.
`dispersion.ImpliedCorrelation` (ADR-0340) adds the correlation an index vol implies over
members on declared weights, refusing weights off one, a zero denominator and mixed
expiries; `equal_weight_expression` is its `ComputeFields` closed form at `w = 1/n`.
`dispersion.DispersionCostBreakEven` sums half-spread, fees and hedge cost (`quote_problems`,
`StaticDeltaHedge.carry_costs`) over the index and its top-K basket, reporting
`breakeven_correlation_points`, tracking error and `reject` against a premium upper bound.

[**DskitCopulas**](../../julia/DskitCopulas/README.md) (ADR-0331) is a native Julia
package for fitting, prospectively scoring and sampling an elliptical copula
from settled PITs. Its ordered draw matrix composes with caller-owned marginal
inverses in Julia.

**DskitJuMP** (ADR-0333) also ships the scenario wealth programs
`scenario_mean_wealth` and `scenario_envelope_wealth` (expected wealth, or a capped
log-wealth envelope above a wealth floor, under a CVaR cap), their exact recompute
`scenario_outcome` and tangents `log_envelope`, and `solve_program`, the wire's
one-shot `solve` called in process with native Julia data. ADR-0338 adds the solver-free
`ScenarioRule` arms (`CashRule`, `EqualRiskRule`, `GreedyRule`, via `rule_units`) and
`scale_to_cvar`, the one integer down-scaling of units to a CVaR target, and
`check_placebo`, the pricing-law placebo on a reference and an execution profit matrix.

ADR-0332 adds `blocked_comparison` (gapped quarter-aligned units summing one declared
term, Fisher dependence bounds, a bootstrap-t key test at a fixed family level, and a
synthetic certification with its pass limit in code) and the public
`kinds_split.PinnedFoldTable` reader that the fold plan now uses. Its procedure
ships as `copula_selection` (`StrengthScreen` on `ThresholdBrier`, `NominatingScreen`,
`FeasibilityGate`, `ConfirmationLadder`), `copula_diagnostics` (`PitCentringCheck`,
the Julia kernel's sample rule; `CoExceedanceReport`; `BreadthScore`) and the
**copula** pack `libs/copula.py`: bounded `ChainRecordFile`, `CopulaTermsFile` and
`CopulaDrawsFile` readers, `RankRecord` (ADR-0331 amendment 2), kinds `copula-screen` and `copula-confirm`, `chain_config`, `terms_config`.

ADR-0314 adds opt-in `libs.option_ledger.DailyStockHedge`: prior-close option delta
sets next-session long-stock inventory on non-decision days. Explicit settled
cash, T+N sale proceeds, dividends, fees, capital charges and dollar caps feed
an incremental stock-sleeve ledger. Existing MIO methods and option orders are
unchanged. Long stock offsets negative delta only; economic improvement is unproven.
Inputs must supply complete trusted Greeks, raw prices and corporate-action coverage.

`edge_reliability` (ADR-0311 stages 1-2, core): `SettledBefore` admits a row at `t` only if it settled strictly before
`t` (`label_reaches`) and refuses dates outside the data rights; `ReliabilityBuckets` maps a row to one of 24 buckets
from fixed config edges (quantile specs refuse, `bucket_edges_invalid`); `LinearEdgeState` keeps `r = a + b e` per bucket
and pooled as running sums, expanding or decayed (`lambda`, cluster products `lambda^2`), with one-way (name, date) and
two-way (name + date - both) CR1 sandwiches, and refuses `state_from_future`. ADR-0311 Amendment 1 adds a two-regressor
state (`e_dir`, `e - e_dir`), row weights with side/top strata, Kish effective counts (`kish_effective`) in the CR1 factor and
gates, time blocks (`block_index`), name + block and Driscoll-Kraay bands, `wild_cluster_test`, `fit_ratio`, `read_one`.
`PartialPooling` shrinks each bucket's line (and a through-origin weight) toward the pooled one, `NameAdjustment` keeps a shrunk
per-name offset on residuals frozen against the bucket-only map, `EdgeCalibrationMap` freezes one decision date's result, and
`TrailingRegime` flags a name above its own trailing median (the warm-up fallback is `low`).

`libs.edge_walk.EdgeReliabilityWalk` (ADR-0311 stage 3, by import path): replays a decision calendar through four states
(expanding / decayed x fill / decision price), joins the fill-session quote and settlement level only when a row is
admitted (`s < t`), writes one map snapshot per week before reading that week's rows, keeps pending rows in on-disk
shards keyed by settlement date, and checkpoints atomically; a resume is byte-identical or refuses
(`checkpoint_mismatch`, `state_from_future`, `ram_limit`). Six `@abstractmethod` hooks carry the domain (calendar, rows, fill credits, settlement levels, next session, input pins); a row whose fill session is not the next session refuses `fill_not_next_session`.

`libs.pyomo.TransportPortfolioSolve.actions` and `.derived` (ADR-0297, proposed) move a solved
decision between hosts as integers: `actions` returns the integer incumbent of a recorded
selection, `derived` rebuilds a selection from those integers plus a foreign solve certificate,
recomputing every reserve, value and gap with this host's floats (the certificate's optimality is
not re-verified). Their refusals are `RecordedCheckRefusal` (a `ValueError`) with `check`,
`category` and `ratio` (a numeric miss over its tolerance, no value), so a caller can say why a
foreign solve was refused. `StudyContract.check_dependencies` is the pin check `build` calls.

`libs.pyomo.TransportActionScore` values integer actions with the same nominal,
Wasserstein and optional MAD risk-charge terms used by `TransportPortfolioSolve`.
A program's optional `utility` block (ADR-0299) makes both value a W0-scaled
fractional-Kelly expected utility of scenario wealth instead (tangent envelope
from `tangent_utility`; every scenario's wealth is W0 plus every group's
expected profit plus the scenario's declared profit terms; a hard wealth
floor) less a dispersion charge of `gamma x S_a^2 / (2 W0)` per name (`S_a` is the sum over the name's groups of the larger of 1.25 x the mean absolute deviation of the chosen book's payoff and the Cauchy-Schwarz lower bounds on its sd at each atom and over every lowest and highest set of atoms of the group's whole grid, by sparse epigraph rows, so each book is charged on its own outcomes; the `aggregate` key names the name; radius 0, no risk charge). Rows grow with the scenarios and the
groups, never with the grid points. A utility program is solved by `utility_solve` `relax_fix` unless the
document says `direct`: the LP relaxation first (its value bounds every integer point), an incumbent on the
integer program reduced to the relaxation's support, then, when at most `UTILITY_CERTIFY_ACTIONS` actions stay free after every action that cannot beat the
incumbent by its reduced cost is fixed at zero, a certification solve (a larger one is declined: the support
incumbent stands under the relaxation's bound); the certificate's bound is the tightest of the relaxation, the
solver's own and the fixed actions' reach, each valid for the whole program.
It checks all shared constraints and enumerates a complete feasible catalogue,
refusing a declared Cartesian-size limit before enumeration.
`libs.sb3.FiniteDecisionEnv` supplies a reusable one-decision Gymnasium adapter:
padded numeric observations, fixed reward scaling and explicit cash aliases.
SB3 training/evaluation honors optional environment validation hooks; a hashed
sidecar marker preserves legacy artifacts while enforcing marked compatibility.


`libs.sb3.StructuredDecisionEnv` supplies a lazy bounded integer-vector adapter
with fixed-size observations and a `MultiDiscrete([finish, coordinate, quantity])`
action. Coordinate replacement avoids constructing a Cartesian action catalogue;
the child validates and scores each completed vector. Out-of-padding or
over-capacity actions submit cash immediately. Its `training_diagnostics()`
returns a copy of cumulative episode, cash, invalid-bound and edit counts plus
the scaled terminal-reward sum; resets and close preserve the counters.

`option_pricing.OptionScenarioReprice` (by import path) fully reprices a
JSON-declared European option book under named forward, IV, time and rate
shocks. Each leg supplies its own strike, IV, days to expiry, signed quantity
and multiplier in one declared quote currency. The scenario horizon cannot
pass the earliest leg expiry. It returns per-leg and total model-mark P&L plus
the worst loss among the declared scenarios; expiry uses intrinsic payoff.
IV and rate shifts have no effect on an expired leg.
The result is a hypothetical diagnostic, with no probability, fill, fee or
margin claim. A pre-expiry mark that underflows to zero is refused because
scaling that zero by a large position would misstate P&L. The node also
refuses books outside its conservative numeric envelope: total volatility
`iv * sqrt(remaining_days / year_basis_days)` in `[1e-4, 3]`, absolute
standardized log-moneyness ≤3, absolute `rate * years` ≤10, and gross
baseline/scenario model value ≤1e9 in the declared quote currency. Integer
counts must be exactly representable (magnitude ≤2^53). These are numeric
validity limits, not trading or margin thresholds. Subnormal levels, marks
and exposures are refused as well. Optional `numeric_policy="stable_tail_v1"`
uses an erfc out-of-money wing and parity throughout its explicit
|standardized moneyness| ≤37 range. It also refuses subnormal normal-tail
probabilities and books whose conservative dollar roundoff budget exceeds
$0.0025 per baseline/scenario side. Omission retains the legacy output and identity;
unknown policies refuse. The stable mode is still a hypothetical model mark
and does not replace missing source IV.

ADR-0276 adds `option_structures.classify_option_strategy(legs, strikes)` for
post-solve labels of a same-underlying, same-expiry option book. It nets exact
right/strike duplicates, retains actual and normalized quantities, and recognizes
common single options, verticals, ratios, straddles/strangles, butterflies,
condors, iron/reverse iron structures, synthetic forwards and boxes. Other books
are `custom`; cash differs from an executed offsetting book. `OptionStructureLedger`
adds `option_strategy` to trades and `strategy_groups` to its summary: lifecycle
and gross-contract counts plus closed-only dollar P&L, fees and option win rates.
Labels describe option anatomy only, including when the ledger carries a stock
hedge. Selection, structure identities and accounting rules remain independent.

ADR-0275 adds, by import path: `libs/chain_greeks.py:ChainDayDeltaSurface` (per
symbol-day the expiry nearest a declared target, the vendor IV linearly
interpolated in absolute vendor delta at declared delta points per right, the
OI-vega-weighted vendor IV and the OI-weighted theta-over-vega carry of that
expiry; placeholder IVs, residuals, missing open interest or delta excluded and
counted), a `profiles` knob on `ChainDayPositioning` (half-open log-moneyness x
days-to-expiry buckets, each with open interest, volume, trade count and the
OI-weighted sums of the declared profile Greeks per right; `bid_size_sum` and
`ask_size_sum` beside the imbalance) and `libs/sklearn.py:TwoStageResidualEstimator`
(a first dotted-path estimator on the leading columns, a second on its in-sample
residual over the rest, predictions summed, `coef_` concatenated; wraps inside
`StandardizedEstimator`). Nothing here trades.

ADR-0274 adds, by import path, `libs/kalman_spread.py:KalmanSpreadState`: each
pair's spread filtered as a random-walk level plus an AR(1) deviation plus
measurement noise, the four parameters fitted by maximum likelihood on the
window strictly before each declared fit date and carried until the next, the
filter run through every session, and the expected change of the spread between
sessions `t+k` and `t+k+h` (`label_offset` k, default 0) `phi^k·(phi^h − 1)·x̂_t`
written beside the state, parameters, half-life and a status (`before_first_fit`,
`ok`, `no_spread`, `degenerate`). Numpy and scipy
load inside `run` only. Nothing here trades.

ADR-0273 adds, by import path: `libs/chain_greeks.py:ChainDayPositioning`
(one pass over a vendor EOD chain: open-interest-weighted sums of the vendor's
own Greeks per right, net and signed total, with optional per-Greek spot powers
so dollar exposures survive a split, OI/volume put-call ratios, trade count,
quoted-size imbalance, and counted exclusions for placeholder IV, solver
residual, window and moneyness), `libs/pair_spread.py:PairPanelFeatures` (a
symbol-date panel to per-pair differences, legs, prior-only Z and standard
deviation at declared lookbacks, leg statistics and lagged changes) and
`libs/sklearn.py:StandardizedEstimator` (train-only column standardization in
front of any dotted-path estimator, flat `get_params`, `coef_` forwarded).

ADR-0272 adds three nodes by import path (`NODE_KINDS` untouched) for a
prediction-only study: `kinds_table.RecordsFile` (a pinned JSON-lines stream
under `TableFile`'s `path/source/retrieved/sha256/expect` contract),
`libs/pair_spread.PairSpreadHorizonRows` (session-indexed forward labels
`y_<h>` with their known instant `known_ms_<h>`, prior-window features and
carried edge weights per pair, for `SklearnExpandingRefit`), and
`kinds_stats.ChronologicalForecastSkill` (per declared chronological fold,
model and group: out-of-sample R² against a benchmark model, Spearman IC with
a calendar block-bootstrap interval, hit rate, the Newey–West loss gap,
Diebold–Mariano comparisons, `skill_vs_mean` and a BH family). None of them
sizes, ranks or trades.

ADR-0290 adds `ResidualRidgeCDF` / `residual_ridge` and
`ResidualCDFStudy`: issued-baseline error correction, temporal feature selection,
outcome-blind immutable forecasts and two-way paired research intervals.

ADR-0269 adds `libs/cdf_research.py`: guarded price-only market proxies,
immutable single-seed experiment plans, explicitly budgeted paired market scores,
and frozen chronological pocket summaries. These are research building blocks;
zero-pin/zero-budget templates cannot launch market-data fitting or qualify trades.
`OptionPriceCDF.estimate` accepts positive discount growth (default1 unchanged),
and `GridCurve.moments` supplies exact segment/atom moments for paired comparisons.

ADR-0269 adds `libs/parquet_panel.py:ParquetPanelAugment`: bounded pinned base
and prior-date keyed Parquet inputs, identity/collision refusal, immutable atomic
panel publication with manifest. It reuses `ObservationTables` joins and
`ParquetStreamRows` reads. No model fit; row limits apply after materialization.

ADR-0248 adds explicit protected projections: ParquetRows accepts read_bounds,
mapping source date columns to inclusive start and/or exclusive end_before.
Bounds combine with AND; date/string schema and zero-null metadata are required.
The legacy window remains a post-read selection. PriceCalendarCDFPanel forwards
price_source.read_bounds; auxiliary sources require their own explicit bounds.
CDFExperiment uses the same DateBoundedParquet owner and requires its source pin
when provenance pins are declared. SQLiteParquetIndex streams a bounded Arrow
projection into an atomic run-local SQLite row index, with unique normalized
keys, ordered partition iteration, read-only lookup, and digest checks at open
and study boundaries. No historical config is silently upgraded.

ADR-0292 adds `CDFExperiment.forecast(spec)`: restore a pinned historical fit,
project only target features, and cache component CDFs without evaluation.
`GridCDFMethod` accepts `forecast_only=True` with `label_cutoff`: one fixed
fit-band state, unavailable-label refusal, target-date coverage independent of
settlement, and no evaluation tables. Historical component states stay causal.



`libs/predictive_cdf.py` (ADR-0189/0191) supplies offline conditional CDF
estimators: empirical, monotone boosted CDF, LightGBM quantiles, a
Gaussian-mixture MLP, quantile forest, Normal-CRP NGBoost and convex curves.
`ChronologicalCDFStudy` compares common rows/features with purged training,
held-out calibration and later annual evaluation. With `$DSKIT_GROUP_WORKERS`
above 1 (ADR-0236 amendment 3) it fits its groups in that many spawned
processes and writes exactly what one process writes; pooled models keep one. Its JSON configuration names
all estimators and budgets; it is not a serving or trading artifact contract.
ADR-0190 extends this same pack with fixed-degree Student mixtures, configurable
MLP trunks, optional one-hot-routed heads, and pooled train-only preprocessing.
`CDFHyperparameterStudy` delegates fitting to that study and adds JSON-declared
search/select/evaluate/report partitions. It freezes development-only choices,
checks exact paired identities/cells, and requires hash-pinned, atomically
completed artifacts. Student log-return models support bounded payoff research,
not finite unbounded price moments. Public Gaussian defaults remain unchanged.

ADR-0211 adds `TorchCDF` in this pack: JSON `encoder` selects `mlp`
or `gru`; GRU `sequence_indices` lists oldest-to-newest per-step column
groups and `context_indices` partitions the remaining input columns.
`losses` declares positive `kind`/`weight` terms: global `nll`, `crps`;
local `decision_brier`, `decision_log`, `wing_twcrps` (ADR-0218). One global
and one local term are required. Optional `family` is `{"kind": "student",
"degrees": k}` (integer `k >= 3`); absent means Gaussian components.
No instrument or index is encoded in this estimator.
ADR-0236 adds encoders `lstm` (GRU's keys) and `cnn` (`channels`,
`kernel_size`, `dilations`, `pooling`), per-task heads (`head_features`,
excluded from `feature_indices`), the local term `tail_crps` (unit-weight
twCRPS = the study's `tail_crps`; `wing_twcrps` is density-normalized), and
`BoostedTorchCDF`: LightGBM on the SAME composite loss (custom objective, exact
Hessian diagonal, heads as one categorical column). Study key `tail_weight`
scores `weighted_crps = crps + tail_weight * tail_crps`, a valid
`selection_metric` that the report's paired intervals also carry.
`DecisionRegionScores` consumes caller-bound threshold/weight inventories;
the domain adapter owns the source clock and listed-wing eligibility.
Local loss means divide by eligible rows, while global terms use all rows.
Minibatch local sums use the full training eligibility fraction, so sparse or
empty eligible batches cannot silently dilute the configured local weights.
`wing_twcrps` is the indicator-weighted CRPS over the condor wings, read from
each record's existing `intervals` (no extra key): the put side (high <= 0) and
call side (low >= 0) each take half the mass, uniform on the union of their
intervals; the body and outer tails get none. Endpoints must be listed
thresholds, intervals may not straddle zero, and thresholds and intervals are
both empty (a null date: global terms only) or both not; wing consumers refuse
otherwise. `DecisionRegionScores.wing_score` is the matching metric.

For decision HPO, set `experiment.selection_metric=decision_strike_brier`.
`study.wing_metrics=true` (needs `decision_context`) adds `decision_wing_twcrps`
to scores, equal-cell skill, paired intervals and Torch telemetry, and allows it
as `selection_metric`; mixtures integrate by Gauss-Legendre cut at the outcome
and component means, grid curves exactly, other curves within 1e-3 relative.
The standard search/select/evaluate/report CLI freezes development selection
before later evaluation. `study.decision_acceptance` declares interval blocks,
minimum local skill lower bound, and maximum equal-cell absolute local bias
increase. This gate uses decision regions only; global/tail/constructed-wing
metrics remain diagnostics. Counts retain total, eligible, excluded, threshold
and date denominators. Final training/calibration/validation composite losses,
components and local skill are recorded in `counts.json` per reported group
slice, using the actual reference model and its own fitted preprocessing. Full
pooled fitting populations remain in each model's `_fit` counts. Training mini-batch
curves are labelled composite, never NLL. All acceptance remains descriptive.

ADR-0223: `study.fold_table` (`path`, `sha256`, `holdout_start`, `cal_n`, `roles`)
replaces `years`/`development_end` with a pinned `rolling-origin-plan` table: one
refit per fold, the last `cal_n` train dates calibrate, `label_reaches` purges,
a row at or after `holdout_start` refuses, and scores carry `fold`. HPO derives
its partitions: search, selection and the `development` evaluation use `warmup`
folds only, `later` uses `scored` folds. `MixtureMLPCDF`/`TorchCDF` `patience`
(int >= 1) watches the calibration-slice objective, restores the best weights and
is the only exit: `epochs` becomes a ceiling and reaching it raises.
`TorchCDF` also takes `feature_indices` (ADR-0224; absent = all columns): the subset
is cut before the encoder, so GRU indices are positions within it.

The **`runs`** verb (`runs.py`, tier-1 stdlib, no tracking server) is the
cross-run view:

```bash
python -m dskit.pipeline runs [--root DIR] [--metric NAME]... [--param PATH]... [--limit N]
```

One row per run, newest first, from the **structured records** — never
`report.md`. What the table cannot show it prints beside it: skipped non-run
directories, the `--limit` count, and `notes` naming every measurement
recoverable only as text (a diverged `inf`, a truncated record). A `--metric`
or `--param` **no** scanned run reported (or declares) is refused, never
rendered as a confident column of blanks.

**`predictions.py`** is the row-level companion (ADR-0064): a score node
streams every scored validation row — timestamp, series, fold, horizon,
forecast, outcome, benchmark — to one compact parquet file per run
(`PredictionWriter`), and `read_prediction_series` reads it back. A mean
cannot be unpacked into rows, so any test that needs the rows (a pooled
forecast-comparison t, a calibration slope, a per-timestamp correlation,
a scramble null) needs this file to have been written while the run
happened.

**`ordering.py`** and **`attempts.py`** are what read those rows back
(ADR-0068, ADR-0069), behind the `ordering` and `bar` verbs:

```bash
python -m dskit.pipeline ordering <walk summary dir>
python -m dskit.pipeline bar <walk summary dir>... [--registry PATH] [--boot B]
```

`ordering` measures a forecast's SIZE and its ORDER apart: a
Mincer-Zarnowitz calibration slope per fold (near 1 means the predicted
magnitude is usable; near 0 means at best the rank is), and a rank
correlation computed WITHIN each instant across series — which is a
different number from the pooled `(name, time)` correlation, and both
print under names that cannot be confused. A cross-section thinner than
`USABLE_NAMES` comes back marked unusable with its name counts attached,
and can never pass.

`ordering.clustered_calibration_slope` is the same slope for rows that are not
a time series (books, trades, names): a one- or two-way cluster-robust band
(CR1, Cameron-Gelbach-Miller two-way, Student-t on the fewest clusters minus
one). The `ClusteredCalibrationSlope` node (`kinds_stats.py`, by import path)
runs it per declared group. `stats.student_t_critical` (moved here from
`mean_interval`) is the one two-sided t quantile.

`bar` raises the mark for the many attempts behind a result: an
`AttemptRegistry` counts every cell ever scored, and `max_bar`
resamples every cell in one outcome unit's family together under one
sign-flip coin per trading SESSION (never per row — a session moves
every overlapping label with it), taking the 95th percentile of the
best-of-all-cells statistic as the pass mark, floored at a t of 3.0. It
composes with the skill rule and never replaces it. The expensive
scramble — refitting ~100 walks with the label days reshuffled — is a
documented seam (`TIER2_SEAM`, `tier2_plan`, `tier2_verdict`), not a
thing this runs.

**`false_signal.py`** turns that same evidence shape into one number per
signal (ADR-0152): `SignalEvidence(statistic, [nulls])` — exactly
`tier2_verdict`'s pair — becomes `pi_hat`, the probability that this signal's
apparent edge is nothing, through a Storey null share over a Grenander
density. The family is a `FalseSignalEstimator` subclass supplying three hooks
(`fit` / `null_proportion` / `density`); `estimate` is a template
`__init_subclass__` will not let a member override, and
`register_false_signal_estimator` brings your own family the way
`register_correction` brings your own correction.

It returns a second number, `pi_widened`, and **that number is not a
confidence bound.** It is the same ratio re-read with its two binomial inputs
pushed to their Clopper-Pearson limits: it prices the Monte-Carlo error of a
finite scramble and the binomial error of the null share, and it does NOT
price the error of the density fit, which sits in the denominator and
dominates. Measured against a known two-groups truth with fully independent
signals, `P(pi_widened >= true local fdr)` is 0.53–0.82 against a 0.95
nominal, and raising `widening_level` to one-in-a-million still does not reach
0.95. A `slow`-marked test ships that measurement. Use it as a sensitivity
reading, not as the `pi` in a chance constraint.

Registered kinds (`DEFAULT_NODE_KINDS`, importing `dskit.pipeline`):

| Kind | Role | Does |
|---|---|---|
| `filter` | transform | keep records passing `where` clauses / instrument list |
| `event-grid` | transform | keep records on a declared `asof_ms` period/offset grid |
| `derive` | transform | add one declared field per record via `when`/`value` cases (no expression language — deliberately) |
| `concat` | transform | merge record streams into one |
| `join` | transform | attach keyed lookup rows to records |
| `groupby` | transform | one record per group of declared `keys`, carrying declared `aggregates` over a closed op table (ADR-0086) |
| `keyby` | transform | a record stream -> the `{key: value}` side table `join` reads; one field each, a repeated key refused unless `allow_fanout` (then lists) — ADR-0086's deferred pivot, landed by ADR-0182 |
| `weekday-onehot` | transform | 0/1 weekday columns from one ISO `date_field` (`weekdays` default all seven, `baseline` tags all-zero); an uncovered weekday or bad date raises; `counts` per weekday (ADR-0214) |
| `holdout-cut` | transform | lock the last `ceil(fraction x dates)` dates as the holdout and purge dev rows whose label reaches it; emits dev rows + dates-only `metrics` (ADR-0215) |
| `rolling-origin-plan` | transform | count-sized rolling-origin folds over the dev dates; the oldest `warmup_folds` are `warmup` (all selection), the rest `scored`; refuses rows on/past `holdout_start`; every knob required (ADR-0215) |
| `attach-by-identity` | transform | a table keyed by SEVERAL fields (`identity`) -> declared column families onto a stream: exact column contract, agreed fields, per-field `withheld_fields`, explicit nulls with `_reasons`, `summary` and `provenance` (ADR-0217) |
| `family-availability` | transform | declared field families -> per-date yes/no flags, per-family summary, dates-per-family-subset counts (superset sum, no 2^n joins) and cohort bounds; `require` conditions and `_missing`/`_age` companions by suffix params (ADR-0226); `admit {min_rate}` adds an `admission` port (rate/required per family, `admitted`) and a `complete` date flag; a `{"flag": col}` family reads an earlier yes/no column |
| `table-file` | transform | load a digest-verified keyed table (refuses drift) |
| `table-write` | report | write a table atomically, never clobbering |
| `records-write` | report | write a record stream as canonical newline-JSON, atomically, never clobbering; the bytes' digest in `metrics` (ADR-0085) |
| `event-bank` | accrual | count distinct banked events per instrument |
| `eligibility` | gate | admission bar `min_events`; empty family ⇒ NO-GO |
| `banking-report` | report | the banked/in-family/gap ledger |
| `hpo-grid` | search | grid search over `"node.param.path"` via the rerun seam |
| `top-trials` | transform | top `frac` of a search ledger, resampled to `size` members with fresh seeds (ADR-0052) |
| `standardize` | fitted_transform | centre/scale declared features on `fit_split`'s statistics |
| `apply-transform` | transform | project a second stream through a wired fitted carrier |
| `validate` † | score | model-vs-baseline per-record loss on a declared split |
| `stat_test` † | stat_test | per-instrument cluster bootstrap (`method`: plain \| studentized bootstrap-t) + family correction; weighted corrections take a `weights` input |
| `run-report` † | report | renders stage evidence to `evidence.json`/`.md` |

† **owned**: documents may not substitute these kinds with their own class —
the toolkit's statistics are not swappable by config.

Forecast-vs-mean **no-information** (ADR-0057) is a function in `stats.py`,
not a third `stat_test` method: `no_information_test(y, yhat, mu=, lags=)`
then `max_informative_horizon` over increasing `h`. One series; `lags` is
overlap in observation steps. `newey_west_mean` and `across_fold_t` (every
t-test here that is not a bootstrap) share ONE no-variance rule: a series
whose spread is at most `stats.NO_VARIANCE_RTOL` times its largest magnitude
is constant to float noise, so its `t` is `None` (never a ~1e16 artifact) and
the sign of the mean sets `p_value`. `NeweyWestInterval` (`mean_interval.py`)
inherits the rule: a float-noise-constant sample is refused ("no spread") like
an exactly constant one, never bracketed a few ulps wide.

`event-grid` requires integer `period_ms > 0` and
`0 <= offset_ms < period_ms`; it preserves order and keeps rows satisfying
`(asof_ms - offset_ms) % period_ms == 0`. Missing/non-integer instants drop.

**Fitted transforms are a family, not a kind** (`fitted.py`, ADR-0040). A
transform that LEARNS — a scaler's means, a selector's surviving columns —
cannot live with the pure transforms, whose causality guard depends on purity.
So it declares `fit_split`: which split the state is learned from, refused at
plan when a FITTING document declares no splits (a `walkforward` section
counts — folds materialize their own), and checked against the sidecar when a
pinned state is restored. A serving document (`mode: "load"`) fits nothing, so
none of those plan rules apply to it. The `rows` port carries EVERY input row
transformed — applying a train-fit state to val and test IS the required
behaviour; the leak would be FITTING on them. Under a CLUSTER-KEYED cut
(`splits.kind: "random"`, or a time split on an event policy) every row must
carry a USABLE identity — `records.cluster_of` reads `cluster`, then `group`,
then `contract`, the same rule and the same vocabulary the feature rows are
built with — or the fit is refused: an absent or unusable id (`""`, an int)
hashes like every other, so those rows land in one bucket, which is the whole
stream. Under a TIME cut the frame's OTHER half is what is read, so a row whose
declared `order_field` carries something the cuts cannot compare (a string
timestamp) is refused by name rather than dying inside the assignment. A search
`space` may not address the role at all: every knob the base declares re-aims
what the state learned from, and a trial's override is never plan-checked — so
`{"scaler.fit_split": ["train","val","test"]}` would fit a trial on the very
split its objective scores. A member's
own row rule (`row_problems`) is asked on BOTH doorways — its own stream and
the second stream an `apply-transform` wires its carrier to — and `standardize`
refuses a declared feature that NO row of either stream carries, because a typo
is an error, not an identity transform. It refuses one declared TWICE at plan
for the same reason: the state would cover it once, and the load-mode rerun of
that same document would then blame the artifact for a typo in the document.
Write a member by implementing two methods:

```jsonc
"scaler": {
  "uses": "standardize",
  "inputs": { "rows": "$window.records" },
  "params": { "fit_split": "train", "features": ["ret_lag_0", "ret_lag_1"] },
  "notes": "Fit on train only; every row is emitted, scaled by the train state."
}
```

**Feature SELECTION is a member of that family** (`FeatureSelector`, ADR-0042),
so the leakage rules above are inherited rather than restated: fitting sees the
declared split and nothing else. Subclasses implement ONE hook,
`surviving_features(rows, params) -> names`, and the base owns the rest — the
state IS the surviving column list (a JSON sidecar artifact, so serving projects
the identical columns in the identical order), `apply_state` drops only the
REJECTED candidates (the label, the instant and the cluster id are not features
and must ride along), survivors come back in the order the document DECLARED its
candidates (a tie must not order by whatever the library returned), and `metrics`
carries `n_candidates`/`n_selected`. A fourth output, `features`, is what makes
it composable: the surviving list cannot be written into a document — it is the
fit's answer — so the model below reads `"features": "$select.features"`.
A member needing more than rows (importance off a fitted net) declares an input
port and reads it with `wired(port)`.

```jsonc
"select": {
  "uses": "sklearn-select",
  "inputs": { "rows": "$window.records" },
  "params": {
    "fit_split": "train",
    "features": ["ret_lag_0", "ret_lag_1", "spread"],
    "selector": "sklearn.feature_selection.SelectKBest",
    "selector_params": { "k": 2 },
    "score_func": "sklearn.feature_selection.mutual_info_regression",
    "label": "y"
  },
  "notes": "Chosen on train rows only. The model below reads $select.features."
}
```

`libs/` packs register nothing by import; use their kinds via
`register()`/`--adapter` or reference classes by import path:
**sklearn** `sklearn-fit`/`sklearn-predict`/`sklearn-select`/`sklearn-segment` (the document names
the estimator, and the SELECTOR the same way — `selector` plus the two arguments
no JSON block can hold, `estimator` for a wrapper selector and `score_func` for a
univariate one, each a dotted path; ADR-0042 —
so a search space over `model.estimator` IS a model sweep, with no per-model
classes: `examples/pipeline/model-sweep.json` plus the pack docstring's
estimator table; `examples/pipeline/selection-demo.json` is the selector
cookbook — fit on train, then sweep two estimators that read
`$select.features`; `lightgbm.LGBMRegressor` joins via the `lightgbm` extra
(its pack, `libs/lightgbm.py`, is only the ADR-0181 volatility-scale rung); `write_bundle`/`load_bundle`/`EstimatorBundle` (ADR-0114
Phase 2) are a PLAIN VALUE API, not a node kind — one joblib file plus one
JSON manifest for a caller-named, ORDERED mapping of many fitted estimators
("heads"), hash-verified the same S2-A way as the single-estimator artifact
but over the whole manifest, plus a deterministic prediction-fixture
checksum replayed at load so a restored head that does not reproduce
write-time beliefs refuses even when the on-disk bytes are untouched;
`SklearnExpandingRefit` (ADR-0264, a `transform` by import path, no kind name) refits a
fresh estimator per `block_ms` block on rows whose `known_field` precedes the block and
writes the out-of-sample prediction back as `output_field` plus `<output_field>_status`;
`fits.json` records each fit; `sklearn-segment` (ADR-0160) is the pack's one CLOSED catalog —
`kmeans`/`minibatch_kmeans`/`birch`, not an arbitrary import path — because
it persists EXTRACTED centers and labels as JSON rather than a pickled
model, fits on `train` alone behind two literal-`"train"` gates, labels every
row `segment` plus a canonical-state `segment_model_id`, and reports no
cluster score, so nothing here supplies a search an objective to rank
segmentations by);
**torch** `torch-train`/`torch-predict` (DECLARED, ADR-0025: the document
names the `nn.Module` class — no subclass, validated at plan time) +
`torch-linear-train`/`torch-linear-predict` + `TorchTrain`/`TorchPredict`
bases (`build_module` hook; optional `monitor` selects the checkpoint —
the best epoch's weights restore before persist/serve, ADR-0035) +
`torch-importance` (feature selection by input-gradient sensitivity: it ranks a
net someone else fitted, wired in on the `signal` port, and trains nothing
itself); **torch_ts** `torch-ts-train`/`torch-ts-predict` (ADR-0041: one
pair over an `arch` registry — DLinear/NLinear/MLP/LSTM/GRU/attention/TCN/
CNN1d/PatchTST — `torch.py` stays byte-identical);
**sb3** `sb3-train`/`sb3-policy`/`sb3-eval`/`sb3-eval-episodes`
(ADR-0028: the document names the RL algorithm AND the gymnasium env class;
artifacts are hash-pinned. `sb3-eval` answers the two scalars a SEARCH wants
via SB3's own `evaluate_policy`; `sb3-eval-episodes` (ADR-0160) rolls bounded
episodes itself and keeps the ordered per-step record an AUDIT wants, as a
`JsonArtifact` beside seven flat metrics — its `split` narrows to
`val`/`test`, because persisted evidence of held-out performance is not a
scalar a search may read from any split); **matplotlib** `mpl-figure` + `FigureNode` base
(ADR-0029: declared line/scatter/bar/hist marks over a row stream → a PNG
artifact); **transformers** `transformers-fit` (declared)
+ `transformers-tiny-fit`/`transformers-predict` + the pretrained doorway
`transformers-encode`/`transformers-classify`/`transformers-forecast`
(ADR-0083: weights are an onboarding ACQUISITION — the `huggingface`
connector's WORM snapshot, ADR-0082 — pinned by manifest hash through
`root`/`snapshot`/`stream`, re-verified before a byte loads; text → pooled
embedding columns or one probability column per `id2label` entry (softmax
or sigmoid by the head's own `problem_type`), and a zero-shot forecast
`signal` restored from the snapshot's own `architectures` — the baseline a
bespoke model must beat. The forecast kind's default hooks fit models whose
forward takes `past_values` alone and returns `prediction_outputs`
(PatchTST, PatchTSMixer); anything else refuses at load, by name, and is a
subclass supplying `build_model`/`forecast`. Never a hub name); **kronos**
`dskit-kronos-hidden-state` (ADR-0102: a clean source revision plus
separate tokenizer/model WORM snapshots produce upstream-normalized causal,
session-local hidden states on a declared scoring lattice; one verified cache is reusable
by multiple downstream heads; never a hub name at run time); **optuna** `optuna-search`
(categorical lists AND `{"low", "high"[, "log"][, "int"]}` continuous ranges;
`hpo-grid` keeps refusing ranges — enumerating an interval is meaningless);
**pyomo** `pyomo-budgeted-select` + `PyomoSolve` base (`build_model`/`extract`
hooks); **jump** (ADR-0328) `jump-budgeted-select` + `JumpSolve` base
(`payload`/`extract` hooks; JuMP builds and solves in a long-lived Julia subprocess,
`JuliaWorker`, speaking JSON lines, one per launch command per process so walk-forward
folds share it; the pack imports and plans with no Julia; the solve record is the pyomo
`SolveRecord`; protocol v2 adds live models, `LiveModel` handles to update, fix, free,
warm-start and re-solve in place, with a `Timings` block whose `path` shows every
rebuild, and opt-in re-use in `run()` via `_PERSISTENT_MODEL_REUSE`; a `DataContract`
read from the worker's `describe` checks every `open`/`update` before sending and its
digest after; arrays past `arrow_threshold` cross as Arrow files in a per-worker scratch
directory, pyarrow imported only then; `LiveModel.search` runs a search registered in
the worker, Python holding none; the worker is `julia/DskitJuMP`: every op, Arrow
references read and sha256-checked, the `Search` seam with `fix_and_reoptimise`; one
conformance class runs the same scenarios on the fake and the real worker, and
`tools/jump/benchmark.py` times build, update and solve against pyomo; batch entry
(ADR-0328 amendment 2): `JuliaRun` and `python -m dskit.pipeline.libs.jump plan|run
CONFIG` hash a JSON run config, check `boundary.read_bound` and every manifest against
`DEVELOPMENT_SEAL` and every `{path, sha256}`, write `launch.json` and start one Julia
task, which refuses without it); **boundary writers** (ADR-0334 D3, addendum 1 item 5):
`libs/parquet.py:write_arrow_file` is the one atomic Arrow IPC table writer (the jump handoff
uses it) and `ArrowBoundaryFile(spec, read_bound, cells)` writes one declared boundary table plus
its manifest, refusing any bounded date at or past the bound; `libs/boundary_writer.py` holds the
`BoundarySource` hook (`window`, `calendar`, `frames`, `authorisation_problems`),
`SyntheticSource`, `AuthorisedReaderSource`, `SessionCalendar` (the only object that dates a
session, d* included), `AvailabilityRule`, `BoundaryWindow`, `RealDataAuthorisation`, the table
files (`MixtureForecastFile`, `SettlementFile`, `SessionFile`, `BookFile`) and `ChainBoundary`,
which writes one window and counts `deferred_past_bound` and `carried_forward`; **numpy** registers no kinds — subclass `ArrayMap`/`ArrayFeatures`
(or the concrete `ReturnWindows`) and wire by import path. Heavy imports live
inside `run()` — the tier rule.

The numpy pack's lifting is DECLARED (ADR-0040): `group_field`, `order_field`,
`fields` and `max_gap` on both doorways, plus `carry_fields`,
`require_fields` and `drop_incomplete` on `ArrayFeatures`, each read through a
public accessor a subclass may override — and **an override must narrow that
knob out of `_PARAMS`** (`narrow_params`), which the pack refuses at
construction if you forget. That refusal reads the MRO, not a list of knob
names, so it covers knobs your own subclass invents too. `max_gap` splits each
ordered group into
gap-free SEGMENTS before any offset arithmetic, so no lag, lead or return
spans a session boundary; absent, there is one segment per group and the
behaviour is what it always was. `HorizonLogReturn` (a cumulative
forward log-return label, declared lookahead) and `RealizedVolFeatures`
(trailing realized vol at several windows) are ADR-0168's members.
`ReturnWindows` composes the vectorized ops
(`lag`, `lead`, `log_return`, `pct_return`) into lags plus a forward label,
and a forward-reading column DECLARES its horizon (`lookahead_columns`)
rather than escaping the causality screen. Lags and the label share ONE
dict, so a `label_name` that IS a lag column `lag_prefix`/`lookback`
produce is refused at plan naming both knobs — a forward value sitting in
a past column is the one leak that screen cannot see, so it is made
unexpressible instead. `latest_rows` is the SERVING call —
the newest row per group with the forward columns dropped — and its "complete,
or absent" rule is UNCONDITIONAL: `drop_incomplete` governs what `run` emits,
never what serving publishes. Positions a `keep_mask` rejects are counted
(`n_dropped`) and logged, so a rule that quietly eats a stream is visible.
The build is whole-column throughout — measured against the per-row Python
chain it replaced, not asserted (`tests/pipeline_libs/test_numpy.py::
TestVectorization`).

**mlflow** is the odd pack out (see its module docstring for the whole
rationale): it ships no node kind at all, because it fills the TRACKING-sink
registry instead. Call `dskit.pipeline.libs.mlflow.register()`
(idempotent — the seam `testing.register_synthetic()` uses for the test
`memory` sink) and a document may then declare where its metrics land:

```jsonc
"tracking": {
  "sinks": [{
    "kind": "mlflow",
    "params": { "tracking_uri": "sqlite:///mlruns.db", "experiment": "my-study" },
    "notes": "Local sqlite store — serverless. Runs land with every node's params flattened to '<node>.<param.path>' keys, so you can filter by hyperparameter."
  }]
}
```

Knobs: `tracking_uri` (default `sqlite:///mlruns.db`; schemes `""`/`file`/
`http`/`https`/`sqlite`), `experiment`, `run_name`, `tags`, `connect_timeout` —
and documentation goes in the sink's own `notes` field, beside `params`, never
inside them. That list, the default and the scheme vocabulary are the THIRD copy
of values the pack owns, so they are pinned to the constants by
`test_the_readme_states_the_knobs_the_default_and_the_vocabulary`: change
`_PARAMS`, `DEFAULT_TRACKING_URI` or `_DESTINATIONS` and change this paragraph.
The default is sqlite and not the older `./mlruns` DIRECTORY for a reason: the
two directory spellings — a bare path and `file:` — reach a store that mlflow
3.x put into maintenance mode and **refuses** unless `MLFLOW_ALLOW_FILE_STORE`
is set in your environment, and this pack never opts you in. They stay in the
vocabulary for mlflow 2.x and for anyone who has opted in; on a modern mlflow
they plan clean and then raise at sink construction, carrying mlflow's own
message and leaving nothing on disk. Prefer `sqlite:` unless you know otherwise.
Another store family (postgres, say) arrives by subclassing `MlflowTracker` and
laying your scheme over `_DESTINATIONS`, which carries both the probe that
proves it reachable and whether it is a server. Skipping `register()` is fine —
spell the class instead: `"kind": "dskit.pipeline.libs.mlflow:MlflowTracker"`,
validated by the same rules. **The sink is loud on purpose**: unknown knobs, an
unreachable destination (a missing store directory, a server that refuses a TCP
connection) and a DELETED experiment all fail before the run, because the driver
deliberately SWALLOWS sink exceptions at run time so telemetry can never kill a
run — an unchecked misconfiguration would log nothing and say nothing. What is
loud but **not** fatal is a destination having a bad day: a server that accepted
the plan-time connection and is now failing, or a local store another process
holds the write lock on. That is the store's condition, not your document's, so
the sink disables itself with a logged warning and your run proceeds.
`connect_timeout` is the budget for both the probe and the sink's own mlflow
calls, so a degraded server cannot stall the run either. Nothing about tracking
touches a document's identity hash — `tracking` is excluded by name, like
`env`/`outputs`/`schedule` — so repointing a study at another store keeps its
run directory and its `$prev` series. Install it with
`pip install "dskit[mlflow]"`.

Synthetic nodes (`synthetic_nodes.py`) mirror every role for demos and tests;
they register only into private registries, never the default one.

**ADR-0243..0247 additions (all by import path; none edits an existing module):**

- `libs/parquet_series.py` (ADR-0243): `ParquetSeries(root, source, stream, relpath_template, time_column, columns)`
  reads the `{day}`-named parquet files of an onboarded stream, hashes the bytes it parses against the manifest,
  and answers `prior(instants_ms, max_age_ms)` (the last row STRICTLY before each instant, with its age). The
  `stream-manifests` data node (opt-in `register()`) fingerprints streams a transform reads by hand. A file whose
  instants are not integer epoch ms, ascending, and inside its own UTC day refuses by name.
- `libs/chain_census.py` and `libs/chain_features.py` (ADR-0265, by import path): `ChainCensus` counts a daily option-chain
  stream per root (first/last bid date, null/zero/crossed/locked shares, `iv_error` placeholder share, rows per date by year,
  non-standard strikes by month, median usable quotes, an `underlying_price` check against an optional `closes` input; an
  unrun check is listed under `summary.skipped`); `ChainDayFeatures` builds ATM and 25-delta IV, risk reversal, put-call IV
  spread, term slope, straddle ratio, half-spread over premium and OI/volume features per (symbol, date, target DTE) from NBBO
  mids on the parity forward (`OptionPriceCDF.parity_forwards`, `black76_implied_vol`); vendor greeks are not read.
- `libs/chain_events.py` (ADR-0265 node 5 / H2, Amendment 4, by import path): `ChainEventDetector` labels earnings-like events
  from the `ChainDayFeatures` table alone (no calendar): a symbol-day is an event when the front ATM IV falls by `crush_min`
  (log) and by `crush_z_min` robust sigmas against its own trailing `window` and the front-minus-back spread collapses by
  `spread_drop_min`; the realized move is an OUTPUT, never a criterion, and no score ranks events. A date where more than
  `max_market_share` of >= `min_symbols_for_guard` (>= 2) symbols fire is rejected as market-wide; one event per `refractory`
  sessions; a gap over `max_gap_days` breaks the trailing window. `event_date` is the session whose open holds the move (the
  crush shows at its close); `entry_date` = event - 3 sessions, `exit_date` = event + 1. A retrospective LABELLER, not a live
  signal. `labelled_only` emits one `detected`-flagged record per owner-supplied label (the robustness set: H2 reports detected,
  all labelled, and the difference). `ChainEventCalibrator` reports precision/recall of a rule grid against labelled dates,
  dropping rows and labels from `fit_end_before` on; it never selects. Every rule value is a required param: the frozen
  values live in the child's run document.
- `liquidation.py` (`LiquidationTax`, `HoldVsRedeploy`) (ADR-0279, by import path):
  per-row liquidation of a position from a declared rate schedule (`long` /
  `short` by an optional acquisition date, else `default_holding`; a loss is a
  negative tax only when `loss_offset` is true), then the terminal value of
  holding the gross position at `hold_return` against redeploying the after-tax
  net over `horizon_years` (1 to 100); `decision` is `exit` only when
  redeploying is strictly ahead. Optional
  inputs `hold_returns` (`{symbol: rate}`) and `redeploy_return` (a number,
  or `None` = no admissible alternative, every row holds) replace the matching
  params; a `null` `redeploy_return` param declares no alternative at all (the
  same path, source `none`). Taxes are declared per path: `terminal_tax_rate` + `basis_field`
  tax the hold path's gain once at the horizon; `redeploy_tax_rate` +
  `redeploy_tax_timing` tax the redeploy path either `annual` (a strategy that
  turns over) or `terminal`. The redeploy rate is `net = redeploy_return -
  redeploy_cost`; `annual` then takes `max(net, 0) x t` (a loss gets no
  refund); `risk_premium` (>= 0, as is the cost) is subtracted untaxed. A
  short or zero `value_field` / `net_field` (and, in `LiquidationTax`, a
  negative basis) refuses by row and field, as does any wired rate outside
  `RATE_BOUNDS = (-1, 2)` (-100% to +200%; a percent typed for a fraction, 7
  for 7%, is +700%) and a rate below -1 after costs. `LiquidationTax.as_of`
  defaults to the run's `--asof`; an acquisition date after it refuses by row and
  field. `require_number(key, what, index, row, field)` is the one numeric
  row-field reader (`active_hurdle` and `decision_outcomes` import it), and
  `MAX_COUNT = 10**6` with `check_count_param` is the one ceiling of a count
  param (`reversion_years`, `trials`, `periods_per_year`: a larger int is a
  named refusal, not an OverflowError at run). Limits, not modelled: every row is
  taxed as a taxable holding (no account type), and the hold path's dividends are
  untaxed, which favours holding.
- `active_hurdle.py` (`ActiveHurdle`) (ADR-0279, by import path): a backtest's
  per-period net returns into the deflated annual return an active strategy may
  claim, `(mean - E[max null Sharpe over trials] x sd) x periods_per_year`
  (`stats.deflated_sharpe_ratio`); below `min_dsr` the hurdle is withheld
  (`rate` is `None`, `admissible` false). `min_periods` (>= 2, required) is the
  fewest periods a series may carry; a deflated rate outside `RATE_BOUNDS`
  refuses (returns are fractions, not percent). A constant series (spread within
  `stats.NO_VARIANCE_RTOL` of its largest magnitude: its float mean carries noise, so
  its Sharpe would be a ~1e15 artifact) refuses before any Sharpe is computed. The
  arithmetic-vs-geometric gap (about half the annual variance, tens of bp to ~1
  point a year) is left to `risk_premium`.
- `decision_outcomes.py` (`DecisionOutcomes`) (ADR-0279, by import path): the
  feedback loop — each decision row's projected price growth,
  `(g - income_rate) ** elapsed` with `g = (hold_value / value) ** (1 /
  horizon_years)` (the forecast is total return, the realized side price only;
  `income_rate` is required, the document's dividend yield), against the realized
  per-share growth from a later snapshot on one date, joined on declared
  `key_fields` (account + symbol, say); `surprise` per row and by decision;
  decided positions missing later are listed unmatched, not scored. A later
  snapshot refuses on several dates or a repeated key over every row, but a
  row's value and quantity are read only when a decision matches its key, so
  an undecided short or zero-quantity row never stops the run. Per-share growth
  reads a split or spin-off as a return (not detected). It owns the public
  `annualized_growth` (a ratio's annual rate), `check_key_fields_param` (the
  `key_fields` rule) and `check_field_list_param` (the rule under it) that
  `PositionSummary` and `TaxLots` import. Optional `match_fields`
  (a subset of `key_fields`) keys the later snapshot more coarsely than the
  decisions: per-lot decisions (account, symbol, lot id) each score against their
  holding's later row, per share. The summary counts rows (`scored`, `mean_surprise`:
  one per lot) and holdings (`holdings`, `holding_mean_surprise`: one per `match_fields`
  key, a holding of many lots counting once), each also split `by_decision`. Every ADR-0279 kind answers `serving_effect` "pure".
- `tax_lots.py` (`TaxLots`, `LotPositions`) (ADR-0279, research A0004, by import
  path): trade rows (date, signed shares, price, optional signed cash) replayed per
  `key_fields` up to `as_of` into open lots by a declared `method` (`LOT_METHODS`:
  `fifo`; one `LotOrder` subclass per method orders the lots a sell consumes); a
  buy's basis is its cash (`-amount`, fees in) or `quantity x price` (a null amount:
  counted under `amount_fallbacks`; an absent key refuses); a buy whose amount is
  exactly 0.0 moved no cash (a transfer in, a gift, an award) and refuses unless
  `allow_zero_cash` (optional, default false) values it at `quantity x price`, counted
  under `zero_cash_buys` (a positive amount, or price 0.0 on such a buy, still
  refuses; `quantity x price` is the value on arrival, not the basis carried over,
  and the holding period starts at the row's date); the last lot a sell touches
  splits pro rata. A day's trades replay by `order_fields` (an execution
  time, then a transaction id); a trade ON `as_of` is replayed, a later one counted. A sell beyond the open shares (history before the
  trades, a transfer in, a short) refuses, or with `allow_incomplete` withholds the
  key's lots and lists it. `LotPositions` joins lots to a positions snapshot: each
  lot a position row (`quantity_field` = its shares, `value_field` = its share of
  the position's value, `basis_field` = its basis, plus `lot_id`, `acquired`,
  `carry_fields`) so `LiquidationTax` classes each lot by its own date. A position
  whose lots do not sum to its shares within `tolerance` (float noise below
  `QUANTITY_RTOL` is equality), or has no lots, refuses, or with `allow_incomplete`
  passes as its aggregate row (`lot_id` `<key>:aggregate`, null `acquired`); lots of
  an unpositioned key are counted; `basis_gap` per position (and `basis_gap_max`, with
  a logged warning beyond `BASIS_RTOL` float noise) checks the method against the
  broker's books: an average-cost account or a wash sale (not modelled) shows there.
  `format_lot_id` is the one lot-id spelling.
- `hold_return.py` (`MarketHoldReturn`, `BetaHoldReturns`) (ADR-0279, research
  A0001, by import path): the market's expected nominal return as named blocks
  (dividend yield + real growth + inflation + `(fair_cape / cape) **
  (1 / reversion_years) - 1`), then `risk_free + beta x (market - risk_free)`
  per symbol from a beta table, wired on the optional `betas` input (`{symbol:
  number}`, from daily bars; it replaces the hand `betas` param, which is then
  optional; a wired `None` or non-number entry refuses; the summary names
  `betas_source`, and `betas_param_ignored` (with a log warning) when a declared
  param was replaced by the wire; neither source refuses at run); a symbol without a beta refuses
  unless `default_beta` is declared. `horizon_years` (required, <= `reversion_years`,
  pinned to the decision's by the child's tests) keeps the drift from compounding
  past full reversion; any computed rate outside `RATE_BOUNDS` refuses. A
  `betas` output carries the beta each symbol was priced with.
- `kinds_flow.DateOrderedGroupBy` (ADR-0279 amendment, by import path, not
  registered): `groupby` whose `order_field` holds ISO `YYYY-MM-DD` dates
  (`document.date_problem`) instead of numbers, so `filter` (`date <= day`) then
  `last` reads each entity's latest daily row on or before a day; the registered
  `groupby` keeps its numbers-only order. `max_lag_days` with `reference_date`
  (declared together; needs `order_field`) is a staleness gate: a group whose latest
  date is more than that many calendar days before the reference, or after it, refuses,
  every such group named in one error with its latest date and lag.
- `position_summary.py` (`PositionSummary`) (ADR-0279, research A0002, by import
  path): a `HoldVsRedeploy` run reduced to a few numbers. Per position: weight,
  expected return a year `(hold_value / value) ** (1/H) - 1`, volatility and beta
  (optional `{symbol: number}` inputs; a volatility is a fraction in `[0, 10]`),
  embedded gain and tax cost of selling as shares of value, the break-even
  `redeploy_return` at which `redeploy_net == hold_net` (closed form per
  `redeploy_tax_timing`, one `BreakEvenRule` each in `BREAK_EVEN_RULES`), and the
  after-tax opportunity cost `(redeploy_net / hold_net) ** (1/H) - 1` (> 0: exit
  wins, < 0: holding wins). Output `metrics`: total value, weighted return /
  volatility (an upper bound) / beta, HHI by symbol with `effective_holdings` and
  the top weight, totals' tax cost and embedded gain, break-even and opportunity
  cost (all-exit against all-hold), exit / hold counts. The portfolio embedded gain
  nets losses; its tax cost does not unless the liquidation offset them
  (`loss_offset`). A wired table must be a mapping (`None` refuses, only an absent
  input is unwired); a beta is any finite number, a negative one legal. Redeploy
  terms restate `HoldVsRedeploy`'s through the shared
  `liquidation.check_redeploy_params`; rows read through liquidation's public
  `require_rows` / `require_number` / `require_amount`; the annual rate and the
  `key_fields` rule are `decision_outcomes`' `annualized_growth` /
  `check_key_fields_param`.
- `hold_verdict.py` (`HoldVerdict`) (ADR-0279 amendment 2026-10-28, by import
  path, role report, `serving_effect` `forbidden` like every file writer): `PositionSummary`
  rows (+ its `metrics` on the optional `portfolio` port) -> ONE markdown page: title with
  the decisions' as-of day (read from `as_of_field` on the rows, never the run's `asof`;
  several days refuse), a table per holding sorted by opportunity cost descending (nulls
  last; percentages to one decimal, beta to two, null as an em dash; verdict HOLD / EXIT,
  `n/a — no admissible alternative` when the opportunity cost is null, and then the
  portfolio's sell-all and verdict-count lines read it too), the portfolio block (its total
  is labelled with the required `universe` param, e.g. "Total value (listed equity longs)"),
  a five-line key (break-even is on the hurdle's pre-cost, pre-tax basis; expected return is
  pre-tax; embedded gain and tax to sell are shares of value).
  A row's decision must agree with its opportunity cost's sign (exit above zero; a tie holds)
  or it refuses by index. Every field name is a required param. The write is
  `RecordsWrite`'s (no clobber, atomic, `provenance` + `metrics` digest); `{run}` in the
  stem follows `RecordsWriteRun.path_problems` / `run_name`; a text cell goes through
  `runs.render_cell` (`|` escaped, a line break reads `⏎`, a long cell is cut). A rate that
  rounds to zero prints unsigned. An absent portfolio is stated, never recomputed.
- `kinds_compute.py` (`ComputeFields`), `kinds_series.py` (`StampSeriesStats`), `libs/chain_orders.py` (`ChainStructureOrders`) (ADR-0265 Amendment 5, by import path):
  `ComputeFields` adds fields from small expression trees (`field`, `const`, `text`, `integer`, `list`, `item` and add / sub / mul / div / neg / abs / log / exp / sqrt / min / max); a null or
  out-of-domain operand gives `None`, counted, never a fill, and `keep` projects rows to exactly the columns a keyed attachment demands. `StampSeriesStats` reduces `(stamp, value)` rows to one
  series per group (day, ISO-week or month bucket, mean or sum: the clustering step) and reports the mean with the Newey-West statistics, the Sharpe ratio (analytic and calendar-block
  bootstrap interval, annualised by a declared period count, a `hurdle` on the lower bound) and a paired or unpaired contrast of two groups. With `exposure_field` (ADR-0265
  Amendment 6) the statistic is the ratio `sum(value) / sum(exposure)` on one grid shared by every group (`newey_west_ratio`), and `family`
  (`alpha`, `corrections`) decides every `by` group, written one row per test to the output `tests`. `libs/numpy.py` `StampSeriesBlockTest` subclasses it
  and decides the family on the studentized circular-block bootstrap p-value of `RatioBlockBootstrap` (`block_test`: joint draws, sequential extra draws). `ChainStructureOrders` reads a daily chain and
  chooses each structure's expiry (a DTE rule or a calendar offset) and strikes (`atm`, `delta`, `max_oi`, `mirror`) with a serial-roll, every-n or days-before-expiry entry, emitting the orders
  `OptionStructureLedger` takes. `CrossSectionIC` takes a declared `sign` per measure and a `family`; `ParquetStreamRows` takes `include`, `iso_fields` and `where`; `DailyBarFeatures` takes `realized_vol`.
- `libs/chain_parquet.py`, `libs/chain_panel.py`, `libs/chain_reuse.py`, `libs/root_stitch.py` (ADR-0265 Amendment 3, by import path):
  `ParquetChainRows` reads a snapshot-export Parquet tree as the same row dicts as the gzip unit reader (column pruning, symbol
  and date predicates pushed to row groups, newest-acquired copy of a unit wins by footer windows, symbol-by-symbol order);
  `ChainPanelBuild` runs `ChainDayFeatures` root by root and writes one Parquet file per date (resumable per root, manifest last);
  `RootStitch` is the config-driven rename map (`renames`) and reuse-break map (`breaks`); `ReuseDetector` is `ChainCensus`'s
  suspected symbol-reuse table (`reuse_candidates`).
- `libs/vol_estimators.py` (ADR-0244): `VolEstimatorFeatures` emits per-bar VARIANCE (`var_rms_60`, `var_ewma_30`,
  `var_hl_60`; `column_prefix`, `bar_ms`, `close_field` / `high_field` / `low_field`), and a window holding a
  missing bar is None, never shortened.
- `fee_mechanics.py` (ADR-0245): `fee_model_from_spec({"mechanic": ..., "rounding": {"policy": ...}})`; the rate is
  an argument of each call, so a venue's fee types, rates and tick live in the project's own config.
- `binary_pricing.py` and `binary_scoring.py` (ADR-0246): price a contract on a settlement average
  (`BinaryFairValue`), then score it against the market (`BucketedBinaryScore`; `segments` + `report_segments`
  are the held-out gate, `cluster_block_s` sets the primary error).
- `kinds_run_write.py` (ADR-0247): `records-write-run` needs exactly one `{run}` in the file stem of `path`. The
  document-name half of the run-name rule cannot be checked at plan time; apply `run_name_problems(document.name)`
  in a config test.
- `binary_decisions.py` and `libs/binary_market_rows.py` (ADR-0256): read a binary-market venue's markets, quote
  bars and fee schedules (`BinaryMarketRows`, `QuoteBarRows`, `FeeScheduleRows`; every input field name is a
  required `*_field` param, every vocabulary a param), expand markets into one row per lead (`DecisionRows`), add
  the quote known at the decision (`QuoteState`) and the taker fee (`FeeColumns`, over `fee_mechanics`).
- `digital_bounds.py`, `binary_curve.py`, `libs/binary_coherence.py` (ADR-0257): executable vertical-spread
  bounds on a digital from option bid/ask (`DigitalBounds`; a strike without bracketing quotes is marked, never
  interpolated), a binary priced from any CDF curve through the existing payoffs (`CurveBinaryFairValue`), and an
  LP coherence check plus a weighted projection across linked binaries (`BinaryCoherence`; the projection is a QP, so
  `solver` must name one that solves QPs, e.g. pyomo's `highs`, not `appsi_highs`; `min_spread` in [0.01, 1], and
  every projection is certified by a duality-gap error bound, refused by name above 1e-2).
  `CurveBinaryFairValue` reads curve rows keyed by one id column; `OptionCDFPanel`'s `cdfs` artifact needs an adapter
  step first. `DigitalBounds` reads quotes as forward prices unless `discount_field` is named.
  Ids, chain keys and rights match by `binary_curve.row_key`: a non-empty str or a non-bool int (`1` is not
  `"1"`); None, an absent column or `""` is missing (`no_chain` / `no_curve`), and anything else (bool, float,
  Decimal, list, tuple, dict, date, ...) is refused by name (`bad_chain_key` / `bad_curve_key`). A composite key
  is a list of columns per side: `chain_fields` + `quote_chain_fields`, `curve_key_fields` + `curve_id_fields`,
  matched in order. A nonzero price, strike or discount below `PRICE_FLOOR` is refused. Each `DigitalBounds` edge carries a
  proven float-error bound; an edge whose bound exceeds `EDGE_MAX_ERROR` is unusable and the next farther pair is
  tried, and `crossed_band` means a crossing beyond both edges' errors. `BinaryCoherence`'s `tolerance` gates only
  the feasible verdict (legs use `LEG_DUST`); an infeasible verdict with no profitable position raises.

**ADR-0260 panel zoo (tier-2, all by import path):**

- `libs/array_panel.py`: `ArrayPanelWrite` writes one memory-mapped panel (features, `[N, H]` labels, time, group, `run`);
  `ColumnSelector` (an ablation arm is a selector), `PanelBands` (the one place fit / calibration / validation rows are cut),
  `DevicePanel` (windows gathered by row index, never stored). Labels arrive already divided by their scale.
- `libs/horizon_cdf.py`: `HorizonForecaster`, `CommonGrid` (one scoring grid; refuses a model whose levels, wings or bounds differ).
- `libs/panel_torch.py`: `PanelTrain` (encoder + trunk + `mixture` or `quantile` head, no `rows` port) returns a forecaster; optional `row_stride` / `stride_offset` train on one bar in k of the fit band (by instant; calibration, scaler and windows untouched).
- `libs/panel_torch.py`: `PanelHorizonFairValue` prices a binary contract from a forecaster's CDF at decision instants (a saved model restored from its sidecar and pinned by `state_hash`; refuses a decision the training could have seen; ADR-0262).
- `libs/panel_score.py`: `PanelScore` (flat `crps_h*`, `weighted_crps`, `rows_sha256`) plus `EmpiricalBaseline` and `EwmaStudentBaseline`.
- A lane is `PanelTrain -> PanelScore` in one `walkforward` document; `runs` tabulates every lane's flat metrics per fold.
  Run it with `tests/pipeline_libs/test_panel_zoo_e2e.py` as the worked example (3 folds, `embargo_days: 1`).

**ADR-0342 table panel (tier-2, all by import path):**

- `libs/table_panel.py`: `TablePanelBuild` streams pinned Parquet members (the `ParquetStreamRows` sources and `read_bounds`)
  into one memory-mapped flat table (float32 features, one label, a time, int64 keys; dates as epoch ms, text dictionary-coded),
  reused by identity; `TablePanel` opens it read-only; `TableRows` is the one place split rows are cut (purge, mask and a seeded
  `sample`: one draw per panel row, kept below `fraction`, included).
- `libs/table_fit.py`: `SklearnTableFit` is `SklearnFit` fed from the panel's train rows (float32, no dict per row;
  `StandardizedEstimator.fit_inplace` scales on train only; optional `sample`, recorded in the sidecar, refused on load
  mismatch and for a train score); `TableBinaryScore` reports log loss / Brier / AUC on one split
  and writes per-row `predictions.parquet` (empty `metrics`: predictions and `n` only; `carry` copies panel features into it).
  `PairedBinaryScore` (amendment 1) reads such files, one per period, under `read_bounds`: log-loss difference of two
  probability columns per period, the equal-period mean with a cluster-robust error (clusters across periods counted once),
  per `by` value, the worst quarter and a `quarter_test` (`stats.sign_flip_test`, amendment 2). Worked example: `tests/pipeline_libs/test_table_fit.py` (3 folds, then a final refit).
- `libs/sklearn.py:OffsetClassifier` (amendment 1): a binary classifier started from a per-row offset column (LightGBM
  `init_score`), predicting `sigmoid(offset + share x raw)` with the share fixed per value of a declared column;
  `SklearnFit` and `SklearnTableFit` pass `feature_names` to any estimator whose `fit` declares that keyword.
- `libs/option_probability.py` (amendment 1): `OptionProbabilityColumns` adds implied vol (`Black76Columns`, declared bisection, NaN when not invertible),
  flat and per-chain linear-smile (`SmileSlope`) exercise probabilities, a fallback flag and two clipped logits to every bounded member; no fill.

## Writing your own node

```python
from dskit.pipeline.node import Node, register_node_kind

class MyTransform(Node):
    role = "transform"                 # from ROLES; the class declares it
    outputs = ("records",)             # run() must return exactly these

    @classmethod
    def validate_params(cls, params):  # default-DENY: name your knobs, refuse the rest
        ...

    def run(self, ctx, inputs):
        import numpy                   # heavy imports go INSIDE run()
        ...

register_node_kind("my-transform", MyTransform)   # at your package's import
```

A **trainable role** — `TRAINABLE_ROLES`, today `train`/`signal`/
`fitted_transform` — subclasses `TrainableNode` instead (ADR-0038): those are
the only roles a document may give `mode`/`artifact`, and the base owns that
dispatch. `run` and `validate_inputs` are template methods:
write `run_train`/`run_load` (both required, so an incomplete trainable refuses
at construction) and, when validation differs by mode,
`validate_common_inputs` / `validate_train_inputs` / `validate_load_inputs`. A
kind that only ever loads sets `default_mode = "load"` and makes `run_train`
its refusal. **Do not override `run` or `validate_inputs`** — the conformance
bar checks both still resolve to the base, because a wrapper is where a second
opinion about `mode` regrows. `Node` itself carries `pinned_artifact`
(node-level pin → declared param → wired port, refusing a contradiction) and
`pin_port_problems`, so a non-trainable role can resolve a pin too.

```python
from dskit.pipeline.node import TrainableNode

class MyModel(TrainableNode):
    role = "train"
    outputs = ("signal", "artifact_path")

    def run_train(self, ctx, inputs): ...
    def run_load(self, ctx, inputs): ...      # restore the pin; NEVER refit
```

Reference it as `"uses": "yourpkg.nodes:MyModel"` (no registration needed) or
by kind name with `--adapter yourpkg`. Then hold your pack to the bar with the
reusable conformance suite — it wants behavioural probes, not just names:

```python
from dskit.pipeline.conformance import NodeProbe, conformance_suite
TestConformance = conformance_suite(
    registry=NODE_KINDS, probes=my_probes, expected_roles=MY_ROLES)
```

(`tests/pipeline/test_toolkit_conformance.py` is the worked example. Passing
`require_probes=False` runs structural checks only — a decision, write it down.)
Project-specific nodes belong in YOUR package — a dskit **child**, which is
the whole adapter unit (ADR-0032: never a `pipeline_<venue>` sibling, in
dskit or beside it; see `children/README.md`) — never here.

Use the [static optimization formulation](EXTENDING.md#static-optimization-formulation)
to declare and validate one optimization problem.

For a child-owned optimization model, follow [Julia programs in child projects](EXTENDING.md#julia-programs-in-child-projects).

## The legacy stage-list grammar

`PipelineConfig`/`Runner` (fixed stages `train → validate → stat_test →
optimize → backtest`) predates the node map and stays unchanged while the
migration completes; `demo` and `synthetic` drive it. Its seams still matter:
`register_transform_kind` (`filter`/`regroup` ship), `register_optimizer_kind`
(none ship), and `register_sink_kind` — the **tracking** seam: a sink factory
returns a `Tracker` (metrics destination); only the test `memory` sink exists,
registered by `testing.register_synthetic()`; real sinks (mlflow, …) register
application-side.

## Contents

```
dskit/pipeline/
├── __init__.py        public surface; auto-registers the default kinds
├── __main__.py        the CLI: python -m dskit.pipeline
├── document.py        PipelineDocument / NodeSpec / ROLES + MODES / splits + walkforward
│                      + foreach specs / refs / the foreach expansion
├── formulation.py     static optimization declarations and validator (ADR-0329)
├── formulation_build.py  writes the LaTeX and Julia of a version 2 declaration (ADR-0334)
├── node.py            Node + TrainableNode ABCs, NodeContext, NodeKindRegistry, register_node_kind
├── planner.py         document -> Plan: topo order, role rules, wire checks
├── driver.py          LOAD -> IMPORT -> PLAN -> RESOLVE -> EXECUTE -> RECORD; run dirs;
│                      run_walk_forward (one derived run per fold + summary);
│                      RunAttestation + content_identity (ADR-0119);
│                      attested_output + row_set_identity (ADR-0166)
├── stages.py          journal-backed staged DAG execution and resume
├── event_wire.py      closed shared raw-event v1/v2 wire declarations (ADR-0169)
├── trust.py           opaque capture handles + WORM lifecycle (ADR-0122/0123 F4)
├── workflow.py        manifest runner: chained pipeline steps from neutral templates (ADR-0227)
├── workflow_hooks.py  study strategies: candidate generators, stage sequence, collectors, no-gain rule (ADR-0229)
├── workflow_report.py verified report from a workflow ledger: md + html + csv, refuses on hash mismatch
├── workflow_batch.py  workflow-batch: one workflow process per lane, parallel, retry, resume, batch.json
├── workflow_rollup.py cross-lane table (csv + sortable html): skill intervals, verdict, failures
├── benchmarks.py      JSON model-zoo plan/run/paired-compare stages (ADR-0097)
├── conquest.py        per-(unit,horizon) quality gate: contiguous horizon cap
│                      over config-declared checks + slice stability (ADR-0107)
├── folds.py           BoundedFoldRunner: a walk's folds as capped child processes at
│                      the width the ENVIRONMENT declares; measure_one (ADR-0093);
│                      declared_width, the one width rule
├── release_rotation.py pure ReleaseRotationCalendar values: explicit UTC
│                      anchor/cadence/training/embargo -> bounded pinned windows
├── runs.py            reads run dirs back: scan_runs / format_runs (the `runs` verb)
├── predictions.py     PredictionWriter / read_prediction_series: every scored
│                      validation row, one parquet per run (ADR-0064)
├── ordering.py        rank vs magnitude: Mincer-Zarnowitz calibration slope,
│                      per-timestamp cross-sectional IC + its usability guard (ADR-0068);
│                      clustered_calibration_slope: one-/two-way cluster-robust slope band
├── study_protocol.py  StudyContract/ExposureRegistry: metadata plan, explicit packet controls, atomic exposure and attested results
├── attempts.py        the many-attempts bar: AttemptRegistry, session-block
│                      sign-flip max_bar, the tier-2 scramble seam (ADR-0069)
├── outcome_interval.py REALIZED-outcome uncertainty: block-conformal predictive
│                      intervals + joint scenario sets over dependent, time-ordered
│                      out-of-fold residual vectors (ADR-0155)
├── split_policy.py    split-assignment policies (record / event-open / event-close) + EventBounds
├── kinds_flow.py      filter, event-grid, derive, concat, join, groupby, keyby,
│                      weekday-onehot, attach-by-identity — record-flow verbs;
│                      DateOrderedGroupBy (by import path): groupby ordered by an ISO date,
│                      refused when stale against a reference day (`max_lag_days`)
├── kinds_banking.py   event-bank, eligibility, banking-report — the ★BANKING
│                      accrual -> gate -> ledger spine
├── kinds_split.py     holdout-cut, rolling-origin-plan — the evaluation protocol:
│                      holdout locked first, count-sized rolling folds, warm-up vs
│                      scored roles; label_reaches is the one purge rule (ADR-0215)
├── kinds_availability.py  family-availability (ADR-0226)
├── kinds_compute.py   ComputeFields (by import path, ADR-0265 Amendment 5): per-row arithmetic over declared fields, `keep` projection, text / integer / list / item; null and
│                      out-of-domain results are None and counted
├── kinds_series.py    StampSeriesStats (by import path, ADR-0265 Amendment 5): stamped values to a per-group week / month series, Newey-West, Sharpe + calendar-block
│                      bootstrap interval, hurdle, paired / unpaired contrast; Amendment 6: the ratio statistic (exposure_field), a family, the tests output
├── kinds_rank.py      TrailingRank: top-N entities by an aggregate over the trailing window (by import path)
├── kinds_run_write.py RecordsWriteRun (records-write-run): a table file, and so a published stream, named by the run; `{run}` in the path stem, `run_id` on every row (by import path, ADR-0247)
├── kinds_table.py     table-file, table-write, records-write (digest-verified keyed
│                      tables + the FileWrite base both writers share, ADR-0085;
│                      horizon-pairs: entry/settle pairs + log return, ADR-0228; one series or
│                      one per `symbol_field`, ADR-0259)
├── kinds_stats.py     owned validate + stat_test (plain + studentized bootstrap-t, corrections);
│                      CrossSectionIC (by import path, ADR-0259): per-instant rank IC of named
│                      measures across names, a benchmark partialled out, split/month summaries, drop census;
│                      ClusteredCalibrationSlope (by import path): Mincer-Zarnowitz slope of an outcome on a
│                      forecast per group with a one-/two-way cluster-robust band;
│                      QuantileSortBook (by import path, ADR-0265): per-stamp quantile long-short book of
│                      several signals, cost per side, Newey-West + block-bootstrap + one BH/Bonferroni family
├── kinds_search.py    hpo-grid + top-trials (the ctx.rerun seam);
│                      CandidateInventory, TrialLedger, OneStandardErrorSelector, SelectionRecord
│                      are generic search values (ADR-0113).
├── kinds_report.py    owned run-report (evidence.json / evidence.md)
├── fitted.py          the fitted-transform family: FittedTransform (role
│                      fitted_transform, fit/apply_state hooks, fit_split +
│                      the purity screen), standardize, apply-transform,
│                      FeatureSelector (the surviving-columns member)
├── conformance.py     conformance_suite + NodeProbe — the reusable pack bar
├── synthetic_nodes.py every role, deterministic, for demos/tests
├── libs/predictive_cdf.py offline conditional curves, pooled heads and JSON HPO (ADR-0189/0190/0191);
│                      CurveMoments: a saved curve's analytic mean/sd onto its row (ADR-0259)
├── distribution_scores.py sample-set forecast scores: CRPS, threshold-weighted CRPS,
│                      Brier at thresholds, PIT KS, Berkowitz; ScoreDistributions node (ADR-0168)
├── distribution_models.py EmpiricalLocationScale: fitted standardized-label shape,
│                      relative_scale hook (ADR-0168); ScaleModelLocationScale +
│                      LinearScaleLocationScale (log-HAR) fitted-scale rungs (ADR-0181)
├── synthetic_paths.py SynthGjrPaths: seeded GJR-GARCH-t price path, known truth (ADR-0168)
│                      SynthGbmPaths: seeded antithetic GBM paths with close and iv; SynthSmileChain:
│                      their bid/ask chain rows via VolIndexSmileQuotes (ADR-0339)
├── metrics.py         logloss / brier / squared_error / absolute_error / pinball + register_metric
├── trainlog.py        per-epoch TrainingCurve + probability metrics (logloss/brier/ECE)
├── stats.py           cluster bootstraps (plain, studentized-t); correction
│                      registry (bh / bonferroni / none / weighted-bh) +
│                      register_correction; no-information vs mean
│                      (Clark–West HAC + sequential h*, ADR-0057); P&L series
│                      summaries lower_tail_mean (empirical CVaR) + max_drawdown;
│                      sharpe_ratio (n + CI), PSR, DSR, profit_factor, payoff_ratio;
│                      expanding_percentile (look-ahead-free mid-rank, ADR-0194) +
│                      expanding_quantile (look-ahead-free running quantile, linear
│                      interpolation, ADR-0196)
│                      NO_VARIANCE_RTOL: newey_west_mean / across_fold_t report t None
│                      for a spread within that fraction of the largest magnitude
│                      (ADR-0195; the ONE owner of the float-noise no-variance rule)
│                      CalendarBlockBootstrap + EdgePaddedCalendarBlockBootstrap:
│                      calendar-day block resampling, one `_blocks_for` hook (ADR-0258);
│                      sample_quantile (interpolated quantile of a whole sample, ADR-0265)
│                      student_t_critical / student_t_sf (the one Student-t quantile and tail)
├── binary_pricing.py  fair value of a binary contract that settles on an average: AveragedLognormal law,
│                      Above / Below / Between payoffs, BinaryFairValue node (by import path, ADR-0246)
├── binary_curve.py   CurveSurvival + CurveBinaryFairValue: price a binary from any CDF curve's knots; row_key + fields_key, the one id/chain/right key rule: str or non-bool int scalars (by import path, ADR-0257)
├── digital_bounds.py executable vertical-spread bounds on a digital (DigitalBounds; per-edge proven float error, EDGE_MAX_ERROR, PRICE_FLOOR) + quote_problems (by import path, ADR-0257)
├── binary_decisions.py DecisionRows (one row per market x lead; I, E = I + lag, tau) + QuoteState (the
│                      quote bar that ended by I, age-capped, never carried forward) + the shared binary-market
│                      column names (by import path, ADR-0256)
├── binary_scoring.py  BucketedBinaryScore: model vs market Brier / log-loss, take-rule profit, a
│                      settlement-cut held-out gate, cluster-robust errors (by import path, ADR-0246)
├── liquidation.py     LiquidationTax + HoldVsRedeploy (by import path, ADR-0279): per-row liquidation tax from a declared rate schedule and
│                      holding class, then hold-the-gross vs redeploy-the-net terminal values over a horizon, both liquidated and taxed at the
│                      horizon when `terminal_tax_rate` is declared; `hold_returns` / `redeploy_return` input ports (wired rates held to `RATE_BOUNDS`, -100%..+200%);
│                      short / non-positive rows refuse; annual redeploy tax on a positive net rate only; decision `exit` only when redeploy wins;
│                      owns the shared row readers (`require_rows` / `require_number` / `require_amount`) and `check_redeploy_params`;
│                      `MAX_COUNT` (10**6) + `check_count_param`: the one ceiling of a count param; an acquisition date after `as_of` refuses
├── hold_return.py     MarketHoldReturn (yield + growth + inflation + annualized CAPE drift, `horizon_years` <= `reversion_years`, role data) + BetaHoldReturns
│                      (risk_free + beta x (market - risk_free) per symbol from the wired `betas` input or the hand table, plus the `betas` used) -> HoldVsRedeploy's `hold_returns` port (by import path, ADR-0279)
├── active_hurdle.py   ActiveHurdle (by import path, ADR-0279): a backtest's per-period net returns -> (mean - E[max null Sharpe] x sd) x periods,
│                      deflated Sharpe as the pre-registered admissibility bar (rate None below min_dsr), declared `min_periods` floor -> HoldVsRedeploy's `redeploy_return` port;
│                      a constant series (spread within `stats.NO_VARIANCE_RTOL`) has no Sharpe and refuses
├── decision_outcomes.py DecisionOutcomes (by import path, ADR-0279): an earlier run's hold forecasts against a later snapshot, per-share
│                      projected price growth (total growth less `income_rate`, pro rata) vs realized growth, surprise by decision; the hold side's own score;
│                      only decision-matched later rows are value-checked (structural refusals cover all)
│                      owns `annualized_growth` (ratio -> annual rate) + `check_field_list_param` / `check_key_fields_param` (the field-list rule); position_summary and tax_lots import them;
│                      `match_fields` keys the later snapshot by holding when decisions are per lot; the summary counts rows (lots) and holdings apart
├── tax_lots.py        TaxLots + LotPositions (by import path, ADR-0279, research A0004): trade rows -> open lots per key by a declared method
│                      (`fifo`; a `LotOrder` per method), an oversell refuses or withholds the key (`allow_incomplete`); lots joined to a positions
│                      snapshot, each a position row valued pro rata, reconciled share for share (else refuse or the aggregate row), `basis_gap` (+ `basis_gap_max`,
│                      a warning beyond `BASIS_RTOL`); a day replays by `order_fields` (time, id); a null buy amount falls back to quantity x price, counted
│                      (`amount_fallbacks`); a zero-cash buy refuses unless `allow_zero_cash`, then quantity x price too (`zero_cash_buys`)
├── position_summary.py PositionSummary (by import path, ADR-0279, research A0002): decision rows -> per position weight, expected return,
│                      volatility, beta, embedded gain, tax cost, break-even return (closed form per tax timing), opportunity cost; portfolio metrics
│                      a wired table must be a mapping (None refuses; absent = unwired); betas unbounded, volatilities in VOLATILITY_BOUNDS
├── hold_verdict.py    HoldVerdict (by import path, ADR-0279 amendment 2026-10-28): summary rows + portfolio metrics -> one markdown verdict page per run
├── edge_reliability.py SettledBefore (strictly-before admission gate over label_reaches, data-rights window), ReliabilityBuckets (24 fixed-edge buckets), LinearEdgeState (r = a + b e from running sums, expanding or decayed, one- and two-way cluster sandwich), PartialPooling (shrunk per-bucket lines and through-origin weights), NameAdjustment (shrunk per-name offset on frozen bucket-only residuals), EdgeCalibrationMap (frozen map at one decision date), TrailingRegime (name volatility vs its own trailing median); ADR-0311 stages 1-2
├── libs/edge_walk.py  EdgeReliabilityWalk (by import path): the walk-forward replay over four states with on-disk pending shards, checkpoint/resume and a written-file manifest; six abstract hooks (ADR-0311 stage 3)
├── fee_mechanics.py   venue-neutral fee mechanics: FeeModel + RoundingPolicy ABCs, ProbabilityQuadraticFee,
│                      ZeroFee, CeilToTick, a JSON spec; no venue table, rates are call arguments (ADR-0245)
├── option_pricing.py black76 (European on a forward) + black76_delta (its
│                      forward delta, ADR-0193) + VolIndexSmileQuotes:
│                      proxy leg bid/ask from a vol-index close, IV clamped
│                      to [floor, ceiling], a smile that dips below zero refused
│                      (ADR-0182 tier placement); black76_implied_vol: the vol that
│                      reprices a price, None outside the model's range (ADR-0265);
│                      VolIndexSmileQuotes.quote_pair: put and call of one strike in one call, equal to two quote calls
├── option_exposure.py ParityForward, LegGreeks, BookGreeks, StockEquivalent, StaticDeltaHedge, CellAttribution, ExposureSnapshot, fit_betas (ADR-0310): chain-implied forward,
│                      spot-term Greeks per book, delta-equivalent stock vs residual P&L split, static delta-hedge P&L (costs, short borrow, dividends; params required), per-cell shares, beta-weighted exposure by DTE bucket;
│                      BookGreeksReport (kind book_greeks_report, by import path): composes all of them over books/quotes/bars via four hooks (_load_books, _load_quotes, _cell_key, and the optional _hedge_dividend);
│                      option_pricing also gains black76_gamma + black76_theta (per year, forward fixed)
│                      ADR-0337: ImplementationAttribution (six-part P&L identity, refused beyond tolerance)
│                      ADR-0317: ReverseStress (the largest declared market move that breaches no funding loss limit on any session) and NameShare (the largest name's share of a total)
│                      ADR-0310 A2 (core): ExpiryDelta (payoff-delta split), ForwardHedge (decision-sized, struck at F_fill), StaticDeltaHedge.carry_costs (the one cost rule), HardToBorrowProxy, Concentration, LegGreeks.delta_f_sh, direction_read
├── control_arms.py   ControlArms (by import path, ADR-0337): cash, fixed-size, CVaR-matched and capital-matched arms on the treatment's dates,
│                      treatment minus each with a session-block ClusterBootstrapInterval; optional AttemptRegistry record; no winner
├── dividends.py      DividendEvent, DividendSchedule, discrete_dividend_forward (ADR-0336): dated cash dividends, point-in-time `known_at`, discrete-dividend forward
├── dispersion.py     ImpliedCorrelation, DispersionCostBreakEven (ADR-0340): index-implied correlation; cost screen
├── option_structures.py leg-set algebra graduated from the index_options child (ADR-0265):
│                      structure_credit (shorts at the bid, longs at the ask), structure_payoff,
│                      structure_max_loss, leg_intrinsic, quote_defect (coded quote refusals);
│                      classify_option_strategy (post-solve anatomy/quantity labels, ADR-0276)
├── method_blocks.py   MethodBlocks, BlockSpec, DelegatedBlockSpec, NullBlock, CalibrationBlock, ExposureLimitsBlock, DEVELOPMENT_SEAL (ADR-0313 I1): the one attach owner of per-method blocks
│                      (default-deny, identity when absent, locked-id and seal refusals) and the one owner of the development seal
├── hedge_overlay.py   HedgeOverlay, NullHedgeOverlay, FixedDeltaForwardHedge (ADR-0312 A1): held-share forward-delta units
│                      (LegGreeks), one truncated net quantity per book, netted +/- margin rows, hedgeable classifier
│                      (structure_max_loss), HardToBorrowProxy, carry_costs; parity forwards are inputs
│                      DailyDeltaForwardHedge (ADR-0316): the same entry, re-struck each session by the caller; the program's
│                      expected re-hedge cost (item_cost) and the re-hedged leg's settle/mark (forward_leg_rehedged_value)
│                      (A1): seeded Brownian-bridge paths (bridges, path) and the re-hedge excess along one (path_excess)
│                      (A2): iv_source vendor_else_mid (vendor iv if quoted, else the mid-implied vol; counted leg_iv_mid)
│                      WorsePriceForwardHedge (ADR-0320): the fixed hedge struck at max(F, S) long, min(F, S) short
├── false_signal.py    per-signal false-signal probability (ADR-0152):
│                      SignalEvidence + FalseSignalEstimator ->
│                      pi_hat and a widened pi_widened (NOT a bound);
│                      GrenanderLocalFdr +
│                      register_false_signal_estimator
├── mean_interval.py   MeanEvidence + the MeanIntervalEstimator family: a mean,
│                      a dependence-aware SE and two-sided bounds; the
│                      dependence statement is required, never defaulted, and
│                      a member returns ConfidenceInterval only where its
│                      coverage was MEASURED — WidenedInterval otherwise
│                      (ADR-0151)
├── uncertainty_set.py budgeted uncertainty sets: the BudgetedUncertaintySet
│                      doorway + probability / mean / outcome members;
│                      worst_case, protection, counterpart, realizations
├── uncertainty_intake.py  the gate an uncertainty artifact passes to reach a
│                      decision (ADR-0165): UncertaintyAttestation +
│                      CoverageEvidence + DecisionDemand, and the
│                      AttestedUncertainty family whose members bind ONE
│                      artifact class to ONE estimand. Six refusals —
│                      foreign_model / post_decision / stale / uncalibrated /
│                      unknown_producer / wrong_unit, applied by the module
│                      functions admission_problems / admit_uncertainty from
│                      REGISTRY truth at use time. ProbabilityUpperBound is
│                      the bound-bearing family and no registered intake
│                      answers it. Screens fail closed for an ordinary
│                      caller; they are not a root of trust
├── records.py         MarketRecord envelope + binary / mark-to-market accounting
│                      + the weekday vocabulary and one-hot rule (WEEKDAY_TAGS, weekday_flags)
├── protocols.py       structural Protocols (DataSource, Tracker, ...)
├── env.py             env file + redacting Secrets façade
├── testing.py         SyntheticBackend, MemoryTracker, register_synthetic
├── base.py            stage-list grammar: PipelineConfig, registries, config_hash
├── runner.py          stage-list Runner (legacy)
├── features.py        stage-list stream transforms (filter / regroup)
├── io.py, resolve.py  stage-list load/save + resolution
├── registry.py        venue-backend registry mechanism (no venues ship)
├── libs/              tier-2 packs: numpy, sklearn, torch + torch_ts
│                      (ADR-0041 zoo), transformers (fit/predict + the
│                      pretrained encode/classify/forecast trio over an
│                      acquired snapshot, ADR-0083), kronos (frozen causal
│                      hidden states over two acquired snapshots, ADR-0102),
│                      optuna, pyomo, sb3, lightgbm (fitted volatility-scale rung, ADR-0181),
│                      matplotlib, mlflow (the tracking SINK pack —
│                      registers into SINK_KINDS, no node kinds),
│                      observations (the `observations` data kind over the onboarding read seam, ADR-0077;
│                      keep_values/admit intake hooks + opt-in per-class snapshot reuse, ADR-0187; ObservationUnitRows: member-order stream deduplicated by unit only, memory O(units), ADR-0265),
│                      + ObservationStreamRows (lazy projected read, by import path, for multi-million-row streams),
│                      parquet (DateBoundedParquet: projected date predicates, ADR-0248; ParquetRows: an onboarded parquet file as records, manifest-verified, ADR-0228; ParquetFrameCache: one built frame per identity, ADR-0236 amendment),
│                      bar_features (daily-bar-features, trade-bar-features: volume/liquidity, market-relative and option-trade bar features per entity and date; underlying_close writes the moneyness denominator out, ADR-0259)
│                      observation_tables (observation-tables: keyed onboarded tables attached onto a stream, exact or as-of, ADR-0226 amendment),
│                      parquet_series (ParquetSeries: many day-named parquet files of one stream, a strictly-prior as-of read; stream-manifests node; ADR-0243),
│                      vol_estimators (VolEstimatorFeatures: per-bar rms / EWMA / high-low variance with a gap rule, by import path, ADR-0244),
│                      option_ledger (OptionStructureLedger: open a leg set at NBBO sides, mark at the mid, settle or exit by a declared rule, optional Black-76 delta hedge (daily, every_n, share threshold or delta-per-contract band_delta; fee, half-spread and short borrow by StaticDeltaHedge.carry_costs, ADR-0339) or fixed forward hedge on child-supplied forwards (ADR-0312); refusals counted; by import path, ADR-0265; HedgePolicyComparison: one book under several hedge blocks on identical paths, per-policy hedge cost, P&L variance, CVaR, peak capital and closeout cost, paired differences from the unhedged and fixed-cadence arms, ADR-0339),
│                      array_panel, horizon_cdf, panel_score, panel_torch (the panel zoo: one memory-mapped panel, per-horizon CDF heads on one common grid, walk-forward lanes; by import path, ADR-0260)
│                      table_panel, table_fit (a flat table as memory-mapped arrays; sklearn-style fits and binary scores from it; by import path, ADR-0342)
│                      binary_market_rows (BinaryMarketRows / QuoteBarRows / FeeScheduleRows over the observations seam, every
│                      field name a param; FeeColumns over fee_mechanics; by import path, ADR-0256),
│                      binary_coherence (BinaryCoherence: LP feasibility + 1/spread² projection across linked binaries, a PyomoSolve subclass, ADR-0257),
│                      chain_census (ChainCensus + quote_state: per-root coverage and quote quality of a daily option-chain stream, by import path, ADR-0265),
│                      chain_features (ChainDayFeatures: ATM/wing IV, skew, term, straddle, spread, OI/volume per symbol-date-DTE from NBBO mids, by import path, ADR-0265),
│                      chain_greeks (ChainDayPositioning: vendor EOD Greeks x open interest per symbol-day, per-Greek spot powers, OI/volume ratios, counted exclusions, by import path, ADR-0273; `profiles` strike-by-expiry buckets + ChainDayDeltaSurface: vendor IV at fixed vendor deltas, vega-weighted IV, theta/vega carry, ADR-0275),
│                      kalman_spread (KalmanSpreadState: random-walk level + AR(1) deviation per pair, parameters fitted on prior-only windows at declared fit dates, expected h-session change, by import path, ADR-0274),
│                      chain_events (ChainEventDetector + ChainEventCalibrator: earnings-like events from the front-IV crush in the chain-day features, no calendar; a retrospective labeller, by import path, ADR-0265)
│                      chain_parquet (ParquetChainRows: Parquet-tree source of the chain nodes), chain_panel (ChainPanelBuild: per-date panel, resumable per root), chain_reuse (ReuseDetector), root_stitch (RootStitch: renames + reuse breaks), by import path, ADR-0265 Amendment 3
│                      chain_orders (ChainStructureOrders: expiry + strike selection by atm / delta / max open interest / mirror from a daily chain, orders for the ledger, by import path, ADR-0265 Amendment 5); ParquetStreamRows takes `include` / `iso_fields`; DailyBarFeatures takes `realized_vol`; QuoteBook is chain_features' public quote book
│                      cdf_grid_methods (GridCDFMethod: one forecaster per fold on a declared CDF grid from a scored-rows parquet by pit_map / linear_pool / best_component / binary_gbm / beta_pool / quantile_average (level_bands, weight_features) / location_scale kinds, optional feature_source {path, sha256, keys} joins extra feature columns onto the scored rows for binary_gbm features, location_scale features and quantile_average / linear_pool weight_features (one mixin, _FeatureSourced), learning rules fit_band / prior_validation / rolling (refit_days blocks), optional half_life_days recency weights, components joined from other scored-rows files, grid twCRPS, paired tables with date and group clustered errors, by import path, ADR-0276)
│                      cdf_faults (FeatureFault + StaleFeatures / MissingFeatures / ScaledFeatures; ForecastFaultStudy scores one restored CDFExperiment fit again on altered inputs, no refit, statistics only, required `sealed_from`; by import path, ADR-0317)
├── README.md          this file
├── EXTENDING.md       extension points + gotchas (the seams, and what bites)
└── CLAUDE.md          agent orientation
```

Tests: `python -m pytest tests/pipeline -q` (tier-1 + purity gate),
`tests/pipeline_libs -q` (tier-2 packs, importorskip per library).
ADR-0243..0247 suites: `tests/pipeline/test_{binary_pricing,binary_scoring,binary_contract_e2e,binary_contract_pins,fee_mechanics,fee_mechanics_pins,kinds_run_write}.py`,
`tests/pipeline_libs/test_{parquet_series,parquet_series_guards,vol_estimators,vol_estimators_golden}.py`
ADR-0260: `tests/pipeline_libs/test_{array_panel,horizon_cdf,panel_score,panel_torch,panel_zoo_e2e}.py`; ADR-0262: `tests/pipeline_libs/test_panel_fair_value.py`.
ADR-0342: `tests/pipeline_libs/test_{table_panel,table_fit}.py`.
(the `*_golden` file holds the former child's output, frozen in `golden/`).
ADR-0256: `tests/pipeline/test_binary_decisions.py`, `tests/pipeline_libs/test_binary_market_rows.py`.
ADR-0265: `tests/pipeline_libs/test_{chain_census,chain_features,chain_events}.py`, `tests/pipeline/test_option_pricing.py`.
ADR-0265: `tests/pipeline_libs/test_{chain_census,chain_features,chain_parquet,chain_panel,root_stitch}.py`, `tests/pipeline/test_option_pricing.py`.
ADR-0257: `tests/pipeline/test_{digital_bounds,binary_curve}.py`, `tests/pipeline_libs/test_binary_coherence.py`.

ADR-0213: predictive_cdf.OptionPriceCDF owns the shared parity/isotonic proxy.
ExpiryCloseLabels and OptionCDFPanel expose default-deny JSON policies and
content-addressed options, labels, curves and panel artifacts. Provider trade
closes never masquerade as quotes; future/unverified outcomes remain null.
ADR-0330: `OptionPriceCDF._support` is the one hook that chooses the strikes the
curve is built from; `InnerBlockOptionPriceCDF` cuts a chain at a gap above
`max_outer_gap` instead of rejecting it and reports `strikes_cut`.
ADR-0330 Amendment 4: `OptionPriceCDF._complete_tails` is the one hook that reads the
quantiles off the knots; `TailCompletedOptionPriceCDF` continues each tail beyond the
end strike (exponential in log return, no fatter than the curve's own decay, thinner
when the end option's price says so) and reports `tails`.

ADR-0276 adds `libs.pyomo.TransportPortfolioSolve`: joint integer actions with marginal W1 objectives, exclusive pairs, linear reserve epigraphs and shared caps; independent primal checks and a single profit solve. `libs.option_ledger.FundedOptionAccount` tracks recurring deposits, settled funding and atomic reserved-book admission. Both consume prepared data; neither reads market sources or places orders. Provably cost-bearing opposite pairs omit redundant exclusion binaries only under exact coefficient dominance checks. Approximate incumbents disclose matched-quantity cleanup and profit improvement; original solver records and independent feasibility/value certificates remain available. The portfolio uses the opt-in sparse, unbanded `WassersteinDual.attach(..., sparse=True)` representation with unrestricted adjacent potentials; default/banded attachment remains unchanged.

TransportPortfolioSolve offers feasible cash as a warm start, then returns one independently certified profit solution. It never runs a contract-count objective. Its exact final absolute/relative gap check is separate from numerical parity tolerance; unsupported warm-start backends retain cold solves.

TransportPortfolioSolve defaults to strict timeout refusal. Optional timeout_policy="return" (appsi_highs) returns non-executable diagnostics for unresolved native timeouts, including absent incumbents or bounds. Recorded replay audits any candidate and its evidence; callers decide whether to skip a decision.

Optional group_screen="lp" solves every group's own LP relaxation first (caps ignored) and leaves out groups whose relaxed optimum is within parity_tolerance of zero, which can never add more than that: the joint optimum is unchanged within parity_tolerance, the model and its certificate counts shrink, and recorded replay re-derives the same screen (so a replay needs a solver build that reproduces the screen; when every group is screened out the best one is kept so a certificate exists). Default "none" keeps historical certificates replayable. The screen needs scipy, listed in the pyomo extra.
Optional input joint_rows adds linear bounds across groups: each row names an id, terms (a group id to that group's per-action coefficients) and a nonnegative upper bound, so the summed products over the named groups may not exceed it; cash stays feasible, and the incumbent, round-trip cleanup and recorded-replay audits recheck every row. The LP screen ignores joint rows, so with them it is a candidate restriction rather than an exact reduction: a group without standalone value is excluded even where a negative coefficient would let it loosen a row for another group (a hedge), and the certificate covers that restricted program; the reduction is exact only when no screened group carries a negative joint coefficient. Omitting the key keeps older programs and their certificates identical.

Prescription bridge and funded option-portfolio amendments are canonical ADR-0278 after the wrap merge; their historical ADR-0276 references are preserved in earlier evidence. ADR-0276 now identifies the predictive strike-screen study.
