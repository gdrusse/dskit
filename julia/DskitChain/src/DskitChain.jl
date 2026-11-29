"""
    DskitChain

The Julia runtime of a declared update chain (ADR-0334). Python issues forecasts and writes
boundary files; this package owns the period-to-period updates (settle, count, map, admit,
and at solve cutoffs the solve) and all carried state. The shapes it runs (state, steps,
boundary) are generated from one declaration and target the types in `declared.jl`; the run
loop here is final, and the kernels the steps name are the only seam.
"""
module DskitChain

using Dates
using DskitJuMP: Refusal, refuse
using SHA
using SpecialFunctions: erfc, erfcinv

include("declared.jl")
include("mixture.jl")
include("cmap.jl")
include("view.jl")
include("steps_update.jl")
include("run.jl")
include("conformance.jl")

export MixtureForecast, mixture_cdf, mixture_quantile, forecast_cdf, forecast_quantile
export ThresholdMap, map_apply, map_invert
export ForecastRow, SettlementRow, Tick, ChainEnv, Tallies, Receipt, StateView
export settle!, count!, remap!, admit!, run_chain, fires, state_digest
export step!, Carried, Versioned, Keyed, AppendOnly, StateSpec, StepSpec, BoundarySpec, ChainSpec
export EveryCutoff, AtSettlement, AtSolve, AtPeriodStart, External, Local, Issued, Held, Dropped
export CarriedRetention, AppendOnlyRetention, VersionedRetention, KeyedRetention
export version, retire!, Disposition, Trigger, Owner, Retention
export RetireRule, Never, WhenSettled, WhenNoKey, mark_settled!
export ConformanceTrace, trace_start!, trace_steps!, callbacks, check_references, appended_rows

end # module
