# DskitChain

The Julia runtime of a declared update chain
([ADR-0334](../../docs/architecture/decision-log.md)). Python issues forecasts and
writes the boundary files; this package settles, counts, maps and admits them, at
solve cutoffs centres, refits the copula, draws scenarios and solves, and holds all
carried state.

```sh
julia --project=julia/DskitChain julia/DskitChain/test/runtests.jl
```

## What ships

- `declared.jl`: the types the generated state, steps and boundary files target.
- `mixture.jl`, `cmap.jl`: the mixture forecast and the correction map.
- `view.jl`, `steps_update.jl`, `run.jl`: ticks, the guarded state view, the
  kernels of steps 3 to 5a, the final run loop and the `chain` task.
- `files.jl`: bounded readers of the boundary tables, `check_chain`, `Ticks`.
- `checkpoint.jl`: checkpoints and resume.
- `record.jl`: output segments, the dated record index, `read_record`.
- `config.jl`, `tasks.jl`: the run config, the launch receipt, `Registry` (tasks,
  books, data builders, outcomes).
- `book.jl`: `ScenarioBook`, the one seam for instruments (`profit_matrix`), and the
  book registry.
- `steps_solve.jl`: the kernels of steps 8a, 8, 9 and the solve (ADR-0334 addendum
  1): the centring sample and sign test, the copula refit and its stop, scenario
  values, the configured program with its exact recompute and guard. An optional
  `settings.arms` (ADR-0338) solves several arms, programs or DskitJuMP rules, on the
  one profit matrix, each scored by the same recompute; without it the solve is unchanged.
  An optional `settings.scenarios.source` `pricing_law` takes each uniform through the
  pending forecast's own law (no map), and `settings.placebo` then runs
  `DskitJuMP.check_placebo` on a book's `reference_profit_matrix` before the arms.
- `conformance.jl`: the trace the generated conformance checks read.
- `copula_tasks.jl`: the `copula_terms` task (per-origin copula terms from a joint
  record, read under the run's read_bound) and the `copula_study` task (a seeded
  synthetic panel and the refit share), ADR-0331 amendment 1; the `copula_scenarios`
  task (one candidate fit at a cutoff on a record's cells, written as the
  `copula_dispersion` and `copula_draws` tables), ADR-0331 amendment 2.

A run starts only through the launcher: `python -m dskit.pipeline.libs.jump run CONFIG`.
