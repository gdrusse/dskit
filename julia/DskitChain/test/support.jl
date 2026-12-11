# Test support: the tiny declaration's generated state, steps and boundary loaded into a module
# that uses DskitChain. Its solve-time steps name the package's kernels (ADR-0334 addendum 1).

module Tiny
using Dates
using DskitChain
import DskitChain: step!

include(joinpath(@__DIR__, "generated", "state.jl"))
include(joinpath(@__DIR__, "generated", "steps.jl"))
include(joinpath(@__DIR__, "generated", "boundary.jl"))
end

const TINY_NAMES = (counters=:M, hits=:A, map=:Gamma, pending=:pending, record=:H, horizon=:hmax)
"""The settings of the update steps; `TINY_SETTINGS` (below) adds those of the solve-time steps."""
const TINY_BASE = (zeta=2.0, thresholds=[0.25, 0.5, 0.75], names=TINY_NAMES)
const TINY_DISPOSITIONS = Tiny.BOUNDARY[1].dispositions[:reason]

"""A forecast row of one normal component, as the chain's boundary file would carry it."""
normal_row(origin, cell, level, scale, centre, width; reason="issued") =
    DskitChain.ForecastRow(origin, cell, reason, reason == "issued" ? [1.0] : Float64[],
                           reason == "issued" ? [centre] : Float64[], reason == "issued" ? [width] : Float64[],
                           Float64(level), Float64(scale))

"""The ticks of sessions `start`..`start + sessions - 1`: forecasts by origin, settlements by d*."""
function ticks_of(forecasts, settlements, sessions; solves=(), period_starts=Dict{Int,Vector{Symbol}}(), start=1)
    return [DskitChain.Tick(t - 1, t, filter(r -> r.origin == t, forecasts),
                            filter(r -> r.dstar == t, settlements);
                            period_starts=get(period_starts, t, Symbol[]), solve=t in solves)
            for t in start:start + sessions - 1]
end

const CASE7_FORECASTS = [normal_row(1, 1, 100, 0.10, 0, 1), normal_row(2, 1, 110, 0.20, 0.5, 2),
                         normal_row(3, 1, 120, 0.10, -0.5, 1), normal_row(4, 1, 130, 0.05, 0, 0.5)]
const CASE7_OUTCOMES = [91.9282, 109.8528, 112.7221, 131.7155]
case7_settlements() = [DskitChain.SettlementRow(a, 1, CASE7_OUTCOMES[a], a + 3) for a in 1:4]

"""The run settings by the declared ids the generated references name (zeta, theta)."""
const CONFORMANCE_SETTINGS = (zeta=TINY_BASE.zeta, theta=TINY_BASE.thresholds)

"""
    run_case7(; stepper, forecasts, settlements, sessions, start, solves)

Case 7 (2 cells, thresholds (.25, .5, .75), zeta 2, 8 cutoffs, settlements at cutoffs 4 to 7, a
solve at the fifth unless `solves` says otherwise) traced, through the kernel seam `stepper`;
mutated and normal runs share this one path. Returns `(; receipt, state, trace, ticks)`.
"""
function run_case7(; stepper=DskitChain.step!, forecasts=CASE7_FORECASTS, settlements=case7_settlements(),
                   sessions=8, start=1, solves=(start + 4,))
    ticks = ticks_of(forecasts, settlements, sessions; solves, start)
    state = Tiny.initial_state(Dict(:G => 2, :Q => 3))
    trace = ConformanceTrace()
    receipt = run_chain(Tiny.CHAIN, state, ticks; settings=TINY_SETTINGS, dispositions=TINY_DISPOSITIONS,
                        stepper, callbacks(trace)...)
    return (; receipt, state, trace, ticks)
end

# --- mutants (begin): each is a generic function of its own that falls through to the real
# kernels; none adds a method to DskitChain's step function, so none can replace a real kernel.

module CountTwice
using DskitChain
"""Every step but the count runs its real kernel."""
kernel(v, view, tick, env) = DskitChain.step!(v, view, tick, env)
"""The count, then one more for every settled cell: each settlement counts twice."""
function kernel(::Val{:count}, view, tick, env)
    DskitChain.count!(view, tick, env)
    counters = DskitChain.writable(view, env.settings.names.counters)
    for row in env.scratch.settled
        counters.values[row.cell] += 1
    end
    return nothing
end
end

module ShiftedMap
using DskitChain
"""Every step but the map runs its real kernel."""
kernel(v, view, tick, env) = DskitChain.step!(v, view, tick, env)
"""The map, with 0.01 added to every value of the version stamped at this cutoff."""
function kernel(::Val{:map}, view, tick, env)
    DskitChain.remap!(view, tick, env)
    DskitChain.version(DskitChain.writable(view, env.settings.names.map), tick.next) .+= 0.01
    return nothing
end
end

module CountWithoutHits
using DskitChain
"""Every step but the count runs its real kernel."""
kernel(v, view, tick, env) = DskitChain.step!(v, view, tick, env)
"""The count of the counters only: the hits are never added."""
function kernel(::Val{:count}, view, tick, env)
    counters = DskitChain.writable(view, env.settings.names.counters)
    for row in env.scratch.settled
        counters.values[row.cell] += 1
    end
    return nothing
end
end

# --- mutants (end)

"""A task type no one registers under `describe` (the registry refuses a second task under one name)."""
struct OtherTask <: DskitChain.RunTask end

# --- boundary files (U3c): tiny Arrow tables with hand-made manifests -------------------------

using DskitChain.DskitJuMP.Arrow: Arrow

"""The synthetic calendar: sessions 1 to 8. The dates are labels on synthetic numbers."""
const CAL = Date.(["2019-12-26", "2019-12-27", "2019-12-30", "2019-12-31",
                   "2020-01-02", "2020-01-03", "2020-01-06", "2020-01-07"])
const ROSTER = ["A", "B"]
const SEAL = "2024-01-01"

"""The boundary spec of the tiny chain by id."""
tiny_spec(id) = DskitChain.boundary_spec(Tiny.CHAIN, id)

"""
    write_boundary(dir, stem, id, columns; read_bound, seal, cells, date_max, bytes, extra)

Write `stem.arrow` (the Arrow table of `columns`, or `bytes` when given) and its manifest
`stem.json` under `dir`; the date range is taken over the spec's bounded date fields unless
`date_max` is given. Returns the manifest path.
"""
function write_boundary(dir, stem, id, columns; read_bound="2020-04-01", seal=SEAL, cells=ROSTER,
                        date_max=nothing, bytes=nothing, extra=Dict{String,Any}())
    io = IOBuffer()
    Arrow.write(io, columns; file=true)
    data = bytes === nothing ? take!(io) : bytes
    write(joinpath(dir, "$(stem).arrow"), data)
    dates = [d for f in tiny_spec(id).bounded_date_fields for d in getproperty(columns, f)]
    manifest = Dict{String,Any}("table" => String(id), "file" => "$(stem).arrow",
                                "sha256" => bytes2hex(DskitChain.SHA.sha256(data)), "rows" => length(first(columns)),
                                "date_range" => Dict("min" => string(minimum(dates)),
                                                     "max" => date_max === nothing ? string(maximum(dates)) : date_max),
                                "seal" => seal, "read_bound" => read_bound, "cells" => cells)
    merge!(manifest, extra)
    path = joinpath(dir, "$(stem).json")
    write(path, DskitJuMP.JSON.json(manifest))
    return path
end

"""The forecast columns of `rows` (ForecastRow) with planned settlement `lag` sessions after the origin."""
forecast_columns(rows; lag=2) = (
    origin=Int64[r.origin for r in rows], origin_date=Date[CAL[r.origin] for r in rows],
    cell=Int64[r.cell for r in rows], settle_date=Date[CAL[min(r.origin + lag, end)] for r in rows],
    reason=String[r.reason for r in rows], weights=Vector{Float64}[r.weights for r in rows],
    centres=Vector{Float64}[r.centres for r in rows], widths=Vector{Float64}[r.widths for r in rows],
    level=Float64[r.level for r in rows], scale=Float64[r.scale for r in rows])

"""The settlement columns of (origin, cell, outcome, known_session) tuples; the settlement is one session before d*."""
settlement_columns(rows) = (
    origin=Int64[r[1] for r in rows], cell=Int64[r[2] for r in rows], outcome=Float64[r[3] for r in rows],
    settle_session=Int64[r[4] - 1 for r in rows], settle_date=Date[CAL[r[4] - 1] for r in rows],
    known_session=Int64[r[4] for r in rows], known_date=Date[CAL[r[4]] for r in rows])

"""The session columns of `sessions`; the quarter flag is true at `starts`."""
session_columns(sessions; starts=(1, 5), dates=CAL[collect(sessions)]) = (
    session=Int64.(collect(sessions)), session_date=Date.(dates), quarter=Bool[s in starts for s in sessions])

"""The offer columns: two rows (cells 1 and 2) at each of `sessions`."""
offer_columns(sessions) = (
    session=Int64[s for s in sessions for g in 1:2], session_date=Date[CAL[s] for s in sessions for g in 1:2],
    cell=Int64[g for s in sessions for g in 1:2], cost=Float64[s + g / 10 for s in sessions for g in 1:2],
    size=Int64[g for s in sessions for g in 1:2])

"""
    case7_files(dir; forecasts, settlements, read_bound)

The case 7 boundary in two quarter files (2019Q4 sessions 1 to 4, 2020Q1 sessions 5 to 8):
forecasts by origin quarter, settlements by d* quarter (d* = origin + 3), offers at sessions
3, 5 and 7. Returns name => manifest path.
"""
function case7_files(dir; forecasts=[CASE7_FORECASTS; normal_row(5, 1, 100, 0.1, 0, 1)],
                     settlements=[(a, 1, CASE7_OUTCOMES[a], a + 3) for a in 1:4], read_bound="2020-04-01")
    early(s) = s <= 4
    files = Dict{String,String}()
    for (q, keep) in (("q4", early), ("q1", !early))
        files["forecasts_$q"] = write_boundary(dir, "forecasts_$q", :forecasts,
                                               forecast_columns(filter(r -> keep(r.origin), forecasts)); read_bound)
        files["settlements_$q"] = write_boundary(dir, "settlements_$q", :settlements,
                                                 settlement_columns(filter(r -> keep(r[4]), settlements)); read_bound)
        files["sessions_$q"] = write_boundary(dir, "sessions_$q", :sessions, session_columns(filter(keep, 1:8)); read_bound)
        files["offers_$q"] = write_boundary(dir, "offers_$q", :offers, offer_columns(filter(keep, [3, 5, 7])); read_bound)
    end
    return files
end

"""A file reference {path, sha256} of `path`."""
file_ref(path) = Dict{String,Any}("path" => path, "sha256" => DskitChain.file_sha256(path))

"""
    chain_config(dir, files; zeta, read_bound, resume, checkpoint_every, hash, solve)

Write the chain task's run config under `dir` (output root `dir/out`) over the manifests
`files`, and the launch receipt of `hash`; `solve` holds the settings of the solve-time steps
(`solve_doc()`). Returns (path, output root).
"""
function chain_config(dir, files; zeta=2, read_bound="2020-04-01", resume=false, checkpoint_every=1, hash="a"^64,
                      solve=solve_doc())
    out = joinpath(dir, "out")
    mkpath(out)
    doc = Dict{String,Any}(
        "julia" => Dict("project" => "julia/DskitChain", "module" => "DskitChain"), "task" => "chain",
        "boundary" => Dict{String,Any}("read_bound" => read_bound,
                                       "files" => Dict{String,Any}(k => file_ref(v) for (k, v) in files)),
        "outputs" => Dict("root" => "out"),
        "chain" => Dict{String,Any}(
            "tables" => Dict("forecasts" => "forecasts", "settlements" => "settlements", "sessions" => "sessions",
                             "books" => ["offers"]),
            "cells" => ROSTER,
            "names" => Dict("counters" => "M", "hits" => "A", "map" => "Gamma", "pending" => "pending",
                            "record" => "H", "horizon" => "hmax"),
            "sets" => Dict("cells" => "G", "thresholds" => "Q", "components" => "K"),
            "solve_every" => 5, "solve_offset" => 5, "checkpoint_every" => checkpoint_every),
        "settings" => merge(Dict{String,Any}("zeta" => zeta, "thresholds" => [0.25, 0.5, 0.75]), solve),
        "env" => Dict{String,Any}("resume" => resume))
    path = joinpath(dir, "run.json")
    write(path, DskitJuMP.JSON.json(doc))
    write(joinpath(out, DskitChain.LAUNCH_RECEIPT),
          DskitJuMP.JSON.json(Dict("hash" => hash, "read_bound" => read_bound, "seal" => SEAL)))
    return path, out
end

"""Run the chain task of the config at `path` in process; returns the task result."""
function run_chain_task(path; hash="a"^64, stop_after=nothing)
    config = RunConfig(path)
    launch = check_launch(config, hash)
    return DskitChain.run_task(DskitChain.registered_task("chain"), config, launch; stop_after)
end

DskitChain.register_task!("chain", DskitChain.ChainRun(Tiny.CHAIN, Tiny.initial_state))

# --- copula records (U4): joint records written through write_segments! ----------------------

"""The record row type of the tiny chain."""
const RecordRow = eltype(Tiny.initial_state(Dict(:G => 2, :Q => 3)).H.rows)

"""The copula test rows (origin, cell, w, appended at): origin 5's B outcome arrives late, at 7."""
const COPULA_ROWS = [(1, 1, .15, 2), (1, 2, .10, 2), (2, 1, .72, 3), (2, 2, .65, 3), (3, 1, .25, 4),
                     (3, 2, .75, 4), (4, 1, .82, 5), (4, 2, .78, 5), (5, 1, .45, 6), (5, 2, .40, 7),
                     (6, 1, .40, 7), (6, 2, .70, 7), (7, 1, .30, 8), (7, 2, .20, 8)]

"""
    copula_record(dir; read_bound, sessions, rows)

Write a joint record into `dir` the way the chain writes it: at each session of `sessions` (dated
by `CAL`) the rows appended there become that session's segment, through `write_segments!`.
Returns the index path.
"""
function copula_record(dir; read_bound="2020-04-01", sessions=1:8, rows=COPULA_ROWS)
    state = (H=DskitChain.AppendOnly(RecordRow[]), Gamma=DskitChain.Versioned(Dict{Int,Array{Float64,2}}()))
    index = RecordIndex("a"^64, Tiny.CHAIN.hash, Date(read_bound), Date(SEAL), ROSTER)
    for t in sessions
        for (a, g, w, at) in rows
            at == t && push!(state.H.rows, RecordRow((a, g, w, w)))
        end
        write_segments!(index, dir, DskitChain.Tick(t - 1, t, [], []; date=CAL[t]), state,
                        (record=:H, map=:Gamma))
    end
    return joinpath(dir, DskitChain.RECORD_INDEX)
end

"""One copula candidate's settings (a selected t over df 4 and 8 unless overridden)."""
copula_candidate(; overrides...) = merge(Dict{String,Any}(
    "id" => "t", "family" => Dict{String,Any}("id" => "selected"), "min_overlap" => 2, "shrinkage" => 0.2,
    "eigen_floor" => 0.01, "overlap_pseudocount" => 0, "df_grid" => [4, 8], "epsilon" => 1e-6,
    "score_pairs" => [["A", "B"]]), Dict{String,Any}(String(k) => v for (k, v) in overrides))

"""
    copula_terms_config(dir, index; read_bound, known_through, folds, candidates, listed, hash)

Write a copula_terms run config under `dir` over the record index `index` (listed under
`boundary.files` unless `listed` is false) and its launch receipt. Returns (path, output root).
"""
function copula_terms_config(dir, index; read_bound="2020-04-01", known_through=7,
                             folds=[Dict{String,Any}("id" => 1, "fit_cutoff" => 6, "score_cutoff" => 7)],
                             candidates=[copula_candidate()], listed=true, hash="a"^64, launch_bound=read_bound,
                             cells=ROSTER, origin_before=8)
    return record_task_config(dir, index, "copula_terms", ref -> Dict{String,Any}(
        "record" => ref, "sessions" => Dict{String,Any}("origin_before" => origin_before, "known_through" => known_through),
        "cells" => cells, "folds" => folds, "candidates" => candidates,
        "exceedance" => Dict{String,Any}("levels" => [0.1], "draws" => 500, "seed" => 11));
        read_bound, listed, hash, launch_bound)
end

"""
    record_task_config(dir, index, task, settings; read_bound, listed, hash, launch_bound)

Write a run config of the record-reading `task` under `dir` over the record index `index`
(listed under `boundary.files` unless `listed` is false), with `settings(ref)` built from the
index's file reference, and its launch receipt. Returns (path, output root).
"""
function record_task_config(dir, index, task, settings; read_bound, listed, hash, launch_bound)
    out = joinpath(dir, "out")
    mkpath(out)
    ref = file_ref(index)
    files = listed ? Dict{String,Any}("record" => ref) : Dict{String,Any}()
    doc = Dict{String,Any}(
        "julia" => Dict("project" => "julia/DskitChain", "module" => "DskitChain"), "task" => task,
        "boundary" => Dict{String,Any}("read_bound" => read_bound, "files" => files),
        "outputs" => Dict("root" => "out"), "settings" => settings(ref))
    path = joinpath(dir, "run.json")
    write(path, DskitJuMP.JSON.json(doc))
    write(joinpath(out, DskitChain.LAUNCH_RECEIPT),
          DskitJuMP.JSON.json(Dict("hash" => hash, "read_bound" => launch_bound, "seal" => SEAL)))
    return path, out
end

# --- the rank record fixture and copula_scenarios (ADR-0331 amendment 2) -----------------------

"""
The rank record fixture: written by `dskit.pipeline.libs.copula.RankRecord` on seeded synthetic
closes (cells A, B, C; training before 2019-02-01, held out to 2019-02-16; read_bound 2019-02-16);
`tests/pipeline_libs/test_copula.py` pins it to that writer's output.
"""
const RANK_FIXTURE = joinpath(@__DIR__, "fixtures", "rank_record", "index.json")
const RANK_BOUND = "2019-02-16"
const RANK_CELLS = ["A", "B", "C"]

"""
    copula_scenarios_config(dir, index; cutoff, cells, candidate, count, seed, read_bound, listed)

Write a copula_scenarios run config under `dir` over the record index `index` (by default the
rank record fixture) and its launch receipt. Returns (path, output root).
"""
function copula_scenarios_config(dir, index=RANK_FIXTURE; cutoff=23, cells=RANK_CELLS,
                                 candidate=copula_candidate(min_overlap=5, score_pairs=[["A", "B"], ["A", "C"], ["B", "C"]]),
                                 count=200, seed=7, read_bound=RANK_BOUND, listed=true, hash="a"^64,
                                 launch_bound=read_bound)
    return record_task_config(dir, index, "copula_scenarios", ref -> Dict{String,Any}(
        "record" => ref, "cutoff" => cutoff, "cells" => cells, "candidate" => candidate,
        "scenarios" => Dict{String,Any}("count" => count, "seed" => seed));
        read_bound, listed, hash, launch_bound)
end

"""Run the task registered as `name` on the config at `path` in process; returns its result."""
function run_named_task(name, path; hash="a"^64)
    config = RunConfig(path)
    return DskitChain.run_task(DskitChain.registered_task(name), config, check_launch(config, hash))
end

# --- the solve-time steps (U5a): books, programs, settings and kernel calls -------------------

"""
    FixedBook(contracts, profit, upper)

A book whose profit matrix is injected: it ignores the scenario values, so a solve's numbers
are hand-checkable whatever the copula drew.
"""
struct FixedBook <: DskitChain.ScenarioBook
    contracts::Vector{String}
    profit::Matrix{Float64}
    upper::Vector{Int}
end

DskitChain.profit_matrix(b::FixedBook, values::DskitChain.ScenarioValues, tick) =
    (contracts=b.contracts, profit=b.profit, upper=b.upper)

"""The fixed book of a spec {name, contracts, profit (one list per contract), upper}."""
fixed_book(spec) = FixedBook(String.(spec["contracts"]), permutedims(reduce(hcat, [Float64.(r) for r in spec["profit"]])),
                             Int.(spec["upper"]))

"""
    LinearBook(table)

One contract per row of the tick's book table `table` whose cell has values: profit is the
cell's value in each scenario minus the row's `cost`; the bound is the row's `size`.
"""
struct LinearBook <: DskitChain.ScenarioBook
    table::Symbol
end

"""The linear book's contracts at the price `price(row)` of each row: the cell's value less it, per scenario."""
function linear_matrix(b::LinearBook, values::DskitChain.ScenarioValues, tick, price)
    rows = [r for r in tick.tables[b.table] if r.cell in values.cells]
    profit = permutedims(reduce(hcat, [values.values[findfirst(==(r.cell), values.cells), :] .- price(r) for r in rows]))
    return (contracts=["row$(i)" for i in eachindex(rows)], profit, upper=[Int(r.size) for r in rows])
end

DskitChain.profit_matrix(b::LinearBook, values::DskitChain.ScenarioValues, tick) = linear_matrix(b, values, tick, r -> r.cost)

"""The linear book at each row's `reference` price with no cost (the placebo's reference, ADR-0338)."""
DskitChain.reference_profit_matrix(b::LinearBook, values::DskitChain.ScenarioValues, tick) =
    linear_matrix(b, values, tick, r -> r.reference)

"""
A deliberately biased simulator (ADR-0338 placebo): every uniform is pushed up (u^0.7) before the
pending forecast's inverse CDF, so the values no longer follow the law that priced the book.
"""
struct DriftSource <: DskitChain.ScenarioSource end
DskitChain.level_map(::DriftSource, levels, row) = u -> u^0.7

"""
    RawBook(contracts, profit, upper, reference_contracts)

A book that returns its fields as given, unchecked (profit and bounds of any shape or element type), with a
reference matrix over `reference_contracts`: the test of the solve's and the placebo's own refusals.
"""
struct RawBook <: DskitChain.ScenarioBook
    contracts::Vector{String}
    profit::Matrix{Float64}
    upper::Vector{<:Real}
    reference_contracts::Vector{String}
end

DskitChain.profit_matrix(b::RawBook, values::DskitChain.ScenarioValues, tick) =
    (contracts=b.contracts, profit=b.profit, upper=b.upper)
DskitChain.reference_profit_matrix(b::RawBook, values::DskitChain.ScenarioValues, tick) =
    (contracts=b.reference_contracts, profit=b.profit, upper=b.upper)

"""A book type with no `profit_matrix` method: the task refuses it at start."""
struct NoBook <: DskitChain.ScenarioBook end

DskitChain.register_book!("fixed", fixed_book)
DskitChain.register_book!("linear", spec -> LinearBook(Symbol(spec["table"])))
DskitChain.register_book!("raw", spec -> RawBook(String.(spec["contracts"]),
    permutedims(reduce(hcat, [Float64.(r) for r in spec["profit"]])), Vector{Real}(spec["upper"]),
    String.(get(spec, "reference_contracts", spec["contracts"]))))
DskitChain.register_book!("nobook", spec -> NoBook())

"""A program that delegates every required hook to `ScenarioMeanWealth` and defines no guard."""
struct Unguarded <: DskitJuMP.Program end
const MEAN = DskitJuMP.ScenarioMeanWealth()
DskitJuMP.program_name(::Unguarded) = "unguarded"
DskitJuMP.param_names(::Unguarded) = DskitJuMP.param_names(MEAN)
DskitJuMP.schema(::Unguarded) = DskitJuMP.schema(MEAN)
DskitJuMP.variable_groups(::Unguarded) = DskitJuMP.variable_groups(MEAN)
DskitJuMP.typed_data(::Unguarded, cols::DskitJuMP.Columns) = DskitJuMP.typed_data(MEAN, cols)
DskitJuMP.typed_params(::Unguarded, raw::Dict{String,Any}, attached::Vector{String}) = DskitJuMP.typed_params(MEAN, raw, attached)
DskitJuMP.build!(model, ::Unguarded, setup::DskitJuMP.Setup) = DskitJuMP.build!(model, MEAN, setup)
DskitJuMP.solution(::Unguarded, state, setup::DskitJuMP.Setup, at) = DskitJuMP.solution(MEAN, state, setup, at)
DskitJuMP.variables(::Unguarded, state) = DskitJuMP.variables(MEAN, state)
DskitJuMP.constraint_groups(::Unguarded, state, setup::DskitJuMP.Setup) = DskitJuMP.constraint_groups(MEAN, state, setup)
DskitJuMP.register_program!(Unguarded())

"""A program that names params but declares no `schema` (an arm of it must refuse at start)."""
struct Schemaless <: DskitJuMP.Program end
DskitJuMP.program_name(::Schemaless) = "schemaless"
DskitJuMP.param_names(::Schemaless) = DskitJuMP.param_names(MEAN)
DskitJuMP.register_program!(Schemaless())

"""The words the package source must never hold: an instrument's vocabulary belongs to a child's book."""
const FORBIDDEN_TOKENS = ("strike", "strikes", "payoff", "payoffs", "bid", "bids", "ask", "fee", "fees")

"""The lower-cased words of `text`, split at every non-letter and at every lower-to-upper case change."""
source_tokens(text) = Set(lowercase(m.match) for m in eachmatch(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", text))

"""A copy of `step` with the read of `id` removed (its writes unchanged)."""
without_read(step, id) = StepSpec(step.id, step.label, step.stage, step.trigger, step.owner,
                                  Tuple(r for r in step.reads if r[1] != id), step.writes)

"""The generated step of `id`: every kernel test builds its view from this, never by hand."""
step_of(id) = only(s for s in Tiny.STEPS if s.id === id)

"""Run the kernel of step `id` the way the run loop does, through a view on `step`."""
run_step(id, state, tick, env; step=step_of(id)) = DskitChain.step!(Val(id), StateView(state, step), tick, env)

"""
    solve_doc(; centring, copula, scenarios, program, book)

The settings of the solve-time steps: centring at alpha .05, the copula candidate of the
document's example, four scenarios from seed 11, `scenario_mean_wealth` at alpha .75 and beta
.08 on cash 1000 with the exact recompute `scenario_wealth`, and the fixed book of case 4.
"""
solve_doc(; centring=Dict{String,Any}("alpha" => 0.05), copula=copula_candidate(),
          scenarios=Dict{String,Any}("count" => 4, "seed" => 11),
          program=Dict{String,Any}("name" => "scenario_mean_wealth",
                                   "params" => Dict{String,Any}("alpha" => 0.75, "beta" => 0.08),
                                   "data_builders" => Any[], "data" => Dict{String,Any}(),
                                   "outcome" => "scenario_wealth", "cash" => 1000),
          book=Dict{String,Any}("name" => "fixed", "contracts" => ["c1", "c2"],
                                "profit" => [[20.0, 20.0, 20.0, -40.0], [-5.0, -5.0, -5.0, 30.0]], "upper" => [10, 10])) =
    Dict{String,Any}("centring" => centring, "copula" => copula, "scenarios" => scenarios, "program" => program,
                     "book" => book)

"""The settings of every step over `cells`, parsed by the chain task's own `solve_settings` from `doc`."""
function tiny_settings(doc=solve_doc(); cells=ROSTER, base=TINY_BASE)
    parsed = DskitJuMP.parse_json(DskitJuMP.JSON.json(Dict{String,Any}("settings" => doc)))   # as a config file reads
    config = RunConfig(joinpath(mktempdir(), "memory.json"), mktempdir(), parsed)
    return merge(base, DskitChain.solve_settings(config, cells))
end

"""The settings of every step of the tiny chain (`run_chain` over case 7 solves at cutoff 5)."""
const TINY_SETTINGS = tiny_settings()

"""A fresh environment of one cutoff under `settings`."""
kernel_env(settings=TINY_SETTINGS) =
    DskitChain.ChainEnv(settings, Dict{String,DskitChain.Disposition}(TINY_DISPOSITIONS), DskitChain.Tallies(),
                        DskitChain.Scratch())

"""A pending row of one normal component (`reason` "no_inputs" gives a held row without parameters)."""
pending_row(; level=100.0, scale=0.1, centre=0.0, width=1.0, reason="issued") =
    reason == "issued" ? (reason=reason, weights=[1.0], centres=[centre], widths=[width], level=level, scale=scale) :
    (reason=reason, weights=Float64[], centres=Float64[], widths=Float64[], level=NaN, scale=NaN)

"""
    kernel_state(; cells, thresholds, rows, counts, horizon)

A tiny state over `cells` cells: the record holds `rows` (origin, cell, w) with u = w, the
counters `counts` and the horizon `horizon`.
"""
function kernel_state(; cells=2, thresholds=3, rows=(), counts=zeros(Int, cells), horizon=zeros(Int, cells))
    state = Tiny.initial_state(Dict(:G => cells, :Q => thresholds))
    for (a, g, w) in rows
        push!(state.H.rows, RecordRow((a, g, w, w)))
    end
    state.M.values .= counts
    state.hmax.values .= horizon
    return state
end

"""The solve tick of cutoff `next` with the book tables `tables`."""
solve_tick(next; tables=Dict{Symbol,Any}()) = DskitChain.Tick(next - 1, next, [], []; solve=true, tables)

"""The notes of `env` (or a receipt) at `step`, as their texts."""
note_texts(notes, step) = [n.text for n in notes if n.step === step]
