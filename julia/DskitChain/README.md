# DskitChain

The Julia runtime of a declared update chain
([ADR-0334](../../docs/architecture/decision-log.md)). Python issues forecasts and
writes the boundary files; this package settles, counts, maps and admits them, and
holds all carried state.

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
- `config.jl`, `tasks.jl`: the run config, the launch receipt, the task registry.
- `conformance.jl`: the trace the generated conformance checks read.
- `copula_tasks.jl`: the `copula_terms` task (per-origin copula terms from a joint
  record, read under the run's read_bound) and the `copula_study` task (a seeded
  synthetic panel and the refit share), ADR-0331 amendment 1.

A run starts only through the launcher: `python -m dskit.pipeline.libs.jump run CONFIG`.
