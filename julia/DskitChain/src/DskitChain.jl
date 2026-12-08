"""
    DskitChain

The Julia runtime of a declared update chain (ADR-0334). Python issues forecasts and writes
boundary files; this package owns the period-to-period updates (settle, count, map, admit,
and at solve cutoffs centre, copula, scenarios and the solve) and all carried state. The shapes it runs (state, steps,
boundary) are generated from one declaration and target the types in `declared.jl`; the run
loop here is final, and the kernels the steps name are the only seam.

A batch run starts from a JSON config through the Python launcher (ADR-0328 amendment 2):
`main` checks the launch receipt and runs the task registered under the config's `task`.
"""
module DskitChain

using Dates
import DskitJuMP
using DskitJuMP: Refusal, refuse
using SHA
using SpecialFunctions: erfc, erfcinv
using Distributions: Binomial, cdf
import Distributions
import DskitCopulas
import Random

include("declared.jl")
include("mixture.jl")
include("cmap.jl")
include("view.jl")
include("steps_update.jl")
include("config.jl")
include("tasks.jl")
include("book.jl")
include("steps_solve.jl")
include("files.jl")
include("checkpoint.jl")
include("record.jl")
include("run.jl")
include("conformance.jl")
include("copula_tasks.jl")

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
export RunConfig, setting, owned_section, check_launch, RunTask, register_task!, run_task, write_receipt
export Manifest, read_manifest, read_boundary, BoundaryTable, check_chain, Ticks
export save_state, load_state, RecordIndex, write_index, read_index, write_segments!, check_record, read_record
export ChainRun, CopulaTerms, CopulaStudy, CopulaScenarios, family_from
export ScenarioBook, ScenarioValues, profit_matrix, register_book!, register_data_builder!, register_outcome!
export centre!, refit_copula!, scenarios!, solve!, centring_sample, sign_test_p, solve_settings

function __init__()
    register_task!("describe", Describe())
    register_task!("copula_terms", CopulaTerms())
    register_task!("copula_study", CopulaStudy())
    register_task!("copula_scenarios", CopulaScenarios())
    register_data_builder!("log_envelope", envelope_data)
    register_outcome!("scenario_wealth", scenario_wealth)
end

end # module
