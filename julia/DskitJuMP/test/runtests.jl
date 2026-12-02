# Unit tests of DskitJuMP on tiny instances: every hook and op, the pool, every error
# kind the worker sends, and the digest and default signature byte for byte against the
# Python reference (`tests/pipeline_libs/jump_fake_worker.py`).

using Test
using DskitJuMP
using JuMP
const D = DskitJuMP
const MOI = JuMP.MOI

"""A time limit on every solve these tests run (the host has crashed under load)."""
const TEST_TIME_LIMIT = 30.0

# --- a test-only program with no update! hook: every change rebuilds ---------------------

struct NoUpdateSelect <: D.Program end
D.program_name(::NoUpdateSelect) = "budgeted_select_rebuild"
for f in (:schema, :variable_groups, :components)
    @eval D.$f(::NoUpdateSelect) = D.$f(D.BudgetedSelect())
end
D.typed_data(::NoUpdateSelect, c::D.Columns) = D.typed_data(D.BudgetedSelect(), c)
D.typed_params(::NoUpdateSelect, r::Dict{String,Any}, a::Vector{String}) =
    D.typed_params(D.BudgetedSelect(), r, a)
D.build!(m::Model, ::NoUpdateSelect, s::D.Setup) = D.build!(m, D.BudgetedSelect(), s)
D.variables(::NoUpdateSelect, s) = D.variables(D.BudgetedSelect(), s)
D.constraint_groups(::NoUpdateSelect, s, u::D.Setup) = D.constraint_groups(D.BudgetedSelect(), s, u)
D.solution(::NoUpdateSelect, s, u::D.Setup, at) = D.solution(D.BudgetedSelect(), s, u, at)
register_program!(NoUpdateSelect())

# --- a test-only program counting its builds (a search round must never rebuild) ----------

const BUILDS = Ref(0)
struct CountingSelect <: D.Program end
D.program_name(::CountingSelect) = "budgeted_select_counting"
for f in (:schema, :variable_groups, :components, :has_update)
    @eval D.$f(::CountingSelect) = D.$f(D.BudgetedSelect())
end
D.typed_data(::CountingSelect, c::D.Columns) = D.typed_data(D.BudgetedSelect(), c)
D.typed_params(::CountingSelect, r::Dict{String,Any}, a::Vector{String}) =
    D.typed_params(D.BudgetedSelect(), r, a)
D.build!(m::Model, ::CountingSelect, s::D.Setup) = (BUILDS[] += 1; D.build!(m, D.BudgetedSelect(), s))
D.update!(m::Model, ::CountingSelect, st, a::D.Setup, b::D.Setup) = D.update!(m, D.BudgetedSelect(), st, a, b)
D.variables(::CountingSelect, s) = D.variables(D.BudgetedSelect(), s)
D.constraint_groups(::CountingSelect, s, u::D.Setup) = D.constraint_groups(D.BudgetedSelect(), s, u)
D.solution(::CountingSelect, s, u::D.Setup, at) = D.solution(D.BudgetedSelect(), s, u, at)
register_program!(CountingSelect())

# --- a test-only solver that applies no per-solve limit and whose optimize! raises ------

struct NoLimits <: MOI.AbstractOptimizer
    inner::MOI.Utilities.Model{Float64}
end
NoLimits() = NoLimits(MOI.Utilities.Model{Float64}())
MOI.is_empty(o::NoLimits) = MOI.is_empty(o.inner)
MOI.empty!(o::NoLimits) = MOI.empty!(o.inner)
MOI.supports(::NoLimits, ::MOI.Silent) = true
MOI.set(::NoLimits, ::MOI.Silent, ::Bool) = nothing
MOI.supports_constraint(o::NoLimits, F::Type{<:MOI.AbstractFunction}, S::Type{<:MOI.AbstractSet}) =
    MOI.supports_constraint(o.inner, F, S)
MOI.supports_add_constrained_variable(o::NoLimits, S::Type{<:MOI.AbstractScalarSet}) =
    MOI.supports_add_constrained_variable(o.inner, S)
MOI.supports(o::NoLimits, a::Union{MOI.ObjectiveSense,MOI.ObjectiveFunction}) = MOI.supports(o.inner, a)
MOI.add_variable(o::NoLimits) = MOI.add_variable(o.inner)
MOI.add_constrained_variable(o::NoLimits, s::MOI.AbstractScalarSet) = MOI.add_constrained_variable(o.inner, s)
MOI.add_constraint(o::NoLimits, f::MOI.AbstractFunction, s::MOI.AbstractSet) = MOI.add_constraint(o.inner, f, s)
MOI.set(o::NoLimits, a::Union{MOI.ObjectiveSense,MOI.ObjectiveFunction}, v) = MOI.set(o.inner, a, v)
MOI.get(o::NoLimits, a::MOI.AbstractModelAttribute) = MOI.get(o.inner, a)
MOI.get(o::NoLimits, a::MOI.AbstractConstraintAttribute, c::MOI.ConstraintIndex) = MOI.get(o.inner, a, c)
MOI.is_valid(o::NoLimits, i::MOI.Index) = MOI.is_valid(o.inner, i)
MOI.supports(::NoLimits, ::MOI.TimeLimitSec) = false
MOI.supports(::NoLimits, ::MOI.NodeLimit) = false
MOI.optimize!(::NoLimits) = error("the NoLimits optimizer always raises")
D.SOLVERS["NoLimits"] = NoLimits

# --- a test-only program with no hook of its own: the optional hooks' defaults ------------

struct Bare <: D.Program end

# --- driving the worker in process --------------------------------------------------------

"""A worker and its next request id."""
mutable struct Session
    w::D.Worker
    id::Int
end

function Session(; models::Int=4, bytes::Int=2^32)
    s = Session(D.Worker(), 0)
    r = rpc(s, "hello"; settings=Dict("pool_models" => models, "pool_bytes" => bytes))
    @assert r["ok"] r
    return s
end

"""One request through the worker's own line handling, the reply re-read as JSON."""
function rpc(s::Session, op::String; fields...)
    s.id += 1
    req = Dict{String,Any}("id" => s.id, "op" => op)
    for (k, v) in fields
        req[string(k)] = v
    end
    reply = D.reply_to(s.w, D.canonical_json(req))
    return D.parse_json(D.canonical_json(reply))
end

"""The error kind of a reply, or `nothing` when it is ok."""
kind(r) = r["ok"] ? nothing : r["error"]["kind"]

const KS = Dict("ids" => ["a", "b", "c"], "cost" => [1.0, 2.0, 3.0], "value" => [3.0, 2.5, 4.0])
const GA = Dict("items" => ["i1", "i2"], "bins" => ["b1", "b2", "b3"],
                "value" => [[1.0, 2.0, -0.0], [4.0, 5.5, 6.0]],
                "weight" => [[1.0, 1.0, 1.0], [2.0, 2.0, 2.0]], "capacity" => [2.0, 2.5, 3.0])
const LIMITS = Dict("time_limit" => TEST_TIME_LIMIT)
const OPTS = Dict("mip_rel_gap" => 0, "threads" => 1, "random_seed" => 0)

open_ks(s; data=KS, params=Dict("budget" => 4.0), components=Dict(), program="budgeted_select",
        solver="HiGHS", options=OPTS) =
    rpc(s, "open"; program, data, params, solver, solver_options=options, components)
open_ga(s; data=GA, params=Dict(), components=Dict()) =
    rpc(s, "open"; program="assignment", data, params, solver="HiGHS", solver_options=OPTS,
        components)
solve_h(s, h; limits=LIMITS) = rpc(s, "solve"; handle=h, limits)
live(s::Session, h::String) = s.w.pool.models[s.w.pool.handles[h]]

const SEARCH_KS = Dict("ids" => ["A", "B", "C", "D", "E", "F"], "cost" => [4.0, 3.0, 3.0, 2.0, 2.0, 5.0],
                       "value" => [5.0, 4.0, 4.0, 3.0, 2.5, 6.0])
const FR = Dict("free" => 2, "stall" => 3)
search_h(s, h; params=FR, seed=7, limits=Dict("rounds" => 20), round_limits=LIMITS, search="fix_and_reoptimise") =
    rpc(s, "search"; handle=h, search, params, seed, limits, round_limits)
rows(r) = [(t["round"], t["objective"], t["accepted"], t["neighbourhood"]) for t in r["trajectory"]]

"""Make the point `chosen` the handle's standing last solution (the fake suite's {F})."""
function stand!(s, h, chosen)
    lm = live(s, h)
    values = Float64[k[1] in chosen ? 1.0 : 0.0 for g in lm.index.groups for k in g.keys]
    rec = Dict{String,Any}("objective" => sum(SEARCH_KS["value"][i] for (i, id) in enumerate(SEARCH_KS["ids"])
                                              if id in chosen),
                           "bound" => 12.0, "binding" => Any[], "solver" => "HiGHS", "variables" => 6,
                           "constraints" => 1, "status" => "FEASIBLE_POINT", "termination" => "NODE_LIMIT",
                           "gap" => nothing, "seconds" => 0.0)
    lm.last = D.LastSolution(values, rec, h, lm.version)
end

# --- the search incumbent rule, clause by clause, through the wire only -------------------

"""The optimum of `SEARCH_KS` under budget 9 ({A, C, D})."""
const SEARCH_OPT = 12.0
open_search(s; params=Dict("budget" => 9.0), program="budgeted_select", options=OPTS) =
    open_ks(s; data=SEARCH_KS, params, program, options)

"""
Leave on handle `h` a feasible, NOT optimal last solution that `h` itself found under the
model's current state: a huge `mip_rel_gap` stops HiGHS at its first incumbent. Returns its
objective; a search that wrongly lets it stand returns it instead of `SEARCH_OPT`.
"""
function stale!(s, h)
    r = solve_h(s, h; limits=Dict("time_limit" => TEST_TIME_LIMIT, "mip_rel_gap" => 1e9))
    objective = r["record"]["objective"]
    @test objective isa Float64 && objective < SEARCH_OPT  # the precondition: a poor point
    return objective
end

"""A search that runs no round (its time limit is spent by the check before round 1)."""
no_round(s, h) = search_h(s, h; limits=Dict("time_limit" => 1e-9))

"""Whether a no-round search's record shows a first solve ran (the point did not stand)."""
fresh(r) = r["ok"] && r["record"]["objective"] == SEARCH_OPT && r["timings"]["solve_seconds"] > 0 &&
           r["record"]["termination"] == "SEARCH_TIME_LIMIT" && isempty(r["trajectory"])

# --- lifecycle regression fixtures -------------------------------------------------------

mutable struct LifecycleCaps{Mode} <: D.Program
    builds::Int
    updates::Int
    on_record::Function
    on_build::Function
    on_update::Function
    on_solution::Function
end

D.program_name(::LifecycleCaps{Mode}) where {Mode} = "test_lifecycle_$Mode"
D.schema(::LifecycleCaps) =
    D.Schema([D.FieldSpec("ids", "string", ["item"]), D.FieldSpec("cap", "float64", String[])],
             ["item" => "ids"])
D.variable_groups(::LifecycleCaps) = [D.GroupSpec("quantity", ["item"], "continuous")]
D.typed_data(::LifecycleCaps, c::D.Columns) =
    (ids=D.column(c, "ids", String).values, cap=only(D.column(c, "cap", Float64).values))
D.typed_params(::LifecycleCaps, ::Dict{String,Any}, ::Vector{String}) = nothing
D.variables(::LifecycleCaps, x) = (x,)
function D.solution(p::LifecycleCaps, x, ::D.Setup, at)
    p.on_solution(x)
    return Dict("quantity" => (at === nothing ? nothing : at.(x)))
end

function D.constraint_groups(p::LifecycleCaps, x, ::D.Setup)
    p.on_record(x)
    return Pair{String,Vector{ConstraintRef}}[]
end

function D.build!(m::Model, p::LifecycleCaps{Mode}, s::D.Setup) where {Mode}
    p.builds += 1
    cap = s.data.cap
    @variable(m, 0 <= x[1:length(s.data.ids)] <= cap)
    if Mode === :intrinsic
        # Keep a finite optimum even if the intrinsic equality is inadvertently lost.
        @constraint(m, 2 * x[1] <= 2 * cap)
        fix(x[1], 4.0; force=true)
    end
    @objective(m, Max, sum(x))
    p.on_build(s)
    return x
end

D.has_update(::Union{LifecycleCaps{:direct},LifecycleCaps{:conditional}}) = true

function D.update!(::Model, p::Union{LifecycleCaps{:direct},LifecycleCaps{:conditional}},
                   x, ::D.Setup, new::D.Setup)
    p.updates += 1
    for v in x
        if p isa LifecycleCaps{:direct} || has_upper_bound(v)
            set_upper_bound(v, new.data.cap)
        end
    end
    p.on_update(new)
    return
end

for mode in (:direct, :conditional, :rebuild, :intrinsic)
    register_program!(LifecycleCaps{mode}(0, 0, identity, identity, identity, identity))
end

lifecycle_open(s, mode, cap; ids=["x", "y"], solver="HiGHS") =
    rpc(s, "open"; program="test_lifecycle_$mode", data=Dict("ids" => ids, "cap" => cap),
        params=Dict(), solver, solver_options=OPTS, components=Dict())
lifecycle_update(s, handle, cap) =
    rpc(s, "update"; handle, data=Dict("cap" => cap), params=nothing, components=Dict())
lifecycle_values(ids, values) = Dict("quantity" => Dict("keys" => [[id] for id in ids], "values" => values))
lifecycle_restrictions(v) = (fixed=is_fixed(v) ? fix_value(v) : nothing,
                             lower=has_lower_bound(v) ? lower_bound(v) : nothing,
                             upper=has_upper_bound(v) ? upper_bound(v) : nothing)

function lifecycle_solve_to(s, h, objective)
    r = solve_h(s, h)
    ok = r["ok"] && r["record"]["termination"] == "OPTIMAL" && r["record"]["objective"] ≈ objective
    @test ok
    return ok
end

function lifecycle_state_snapshot(lm)
    last = lm.last
    return (
        data=deepcopy(lm.setup.data), params=lm.setup.params_json, attached=copy(lm.setup.attached),
        columns=Dict(name => (copy(c.shape), copy(c.values)) for (name, c) in lm.columns),
        digest=lm.digest, signature=lm.signature, version=lm.version, holder=lm.holder, bytes=lm.bytes,
        last=last === nothing ? nothing : (copy(last.values), deepcopy(last.record), last.handle, last.version),
        fixed=Dict(pos => Tuple(deepcopy(getfield(info, field)) for field in fieldnames(typeof(info)))
                   for (pos, info) in lm.fixed),
        start=lm.start === nothing ? nothing : copy(lm.start), start_source=lm.start_source,
        restrictions=lifecycle_restrictions.(lm.index.all), starts=start_value.(lm.index.all),
    )
end

function lifecycle_pool_snapshot(pool)
    return (
        serials=sort!(collect(keys(pool.models))), recency=copy(pool.recency), handles=copy(pool.handles),
        evicted=copy(pool.evicted_handles), counters=(pool.issued, pool.serials, pool.evictions),
        bytes=sum(lm.bytes for lm in values(pool.models)),
    )
end

# A thin native optimizer delegate that can throw after a selected MOI write.
# Production code has no fault switches.
struct LifecycleFaultOptimizer <: MOI.AbstractOptimizer
    inner::D.HiGHS.Optimizer
end
LifecycleFaultOptimizer() = LifecycleFaultOptimizer(D.HiGHS.Optimizer())
const LIFECYCLE_FAULT = Ref((:none, 0))

function lifecycle_trip!(event)
    target, remaining = LIFECYCLE_FAULT[]
    target == event || return
    LIFECYCLE_FAULT[] = remaining == 1 ? (:none, 0) : (target, remaining - 1)
    remaining == 1 && D.refuse("bad_data", "lifecycle backend fault: $event")
    return
end

MOI.supports_incremental_interface(o::LifecycleFaultOptimizer) =
    MOI.supports_incremental_interface(o.inner)
MOI.is_empty(o::LifecycleFaultOptimizer) = MOI.is_empty(o.inner)
MOI.empty!(o::LifecycleFaultOptimizer) = MOI.empty!(o.inner)
MOI.optimize!(o::LifecycleFaultOptimizer) = MOI.optimize!(o.inner)
MOI.add_variable(o::LifecycleFaultOptimizer) = MOI.add_variable(o.inner)
MOI.add_variables(o::LifecycleFaultOptimizer, n::Int) = MOI.add_variables(o.inner, n)
MOI.supports_constraint(o::LifecycleFaultOptimizer, ::Type{F}, ::Type{S}) where
    {F<:MOI.AbstractFunction,S<:MOI.AbstractSet} = MOI.supports_constraint(o.inner, F, S)
MOI.supports_add_constrained_variable(o::LifecycleFaultOptimizer, ::Type{S}) where
    {S<:MOI.AbstractScalarSet} = MOI.supports_add_constrained_variable(o.inner, S)
MOI.add_constrained_variable(o::LifecycleFaultOptimizer, s::MOI.AbstractScalarSet) =
    MOI.add_constrained_variable(o.inner, s)
MOI.is_valid(o::LifecycleFaultOptimizer, i::MOI.VariableIndex) = MOI.is_valid(o.inner, i)
MOI.is_valid(o::LifecycleFaultOptimizer, i::MOI.ConstraintIndex) = MOI.is_valid(o.inner, i)
for Attr in (MOI.AbstractModelAttribute, MOI.AbstractOptimizerAttribute)
    @eval MOI.supports(o::LifecycleFaultOptimizer, a::$Attr) = MOI.supports(o.inner, a)
    @eval MOI.get(o::LifecycleFaultOptimizer, a::$Attr) = MOI.get(o.inner, a)
    @eval MOI.set(o::LifecycleFaultOptimizer, a::$Attr, value) = MOI.set(o.inner, a, value)
end
MOI.get(o::LifecycleFaultOptimizer, a::MOI.AbstractVariableAttribute, i::MOI.VariableIndex) =
    MOI.get(o.inner, a, i)
MOI.get(o::LifecycleFaultOptimizer, a::MOI.AbstractConstraintAttribute, i::MOI.ConstraintIndex) =
    MOI.get(o.inner, a, i)
MOI.set(o::LifecycleFaultOptimizer, a::MOI.AbstractConstraintAttribute, i::MOI.ConstraintIndex, v) =
    MOI.set(o.inner, a, i, v)

function MOI.set(o::LifecycleFaultOptimizer, a::MOI.ConstraintSet,
                 i::MOI.ConstraintIndex{MOI.VariableIndex,MOI.EqualTo{Float64}}, value)
    MOI.set(o.inner, a, i, value)
    lifecycle_trip!(:write_fix)
    return
end

function MOI.set(o::LifecycleFaultOptimizer, a::MOI.VariablePrimalStart, i::MOI.VariableIndex, value)
    MOI.set(o.inner, a, i, value)
    lifecycle_trip!(value === nothing ? :clear_start : :write_start)
    return
end

function MOI.add_constraint(o::LifecycleFaultOptimizer, f::MOI.AbstractFunction, s::MOI.AbstractSet)
    i = MOI.add_constraint(o.inner, f, s)
    f isa MOI.VariableIndex && s isa MOI.EqualTo && lifecycle_trip!(:add_fix)
    return i
end

function MOI.delete(o::LifecycleFaultOptimizer, i::MOI.ConstraintIndex{F,S}) where {F,S}
    MOI.delete(o.inner, i)
    F == MOI.VariableIndex && S <: MOI.EqualTo && lifecycle_trip!(:delete_fix)
    return
end

D.SOLVERS["LifecycleFault"] = LifecycleFaultOptimizer

struct LifecycleDomain
    lower::Union{Nothing,Float64}
    upper::Union{Nothing,Float64}
    equality::Union{Nothing,Float64}
end

struct LifecycleDomains <: D.Program end
D.program_name(::LifecycleDomains) = "test_lifecycle_domains"
D.schema(::LifecycleDomains) = D.Schema([D.FieldSpec("ids", "string", ["item"])], ["item" => "ids"])
D.variable_groups(::LifecycleDomains) = [D.GroupSpec("quantity", ["item"], "continuous")]
D.typed_data(::LifecycleDomains, c::D.Columns) = D.column(c, "ids", String).values
D.typed_params(::LifecycleDomains, r::Dict{String,Any}, ::Vector{String}) =
    LifecycleDomain(r["lower"], r["upper"], r["equality"])
D.variables(::LifecycleDomains, x) = (x,)
D.constraint_groups(::LifecycleDomains, x, ::D.Setup) = Pair{String,Vector{ConstraintRef}}[]
D.solution(::LifecycleDomains, x, ::D.Setup, at) =
    Dict("quantity" => (at === nothing ? nothing : at.(x)))
D.has_update(::LifecycleDomains) = true

function set_lifecycle_domain!(v, domain::LifecycleDomain)
    is_fixed(v) && unfix(v)
    has_lower_bound(v) && delete_lower_bound(v)
    has_upper_bound(v) && delete_upper_bound(v)
    domain.lower === nothing || set_lower_bound(v, domain.lower)
    domain.upper === nothing || set_upper_bound(v, domain.upper)
    domain.equality === nothing || fix(v, domain.equality; force=true)
    return
end

function D.build!(m::Model, ::LifecycleDomains, s::D.Setup)
    @variable(m, x[1:length(s.data)])
    for v in x
        @constraint(m, 2 * v <= 40)
        @constraint(m, 2 * v >= -40)
        set_lifecycle_domain!(v, s.params)
    end
    @objective(m, Max, sum(x))
    return x
end

function D.update!(::Model, ::LifecycleDomains, x, ::D.Setup, s::D.Setup)
    for v in x
        set_lifecycle_domain!(v, s.params)
    end
    return nothing
end

D.register_program!(LifecycleDomains())
lifecycle_domain_params(domain) =
    Dict("lower" => domain.lower, "upper" => domain.upper, "equality" => domain.equality)

function lifecycle_seeded_session(mode; solver="HiGHS", ids=["x", "y"], values=[1.0, 2.0])
    s = Session(models=2)
    h = lifecycle_open(s, mode, 10.0; ids, solver)["handle"]
    @assert rpc(s, "fix"; handle=h,
                values=lifecycle_values(ids[1:length(values)], values))["fixed"] == length(values)
    @assert rpc(s, "start"; handle=h, source="values",
                values=lifecycle_values(ids[1:2], [1.0, 2.0]))["started"] == 2
    @assert solve_h(s, h)["ok"]
    other = open_ks(s)
    @assert other["ok"]
    return s, h, live(s, h)
end

# --- ADR-0333: the scenario wealth programs on hand-checkable instances -------------------

"""Every acceptance case has base wealth b[w] = w0 = 1000 unless it says otherwise."""
const W0 = 1000.0

"""Wire data of a scenario program: one profit row per contract (four scenarios each)."""
function scenario_data(profit; base=fill(W0, length(first(profit))), upper=fill(10, length(profit)),
                       ids=["c$i" for i in eachindex(profit)], knots=nothing)
    data = Dict{String,Any}("contracts" => ids, "profit" => profit, "base_wealth" => base,
                            "upper" => upper)
    knots === nothing || merge!(data, tangents(knots; w0=sum(base) / length(base)))
    return data
end

"""The tangents of ln(W / w0) at W = y w0 in wealth units: u <= ln(y) - 1 + W / (y w0)."""
tangents(ys; w0=W0) = Dict{String,Any}("tangent_intercept" => [log(y) - 1 for y in ys],
                                       "tangent_slope" => [1 / (y * w0) for y in ys])

const MEAN = "scenario_mean_wealth"
const ENVELOPE = "scenario_envelope_wealth"

"""The mean base wealth w0 of wire `data`."""
mean_base(data) = sum(data["base_wealth"]) / length(data["base_wealth"])

"""
The params of a scenario program: alpha and beta, and for the envelope the range its
tangent points give, restated by hand (wealth_floor = y_min w0, utility_cap = ln y_max).
"""
function scenario_params(program; alpha=0.75, beta, knots=CASE2_KNOTS, w0=W0)
    params = Dict{String,Any}("alpha" => alpha, "beta" => beta)
    program == ENVELOPE && merge!(params, Dict{String,Any}("wealth_floor" => minimum(knots) * w0,
                                                           "utility_cap" => log(maximum(knots))))
    return params
end

"""A one-shot solve of a scenario program at alpha 0.75 unless given; w0 is the data's."""
scenario_solve(s, program, data; alpha=0.75, beta, knots=CASE2_KNOTS) =
    rpc(s, "solve"; program, data, params=scenario_params(program; alpha, beta, knots, w0=mean_base(data)),
        solver="HiGHS", solver_options=OPTS)

"""The units of a reply's solution."""
units_of(r) = r["solution"]["units"]

"""Wire `data` as native Julia values: the profit a contracts x scenarios matrix."""
function native_data(data)
    out = Dict{String,Any}("contracts" => String.(data["contracts"]),
                           "profit" => permutedims(reduce(hcat, [Float64.(r) for r in data["profit"]])),
                           "base_wealth" => Float64.(data["base_wealth"]), "upper" => Int.(data["upper"]))
    for k in ("tangent_intercept", "tangent_slope")
        haskey(data, k) && (out[k] = Float64.(data[k]))
    end
    return out
end

"""The refusal `f()` throws (anything else propagates); `nothing` when it returns."""
function refusal(f)
    try
        f()
    catch err
        err isa D.Refusal && return err
        rethrow()
    end
    return nothing
end

"""
    solve_without(program, data, params, drop)

Solve a private copy of `program` on wire `data` with the record's row groups named in
`drop` deleted before the solve; return `(units, objective)`. It shows which rows hold
an answer: the same instance without them goes elsewhere.
"""
function solve_without(program, data, params, drop)
    p = D.lookup_program(program)
    s = D.schema(p)
    cols = D.check_full(s, D.parse_columns(s, D.parse_json(D.canonical_json(data)); partial=false))
    setup = D.make_setup(p, cols, params, String[])
    model = D.new_model(p, "HiGHS", Dict{String,Any}(OPTS))
    set_time_limit_sec(model, TEST_TIME_LIMIT)
    state = D.build!(model, p, setup)
    groups = Dict(D.constraint_groups(p, state, setup))
    for name in drop
        delete(model, groups[name])
    end
    optimize!(model)
    @assert termination_status(model) == MOI.OPTIMAL
    return [round(Int, value(x)) for x in state.units], objective_value(model)
end

"""The committed parity fixture, written from the Python owners (tests/pipeline_libs/test_pyomo.py)."""
const PARITY = joinpath(@__DIR__, "fixtures", "scenario_parity.json")

"""A fixture profit (one list per contract) as a contracts x scenarios matrix."""
profit_matrix(rows) = permutedims(reduce(hcat, [Float64.(r) for r in rows]))

"""The exact Rockafellar-Uryasev CVaR of equally weighted losses: the least RU value over
the breakpoints, where the convex piecewise-linear RU function attains its minimum."""
function exact_cvar(losses, alpha)
    n = length(losses)
    return minimum(eta + sum(max(l - eta, 0.0) for l in losses) / ((1 - alpha) * n) for eta in losses)
end

"""The losses w0 - W[w] at units `x` (one row of `profit` per contract)."""
scenario_losses(profit, x; base=fill(W0, length(first(profit)))) =
    [sum(base) / length(base) - (base[w] + sum(profit[a][w] * x[a] for a in eachindex(x)))
     for w in eachindex(base)]

"""The record's `cvar` binding row."""
cvar_row(r) = binding_named(r, "cvar")

"""The acceptance cases' tangent points y = 0.1, 0.2, ..., 1.9 (floor 100, cap ln 1.9)."""
const CASE2_KNOTS = [k / 10 for k in 1:19]

"""The record's binding row named `name`."""
binding_named(r, name) = only(row for row in r["record"]["binding"] if row["name"] == name)


@testset "DskitJuMP" begin

@testset "digest and default signature match the Python reference byte for byte" begin
    # Values computed by tests/pipeline_libs/jump_fake_worker.py (data_digest,
    # shape_signature) for these exact inputs.
    function cols(s, data)
        D.check_full(s, D.parse_columns(s, D.parse_json(D.canonical_json(data)); partial=false))
    end
    ks = D.schema(D.BudgetedSelect())
    c = cols(ks, KS)
    @test D.data_digest(ks, c) == "9a0de6283e4634213cf43a2713c073449389ab28ee0a44b498c790cc7e660703"
    @test D.signature(D.BudgetedSelect(), c) ==
          "shape:89219c90693bc51313ceedf1d7b15438b94015fae1a780339d07195ef0f91355"
    ga = D.schema(D.Assignment())
    c = cols(ga, GA)
    @test D.data_digest(ga, c) == "461167e475eefb6cf1e2d089145abbf9f6c4786fab923d076dc631e5b0e5d490"
    @test D.signature(D.Assignment(), c) ==
          "shape:7ca1260f34ebd8016acb7242dae74fc23a714999afe6331eb0a8fc6948f09eff"
    empty = Dict("ids" => [], "cost" => [], "value" => [])
    c = cols(ks, empty)
    @test D.data_digest(ks, c) == "cbf44f30a25ba753c8367f090ecd60a284ef76538baefa5c2be0229f45baa7a3"
    @test D.shape_signature(ks, c) ==
          "shape:8119ec4f4fbe9805d9b17805660fc7eb274e6cf27d5925f719b09f9d9b6a0358"
    # Every element type, an unlabelled and an int64-labelled dimension, a non-ASCII
    # name sorted by its UTF-8 bytes, -0.0 written as +0.0, the int64 maximum.
    gs = D.Schema([D.FieldSpec("n", "int64", ["t"]), D.FieldSpec("flag", "bool", ["t"]),
                   D.FieldSpec("m", "float64", ["t", "k"]), D.FieldSpec("lab", "int64", ["k"]),
                   D.FieldSpec("name", "string", String[]), D.FieldSpec("é", "float64", String[])],
                  ["t" => nothing, "k" => "lab"])
    gd = Dict("n" => [-5, typemax(Int64), 0], "flag" => [true, false, true],
              "m" => [[0.1, 1e300], [-2.5, 0.0], [3.0, 7.0]], "lab" => [10, -3], "name" => "zé",
              "é" => -0.0)
    c = cols(gs, gd)
    @test D.data_digest(gs, c) == "201aabe99a686326e2f8ccdd1c42cd3910176ea6c272831eafcdad0cca6b2009"
    @test D.shape_signature(gs, c) ==
          "shape:288a72f6d5c33dd4ae8f898696b9912947b83e3fa30a322d63d0fa6833af7903"

    # The positional axis is second in the grid. The unused axis and UTF-8 label
    # also distinguish declaration order from the canonical dimension order.
    mixed = D.Schema([D.FieldSpec("earlier", "float64", ["z"]),
                      D.FieldSpec("grid", "int64", ["é", "z"]),
                      D.FieldSpec("ids", "string", ["é"])],
                     ["é" => "ids", "z" => nothing, "unused" => nothing])
    mixed_shape = "shape:8f607dad46383c9373504e402a435961694f927178659f604256e579ddb015fe"
    data = Dict("earlier" => [1.0, 2.0, 3.0], "grid" => [[1, 2, 3], [4, 5, 6]],
                "ids" => ["β", "é"])
    baseline = cols(mixed, data)
    @test D.shape_signature(mixed, baseline) == mixed_shape
    changed = cols(mixed, merge(data, Dict("grid" => [[9, 2, 3], [4, 5, 6]])))
    @test D.shape_signature(mixed, changed) == mixed_shape
    @test D.data_digest(mixed, changed) != D.data_digest(mixed, baseline)
    permuted = cols(mixed, merge(data, Dict("ids" => reverse(data["ids"]))))
    @test D.shape_signature(mixed, permuted) ==
          "shape:0d86eee793b6a68cb66d59c4fd66a8265caf6b87ca13f65511245d89f929a557"

    # Direct calls may omit fields or use columns that check_full would reject.
    partial = copy(baseline)
    delete!(partial, "earlier")
    @test D.shape_signature(mixed, partial) == mixed_shape
    keys_by_dim = D.dimension_keys(mixed, partial)
    @test keys_by_dim == Dict("z" => [0, 1, 2], "unused" => [], "é" => ["β", "é"])
    @test keys_by_dim["é"] !== partial["ids"].values
    partial["earlier"] = D.Column([1], [1.0])
    @test D.shape_signature(mixed, partial) ==
          "shape:4944b0bfecdc261a5432791d2df5aac70274cc2c7478e5e4ee7115307357e011"
    delete!(partial, "earlier")
    zero_positional = "shape:1f6b63bf04331027a7723fcfca5cd7e37b379c143f9104769d2c921549474368"
    for n in (0, -1)
        partial["grid"] = D.Column([2, n], Int[])
        @test D.shape_signature(mixed, partial) == zero_positional
    end
    delete!(partial, "grid")
    @test D.shape_signature(mixed, partial) == zero_positional

    scalar = D.Schema([D.FieldSpec("scalar", "int64", String[])], [])
    @test D.shape_signature(scalar, cols(scalar, Dict("scalar" => 8))) ==
          "shape:47fff46f1fe04b129448f02351a276f40908d6c3f3184e4769b7bb8cf35c1104"
end

@testset "strict JSON reading" begin
    bad(text) = try
        D.parse_json(text); nothing
    catch e
        e isa D.Refusal ? e.kind : rethrow()
    end
    @test bad("{\"a\":1,\"a\":2}") == "bad_request"
    @test bad("{\"a\":NaN}") == "bad_request"
    @test bad("{\"a\":Infinity}") == "bad_request"
    @test bad("{\"a\":1e999}") == "bad_request"
    @test bad("{\"a\":1" * "0"^400 * "}") == "bad_request"
    @test D.parse_json("{\"a\":123456789012345678901234567890}")["a"] isa BigInt
    @test bad("{\"a\":\"\\ud800\"}") == "bad_request"
    @test bad("{\"a\":\"\\udc00x\"}") == "bad_request"
    @test D.parse_json("\"\\ud83d\\ude00\"") == "\U1F600"
    @test bad("[" ^ 513 * "]" ^ 513) == "bad_request"
    @test D.parse_json("[" ^ 512 * "]" ^ 512) isa Vector
    @test bad("{} x") == "bad_request"
    @test bad("\"\xff\"") == "bad_request"
    @test D.parse_json("[1, -0.0, 2.5e-3, true, null, \"x\\n\"]") ==
          Any[1, -0.0, 0.0025, true, nothing, "x\n"]
end

@testset "hello, unknown ops, request exactness, ids" begin
    s = Session(models=3, bytes=1000)
    @test s.w.pool.pool_models == 3 && s.w.pool.pool_bytes == 1000
    w = D.Worker()
    r = D.parse_json(D.canonical_json(D.reply_to(w, "{\"id\":1,\"op\":\"hello\",\"settings\":{\"pool_models\":2,\"pool_bytes\":5}}")))
    @test sort(collect(keys(r))) == ["id", "julia", "ok", "packages", "protocol"]
    @test r["protocol"] == 2 && r["julia"] == string(VERSION) && r["packages"]["JuMP"] isa String
    @test kind(rpc(s, "hello"; settings=Dict("pool_models" => 0, "pool_bytes" => 5))) == "bad_request"
    @test kind(rpc(s, "hello"; settings=Dict("pool_models" => 1))) == "bad_request"
    @test kind(rpc(s, "frobnicate")) == "unknown_op"
    @test kind(rpc(s, "describe"; program="budgeted_select", extra=1)) == "bad_request"
    @test kind(rpc(s, "describe")) == "bad_request"
    @test kind(rpc(s, "describe"; program=true)) == "bad_request"
    r = D.reply_to(s.w, "{\"id\":1,\"op\":\"describe\",\"program\":\"assignment\"}")
    @test r["error"]["kind"] == "bad_request"   # ids strictly increase
    @test kind(rpc(s, "describe"; program="nope")) == "unknown_program"
    @test D.environment_problem() === nothing
    r = D.reply_to(s.w, "{\"id\":999,\"op\":\"describe\",\"program\":\"\\ud800\"}")
    @test r["error"]["kind"] == "bad_request" && r["id"] == 0
end

@testset "serve: one line per request, nothing else; shutdown and EOF end it" begin
    reqs = join(["{\"id\":1,\"op\":\"hello\",\"settings\":{\"pool_models\":4,\"pool_bytes\":4294967296}}",
                 "not json", "{\"id\":3,\"op\":\"shutdown\"}", "{\"id\":4,\"op\":\"hello\"}"], "\n")
    out = IOBuffer()
    serve(IOBuffer(reqs), out)
    lines = split(String(take!(out)), "\n"; keepempty=false)
    @test length(lines) == 3
    @test [D.parse_json(l)["ok"] for l in lines] == [true, false, true]
    out = IOBuffer()
    serve(IOBuffer("{\"id\":1,\"op\":\"describe\",\"program\":\"budgeted_select\"}\n"), out)
    @test length(split(String(take!(out)), "\n"; keepempty=false)) == 1
end

@testset "describe" begin
    s = Session()
    r = rpc(s, "describe"; program="budgeted_select")
    @test r["program"] == "budgeted_select" && r["update"] == true
    @test r["components"] == ["max_items"]
    @test r["variables"] == Dict("select" => Dict("index" => ["item"], "domain" => "binary"))
    @test r["schema"]["dims"] == Dict("item" => "ids")
    @test r["schema"]["fields"]["cost"] == Dict("type" => "float64", "dims" => ["item"])
    r = rpc(s, "describe"; program="assignment")
    @test r["variables"]["x"]["index"] == ["item", "bin"]
    @test r["schema"]["fields"]["value"]["dims"] == ["item", "bin"]
    @test rpc(s, "describe"; program="budgeted_select_rebuild")["update"] == false
end

@testset "one-shot solve (v1)" begin
    s = Session()
    r = rpc(s, "solve"; program="budgeted_select", data=merge(KS, Dict("pad" => 1)),
            params=Dict("budget" => 4.0), solver="HiGHS", solver_options=OPTS)
    @test r["solution"] == Dict("selected" => ["a", "c"])
    rec = r["record"]
    @test sort(collect(keys(rec))) == sort(collect(D.RECORD_KEYS))
    @test rec["termination"] == "OPTIMAL" && rec["status"] == "FEASIBLE_POINT"
    @test rec["objective"] == 7.0 && rec["gap"] == 0.0 && rec["variables"] == 3
    @test rec["constraints"] == 1
    @test rec["binding"] == [Dict("name" => "budget", "rows" => 1, "binding" => 1, "min_slack" => 0.0)]
    @test isempty(s.w.pool.models)
    r = rpc(s, "solve"; program="budgeted_select", data=KS, params=Dict("budget" => -1.0),
            solver="HiGHS", solver_options=OPTS)
    @test r["record"]["termination"] == "INFEASIBLE" && r["record"]["objective"] === nothing
    @test r["solution"] == Dict("selected" => nothing)
    @test r["record"]["binding"][1]["min_slack"] === nothing
    @test kind(rpc(s, "solve"; program="budgeted_select", data=KS, params=Dict("budget" => 4.0),
                   solver="Gurobi", solver_options=OPTS)) == "unknown_solver"
    @test kind(rpc(s, "solve"; program="budgeted_select", data=KS, params=Dict("budget" => 4.0),
                   solver="HiGHS", solver_options=Dict("no_such_option" => 1))) == "bad_request"
    @test kind(rpc(s, "solve"; program="budgeted_select", data=KS, params=Dict("budget" => 4.0),
                   solver="NoLimits", solver_options=Dict())) == "solve_failed"
end

@testset "a session: build once, change in place" begin
    s = Session()
    r = open_ks(s)
    @test r["ok"] && r["handle"] == "h1"
    @test r["digest"] == "9a0de6283e4634213cf43a2713c073449389ab28ee0a44b498c790cc7e660703"
    @test r["signature"] == "shape:89219c90693bc51313ceedf1d7b15438b94015fae1a780339d07195ef0f91355"
    t = r["timings"]
    @test t["path"] == "built" && t["build_seconds"] > 0 && t["update_seconds"] == 0
    @test t["solve_seconds"] == 0 && t["start_source"] === nothing && t["start_accepted"] === nothing
    @test t["pool"] == Dict("models" => 1, "bytes" => live(s, "h1").bytes, "evicted" => 0, "evictions" => 0)
    @test sort(collect(keys(t))) == sort(["path", "build_seconds", "update_seconds", "transfer_seconds",
                                          "solve_seconds", "start_source", "start_accepted", "pool"])
    model = live(s, "h1").model
    r = solve_h(s, "h1")
    @test r["solution"] == Dict("selected" => ["a", "c"]) && r["handle"] == "h1"
    @test r["timings"]["path"] == "reused" && r["timings"]["solve_seconds"] > 0
    @test r["timings"]["update_seconds"] == 0 && r["timings"]["build_seconds"] == 0

    # numbers only: updated in place, the same JuMP model object, a new answer
    r = rpc(s, "update"; handle="h1", data=Dict("value" => [3.0, 2.5, 1.0]), params=nothing,
            components=Dict())
    @test r["timings"]["path"] == "updated" && r["timings"]["build_seconds"] == 0
    @test r["signature"] == "shape:89219c90693bc51313ceedf1d7b15438b94015fae1a780339d07195ef0f91355"
    @test live(s, "h1").model === model
    @test solve_h(s, "h1")["solution"] == Dict("selected" => ["a", "b"])
    # nothing changed: reused
    r = rpc(s, "update"; handle="h1", data=Dict(), params=nothing, components=Dict())
    @test r["timings"]["path"] == "reused" && r["timings"]["update_seconds"] == 0
    # params and a component, in place
    r = rpc(s, "update"; handle="h1", data=Dict(), params=Dict("budget" => 1.0), components=Dict())
    @test r["timings"]["path"] == "updated"
    @test solve_h(s, "h1")["solution"] == Dict("selected" => ["a"])
    r = rpc(s, "update"; handle="h1", data=Dict("value" => [3.0, 2.5, 4.0]),
            params=Dict("budget" => 4.0, "max_items" => 1), components=Dict("max_items" => true))
    @test r["timings"]["path"] == "updated" && live(s, "h1").model === model
    r = solve_h(s, "h1")
    @test r["solution"] == Dict("selected" => ["c"]) && r["record"]["constraints"] == 2
    @test length(r["record"]["binding"]) == 1
    # the standing cap's right-hand side, in place
    r = rpc(s, "update"; handle="h1", data=Dict(), params=Dict("budget" => 4.0, "max_items" => 2),
            components=Dict())
    @test r["timings"]["path"] == "updated" && live(s, "h1").model === model
    @test solve_h(s, "h1")["solution"] == Dict("selected" => ["a", "c"])
    r = rpc(s, "update"; handle="h1", data=Dict(), params=Dict("budget" => 4.0, "max_items" => 1),
            components=Dict())
    @test solve_h(s, "h1")["solution"] == Dict("selected" => ["c"])
    r = rpc(s, "update"; handle="h1", data=Dict(), params=nothing, components=Dict("max_items" => false))
    @test r["timings"]["path"] == "updated"
    r = solve_h(s, "h1")
    @test r["solution"] == Dict("selected" => ["a", "c"]) && r["record"]["constraints"] == 1
    @test live(s, "h1").model === model

    # fix, free and start
    r = rpc(s, "fix"; handle="h1", values=Dict("select" => Dict("keys" => [["b"]], "values" => [1])))
    @test r["fixed"] == 1 && r["timings"]["path"] == "reused" && r["timings"]["solve_seconds"] == 0
    @test solve_h(s, "h1")["solution"] == Dict("selected" => ["a", "b"])
    r = rpc(s, "fix"; handle="h1", values=Dict("select" => Dict("keys" => [["a"]], "values" => [0])))
    @test r["fixed"] == 2
    @test solve_h(s, "h1")["solution"] == Dict("selected" => ["b"])
    r = rpc(s, "free"; handle="h1", targets=Dict("select" => Dict("keys" => [["a"]])))
    @test r["fixed"] == 1
    @test solve_h(s, "h1")["solution"] == Dict("selected" => ["a", "b"])
    r = rpc(s, "free"; handle="h1", targets="all")
    @test r["fixed"] == 0
    r = solve_h(s, "h1")
    @test r["solution"] == Dict("selected" => ["a", "c"])
    @test r["record"]["objective"] == 7.0  # binaries kept their 0..1 bounds through fix/free
    r = rpc(s, "start"; handle="h1", source="last", values=Dict())
    @test r["started"] == 3 && r["timings"]["start_source"] == "last"
    r = solve_h(s, "h1")
    @test r["solution"] == Dict("selected" => ["a", "c"])
    @test r["timings"]["start_source"] == "last" && r["timings"]["start_accepted"] === nothing
    r = rpc(s, "start"; handle="h1", source="values",
            values=Dict("select" => Dict("keys" => [["b"]], "values" => [1.0])))
    @test r["started"] == 1 && r["timings"]["start_source"] == "values"
    @test solve_h(s, "h1")["solution"] == Dict("selected" => ["a", "c"])  # a start never changes the optimum
    r = rpc(s, "start"; handle="h1", source="none", values=Dict())
    @test r["started"] == 0 && r["timings"]["start_source"] === nothing

    # limits apply to one solve and are restored
    gap_before = get_attribute(live(s, "h1").model, MOI.RelativeGapTolerance())
    r = solve_h(s, "h1"; limits=Dict("time_limit" => 5, "node_limit" => 10, "mip_rel_gap" => 0.5,
                                     "solution_limit" => 3))
    @test r["ok"]
    @test get_attribute(live(s, "h1").model, MOI.RelativeGapTolerance()) == gap_before
    @test get_attribute(live(s, "h1").model, MOI.NodeLimit()) === nothing

    r = rpc(s, "close"; handle="h1")
    @test r == Dict("id" => s.id, "ok" => true, "handle" => "h1", "pooled" => true)
    @test kind(solve_h(s, "h1")) == "unknown_handle"
    @test kind(rpc(s, "close"; handle="h1")) == "unknown_handle"
end

@testset "assignment: the two-dimensional reference" begin
    s = Session()
    r = open_ga(s)
    @test r["digest"] == "461167e475eefb6cf1e2d089145abbf9f6c4786fab923d076dc631e5b0e5d490"
    r = solve_h(s, "h1")
    @test r["solution"] == Dict("assigned" => [["i1", "b2"], ["i2", "b3"]])
    rec = r["record"]
    @test rec["objective"] == 8.0 && rec["variables"] == 6 && rec["constraints"] == 5
    @test [row["name"] for row in rec["binding"]] == ["one_bin", "capacity"]
    @test [row["rows"] for row in rec["binding"]] == [2, 3]
    @test rec["binding"][1]["binding"] == 2 && rec["binding"][1]["min_slack"] == 0.0
    @test rec["binding"][2]["min_slack"] == 1.0
    model = live(s, "h1").model
    # the objective coefficients alone, in place, then back
    r = rpc(s, "update"; handle="h1", data=Dict("value" => [[5.0, 1.0, 1.0], [1.0, 1.0, 7.0]]),
            params=nothing, components=Dict())
    @test r["timings"]["path"] == "updated" && live(s, "h1").model === model
    r = solve_h(s, "h1")
    @test r["solution"] == Dict("assigned" => [["i1", "b1"], ["i2", "b3"]]) && r["record"]["objective"] == 12.0
    rpc(s, "update"; handle="h1", data=Dict("value" => GA["value"]), params=nothing, components=Dict())
    @test solve_h(s, "h1")["record"]["objective"] == 8.0
    r = rpc(s, "update"; handle="h1", data=Dict("capacity" => [2.0, 2.5, 1.0]), params=nothing,
            components=Dict())
    @test r["timings"]["path"] == "updated" && live(s, "h1").model === model
    @test solve_h(s, "h1")["solution"] == Dict("assigned" => [["i1", "b1"], ["i2", "b2"]])
    r = rpc(s, "update"; handle="h1", data=Dict("weight" => [[1.0, 1.0, 1.0], [2.0, 3.0, 2.0]]),
            params=nothing, components=Dict())
    @test r["timings"]["path"] == "updated"
    # i2 fits only b1 (weight 2 <= 2) now: i2 b1 (4) + i1 b2 (2)
    @test solve_h(s, "h1")["solution"] == Dict("assigned" => [["i1", "b2"], ["i2", "b1"]])
    r = rpc(s, "update"; handle="h1", data=Dict("weight" => GA["weight"], "capacity" => GA["capacity"],
                                                "value" => [[1.0, 2.0, 0.0], [4.0, 5.5, 6.0]]),
            params=Dict("max_per_bin" => 0), components=Dict("max_per_bin" => true))
    @test r["timings"]["path"] == "updated" && live(s, "h1").model === model
    r = solve_h(s, "h1")
    @test r["solution"] == Dict("assigned" => []) && r["record"]["constraints"] == 8
    @test [row["name"] for row in r["record"]["binding"]] == ["one_bin", "capacity", "max_per_bin"]
    r = rpc(s, "update"; handle="h1", data=Dict(), params=Dict("max_per_bin" => 1), components=Dict())
    @test r["timings"]["path"] == "updated"
    @test solve_h(s, "h1")["solution"] == Dict("assigned" => [["i1", "b2"], ["i2", "b3"]])
    r = rpc(s, "fix"; handle="h1", values=Dict("x" => Dict("keys" => [["i2", "b3"]], "values" => [0])))
    @test r["fixed"] == 1
    @test solve_h(s, "h1")["solution"] == Dict("assigned" => [["i1", "b1"], ["i2", "b2"]])
    @test kind(rpc(s, "update"; handle="h1", data=Dict(), params=Dict("other" => 1),
                   components=Dict())) == "bad_request"
    @test kind(rpc(s, "update"; handle="h1", data=Dict(), params=Dict(),
                   components=Dict())) == "bad_request"  # max_per_bin attached, no cap
    @test kind(rpc(s, "update"; handle="h1", data=Dict("bins" => ["b1", "b2", "bX"]),
                   params=nothing, components=Dict())) == "shape_changed"
end

@testset "rebuild: a program with no update! hook, nothing lost" begin
    s = Session()
    r = open_ks(s; program="budgeted_select_rebuild")
    model = live(s, "h1").model
    rpc(s, "fix"; handle="h1", values=Dict("select" => Dict("keys" => [["b"]], "values" => [1])))
    @test solve_h(s, "h1")["solution"] == Dict("selected" => ["a", "b"])
    rpc(s, "start"; handle="h1", source="last", values=Dict())
    r = rpc(s, "update"; handle="h1", data=Dict("value" => [3.0, 2.5, 1.0]), params=nothing,
            components=Dict())
    t = r["timings"]
    @test t["path"] == "rebuilt" && t["build_seconds"] > 0 && t["start_source"] == "last"
    lm = live(s, "h1")
    @test lm.model !== model && length(lm.fixed) == 1 && lm.last.handle == "h1"
    @test is_fixed(lm.index.all[2]) && start_value(lm.index.all[1]) == 1.0
    @test solve_h(s, "h1")["solution"] == Dict("selected" => ["a", "b"])
end

@testset "the pool: keyed reuse, release, LRU eviction" begin
    s = Session(models=2)
    open_ks(s)                                              # h1, model 1
    rpc(s, "fix"; handle="h1", values=Dict("select" => Dict("keys" => [["c"]], "values" => [0])))
    solve_h(s, "h1")
    rpc(s, "close"; handle="h1")
    r = open_ks(s)                                          # h2: a pool hit, same data
    @test r["handle"] == "h2" && r["timings"]["path"] == "reused"
    @test r["timings"]["pool"]["models"] == 1
    lm = live(s, "h2")
    @test isempty(lm.fixed) && lm.start_source === nothing && lm.last.handle == "h1"
    @test rpc(s, "start"; handle="h2", source="last", values=Dict())["started"] == 3
    r = open_ks(s)                                          # h3: h2 holds model 1, so a build
    @test r["timings"]["path"] == "built" && r["timings"]["pool"]["models"] == 2
    rpc(s, "close"; handle="h3")
    r = open_ks(s; data=merge(KS, Dict("value" => [1.0, 1.0, 1.0])))  # h4: hit on model 2, updated
    @test r["timings"]["path"] == "updated" && r["timings"]["pool"]["models"] == 2
    # a new shape: model 3; least recent is model 1 (h2), which is evicted though held
    solve_h(s, "h4")                                        # h4's model is the most recent
    r = open_ks(s; data=Dict("ids" => ["x"], "cost" => [1.0], "value" => [1.0]))
    @test r["handle"] == "h5" && r["timings"]["pool"]["evicted"] == 1
    @test r["timings"]["pool"]["evictions"] == 1 && r["timings"]["pool"]["models"] == 2
    @test kind(solve_h(s, "h2")) == "evicted"
    @test kind(rpc(s, "fix"; handle="h2", values=Dict())) == "evicted"
    @test rpc(s, "close"; handle="h2")["pooled"] == false
    @test kind(rpc(s, "close"; handle="h2")) == "unknown_handle"
    # an error changes no recency: h4's failed op leaves h4 least recent
    solve_h(s, "h5")
    @test kind(rpc(s, "fix"; handle="h4", values=Dict("nope" => Dict("keys" => [])))) == "unknown_group"
    r = open_ks(s; data=Dict("ids" => ["x", "y"], "cost" => [1.0, 1.0], "value" => [1.0, 1.0]))
    @test r["timings"]["pool"]["evicted"] == 1
    @test kind(solve_h(s, "h4")) == "evicted"
    @test solve_h(s, "h5")["ok"]
    # the byte cap: every open evicts all others, never the one it serves
    b = Session(bytes=1)
    open_ks(b)
    r = open_ga(b)
    @test r["timings"]["pool"]["models"] == 1 && r["timings"]["pool"]["evicted"] == 1
    @test solve_h(b, "h2")["ok"] && kind(solve_h(b, "h1")) == "evicted"
    # the key includes the solver options, compared as an object
    o = Session()
    open_ks(o; options=Dict("threads" => 1, "random_seed" => 0)); rpc(o, "close"; handle="h1")
    @test open_ks(o; options=Dict("random_seed" => 0, "threads" => 1))["timings"]["path"] == "reused"
    rpc(o, "close"; handle="h2")
    @test open_ks(o; options=Dict("threads" => 1))["timings"]["path"] == "built"
end

@testset "models with different HiGHS threads solve side by side in one worker" begin
    s = Session(models=8)
    handles = String[]
    for threads in (2, 1, 2, 1)
        r = open_ks(s; options=Dict("threads" => threads, "mip_rel_gap" => 0))
        push!(handles, r["handle"])
        rec = solve_h(s, r["handle"])["record"]
        @test (rec["termination"], rec["objective"]) == ("OPTIMAL", 7.0)
    end
    for h in handles  # every live model again, each on its own count
        @test solve_h(s, h)["record"]["termination"] == "OPTIMAL"
    end
end

@testset "every error kind, and an error changes nothing" begin
    s = Session()
    open_ks(s)
    lm = live(s, "h1")
    digest, version = lm.digest, lm.version
    @test kind(open_ks(s; program="nope")) == "unknown_program"
    @test kind(open_ks(s; solver="Gurobi")) == "unknown_solver"
    @test kind(open_ks(s; components=Dict("nope" => true))) == "unknown_component"
    @test kind(open_ks(s; components=Dict("max_items" => 1))) == "bad_request"
    @test kind(open_ks(s; components=Dict("max_items" => true))) == "bad_request"
    @test kind(open_ks(s; params=Dict())) == "bad_request"
    @test kind(open_ks(s; options=Dict("threads" => [1]))) == "bad_request"
    bad_data(data) = kind(open_ks(s; data))
    @test bad_data(Dict("ids" => ["a"], "cost" => [1.0])) == "bad_data"
    @test bad_data(merge(KS, Dict("extra" => [1]))) == "bad_data"
    @test bad_data(merge(KS, Dict("cost" => [1.0, 2.0]))) == "bad_data"
    @test bad_data(merge(KS, Dict("cost" => [1.0, "x", 2.0]))) == "bad_data"
    @test bad_data(merge(KS, Dict("cost" => [1.0, [2.0], 3.0]))) == "bad_data"
    @test bad_data(merge(KS, Dict("cost" => [1, 2^53 + 1, 3]))) == "bad_data"
    # the schema refuses them, not the solver (an objective coefficient HiGHS would take)
    for big in (-2^53 - 1, typemin(Int))  # abs(typemin(Int)) is negative in Int64
        r = open_ks(s; data=merge(KS, Dict("value" => [1, big, 3])))
        @test kind(r) == "bad_data" && occursin("2^53", r["error"]["message"])
    end
    r = open_ks(s; data=merge(KS, Dict("value" => [1, 2^53, 3])))
    @test r["ok"] && rpc(s, "close"; handle=r["handle"])["pooled"]
    @test bad_data(merge(KS, Dict("cost" => [1, 2^53, 3]))) == "bad_data"  # HiGHS refuses 9e15
    # an update the solver refuses leaves the handle as it was
    m0 = live(s, "h1")
    r = rpc(s, "update"; handle="h1", data=Dict("cost" => [1.0, 1e300, 3.0]), params=nothing,
            components=Dict())
    @test kind(r) == "bad_data" && occursin("was rebuilt", r["error"]["message"])  # never silent
    @test live(s, "h1").digest == digest && live(s, "h1").version == version
    @test bad_data(merge(KS, Dict("ids" => ["a", "a", "c"]))) == "bad_data"
    @test bad_data(merge(KS, Dict("cost" => Dict("arrow" => Dict())))) == "bad_data"
    @test bad_data(merge(KS, Dict("budget" => Dict("arrow" => Dict())))) == "bad_data"
    @test kind(open_ga(s; data=merge(GA, Dict("value" => [[1.0, 2.0], [4.0, 5.5, 6.0]])))) == "bad_data"
    @test kind(rpc(s, "update"; handle="h1", data=Dict("ids" => ["a", "b", "z"]), params=nothing,
                   components=Dict())) == "shape_changed"
    @test kind(rpc(s, "update"; handle="h1", data=Dict("cost" => [1.0]), params=nothing,
                   components=Dict())) == "bad_data"
    @test kind(rpc(s, "update"; handle="h9", data=Dict(), params=nothing, components=Dict())) == "unknown_handle"
    fixv(v) = kind(rpc(s, "fix"; handle="h1", values=v))
    @test fixv(Dict("nope" => Dict("keys" => [], "values" => []))) == "unknown_group"
    @test fixv(Dict("select" => Dict("keys" => [["z"]], "values" => [1]))) == "unknown_key"
    @test fixv(Dict("select" => Dict("keys" => [["a"]], "values" => [0.5]))) == "bad_value"
    @test fixv(Dict("select" => Dict("keys" => [["a"]], "values" => [true]))) == "bad_request"
    @test fixv(Dict("select" => Dict("keys" => [["a"], ["a"]], "values" => [1, 1]))) == "bad_request"
    @test fixv(Dict("select" => Dict("keys" => ["a"], "values" => [1]))) == "bad_request"
    @test fixv(Dict("select" => Dict("keys" => [["a"]]))) == "bad_request"
    @test kind(rpc(s, "free"; handle="h1", targets="some")) == "bad_request"
    @test kind(rpc(s, "start"; handle="h1", source="last", values=Dict())) == "no_solution"
    @test kind(rpc(s, "start"; handle="h1", source="none",
                   values=Dict("select" => Dict("keys" => [], "values" => [])))) == "bad_request"
    @test kind(rpc(s, "start"; handle="h1", source="other", values=Dict())) == "bad_request"
    @test kind(solve_h(s, "h1"; limits=Dict("node_limit" => 0))) == "bad_request"
    @test kind(solve_h(s, "h1"; limits=Dict("time_limit" => 0))) == "bad_request"
    @test kind(solve_h(s, "h1"; limits=Dict("node_limit" => 1.5))) == "bad_request"
    @test kind(solve_h(s, "h1"; limits=Dict("gap" => 1))) == "bad_request"
    @test kind(rpc(s, "search"; handle="h1", search="nope", params=Dict(), seed=0,
                   limits=Dict(), round_limits=Dict())) == "unknown_search"
    @test lm.digest == digest && lm.version == version && isempty(lm.fixed) && lm.last === nothing
    # bad_limits and solve_failed: a solver that cannot apply a limit and always raises
    r = open_ks(s; solver="NoLimits", options=Dict())
    @test r["ok"]
    h = r["handle"]
    @test kind(solve_h(s, h; limits=Dict("node_limit" => 5))) == "bad_limits"
    @test kind(solve_h(s, h; limits=Dict())) == "solve_failed"
    # environment: a project with no resolved manifest
    dir = mktempdir()
    touch(joinpath(dir, "Project.toml"))
    old = Base.ACTIVE_PROJECT[]
    try
        Base.ACTIVE_PROJECT[] = joinpath(dir, "Project.toml")
        @test D.environment_problem() isa String
        @test kind(rpc(s, "hello"; settings=Dict("pool_models" => 1, "pool_bytes" => 1))) == "environment"
    finally
        Base.ACTIVE_PROJECT[] = old
    end
end

@testset "Arrow references: read whole, checked, the same digest as JSON" begin
    Arrow = D.Arrow
    dir = mktempdir()
    function arrow_ref(name, values; shape=[length(values)], file=true, column=:values, digest=nothing)
        path = joinpath(dir, name)
        open(path, "w") do io
            Arrow.write(io, NamedTuple{(column,)}((values,)); file)
        end
        sha = digest === nothing ? bytes2hex(D.sha256(read(path))) : digest
        return Dict("arrow" => Dict("path" => path, "sha256" => sha, "shape" => shape))
    end
    s = Session()
    # the same values by Arrow and by JSON: the same digest, signature and answer
    data = merge(KS, Dict("cost" => arrow_ref("cost.arrow", [1.0, 2.0, 3.0]),
                          "ids" => arrow_ref("ids.arrow", ["a", "b", "c"])))
    r = open_ks(s; data)
    @test r["ok"] && r["digest"] == "9a0de6283e4634213cf43a2713c073449389ab28ee0a44b498c790cc7e660703"
    @test r["signature"] == "shape:89219c90693bc51313ceedf1d7b15438b94015fae1a780339d07195ef0f91355"
    @test solve_h(s, r["handle"])["solution"] == Dict("selected" => ["a", "c"])
    @test isfile(joinpath(dir, "cost.arrow"))  # the worker never keeps, moves or deletes it
    # two dimensions, row-major (first dimension outermost), -0.0 as +0.0
    ga = merge(GA, Dict("value" => arrow_ref("v.arrow", [1.0, 2.0, -0.0, 4.0, 5.5, 6.0]; shape=[2, 3])))
    r = open_ga(s; data=ga)
    @test r["digest"] == "461167e475eefb6cf1e2d089145abbf9f6c4786fab923d076dc631e5b0e5d490"
    @test solve_h(s, r["handle"])["solution"] == Dict("assigned" => [["i1", "b2"], ["i2", "b3"]])
    # an update by Arrow
    h = r["handle"]
    r = rpc(s, "update"; handle=h, data=Dict("capacity" => arrow_ref("cap.arrow", [2.0, 2.5, 1.0])),
            params=nothing, components=Dict())
    @test r["timings"]["path"] == "updated" && r["timings"]["transfer_seconds"] >= 0
    @test solve_h(s, h)["solution"] == Dict("assigned" => [["i1", "b1"], ["i2", "b2"]])
    # every defect is bad_data naming the field, and changes nothing
    lm = live(s, h)
    digest, version = lm.digest, lm.version
    bad(ref) = kind(rpc(s, "update"; handle=h, data=Dict("capacity" => ref), params=nothing,
                        components=Dict()))
    good = arrow_ref("c.arrow", [1.0, 1.0, 1.0])
    with(f) = Dict("arrow" => merge(good["arrow"], f))
    @test bad(with(Dict("sha256" => "0"^64))) == "bad_data"
    @test bad(with(Dict("path" => "c.arrow"))) == "bad_data"                 # not absolute
    @test bad(with(Dict("path" => joinpath(dir, "missing.arrow")))) == "bad_data"
    @test bad(with(Dict("shape" => [3, 1]))) == "bad_data"                     # one length per dim
    @test bad(with(Dict("shape" => [-3]))) == "bad_data"
    @test bad(with(Dict("shape" => [2]))) == "bad_data"                        # 3 values, not 2
    @test bad(Dict("arrow" => merge(good["arrow"], Dict("extra" => 1)))) == "bad_data"
    @test bad(arrow_ref("s.arrow", [1.0, 1.0, 1.0]; file=false)) == "bad_data"  # a stream
    @test bad(arrow_ref("n.arrow", [1.0, 1.0, 1.0]; column=:other)) == "bad_data"
    @test bad(arrow_ref("i.arrow", [1, 1, 1])) == "bad_data"                   # int64, not float64
    @test bad(arrow_ref("m.arrow", [1.0, missing, 1.0])) == "bad_data"         # a null
    @test bad(arrow_ref("f.arrow", [1.0, Inf, 1.0])) == "bad_data"
    garbage = joinpath(dir, "g.arrow")
    write(garbage, "ARROW1\0\0garbageARROW1")
    @test bad(Dict("arrow" => Dict("path" => garbage, "sha256" => bytes2hex(D.sha256(read(garbage))),
                                   "shape" => [3]))) == "bad_data"
    r = rpc(s, "update"; handle=h, data=Dict("capacity" => with(Dict("sha256" => "0"^64))),
            params=nothing, components=Dict())
    @test occursin("capacity", r["error"]["message"])
    @test lm.digest == digest && lm.version == version
    # a scalar field takes no Arrow reference; a label field by Arrow is checked for duplicates
    @test kind(open_ks(s; data=merge(KS, Dict("ids" => arrow_ref("d.arrow", ["a", "a", "c"]))))) == "bad_data"
end

@testset "the seeded draw is the spec's SplitMix64 and partial Fisher-Yates" begin
    g = D.SplitMix64(0)
    @test [D.next!(g) for _ in 1:3] == [0xe220a8397b1dcdaf, 0x6e789e6aa1b965f4, 0x06c45d188009454f]
    # the neighbourhoods the Python suite pins for seed 7 over A..F, two per round
    g = D.SplitMix64(7)
    keys = collect(1:6)  # A..F
    @test [D.draw!(g, keys, 2), D.draw!(g, keys, 2)] == [[4, 6], [1, 5]]  # [D, F], [A, E]
    @test keys == collect(1:6)
    # ascending key order: groups by name bytes, strings by UTF-8 bytes, integers numerically
    @test D.key_less((UInt8[0x61], D.KeyElem["b"]), (UInt8[0x62], D.KeyElem["a"]))
    @test D.key_less((UInt8[0x61], D.KeyElem["Z"]), (UInt8[0x61], D.KeyElem["a"]))
    @test D.key_less((UInt8[0x61], D.KeyElem[2]), (UInt8[0x61], D.KeyElem[10]))
    @test D.key_less((UInt8[0x61], D.KeyElem["i", "b2"]), (UInt8[0x61], D.KeyElem["i", "b3"]))
    @test !D.key_less((UInt8[0x61], D.KeyElem["x"]), (UInt8[0x61], D.KeyElem["x"]))
end

@testset "search: the seeded trajectory, in place, the record's meaning" begin
    s = Session()
    BUILDS[] = 0
    r = open_ks(s; program="budgeted_select_counting", data=SEARCH_KS, params=Dict("budget" => 9.0))
    h = r["handle"]
    @test BUILDS[] == 1
    lm = live(s, h)
    model, nvars, ncons = lm.model, num_variables(lm.model), num_constraints(lm.model; count_variable_in_set_constraints=true)
    # the fake suite's fixture: the poor point {F} stands; seed 7 gives the pinned trajectory
    stand!(s, h, ["F"])
    r = search_h(s, h)
    @test r["ok"]
    @test r["solution"] == Dict("selected" => ["D", "E", "F"])
    @test rows(r) == [(1, 9.0, true, 2), (2, 11.5, true, 2), (3, 11.5, false, 2), (4, 11.5, false, 2),
                      (5, 11.5, false, 2)]
    rec = r["record"]
    @test rec["termination"] == "SEARCH_DONE" && rec["status"] == "FEASIBLE_POINT"
    @test rec["objective"] == 11.5 && rec["bound"] == 12.0          # the kept record's bound, never a round's
    @test rec["gap"] ≈ 0.5 / 11.5 && rec["solver"] == "HiGHS"
    @test rec["binding"][1]["name"] == "budget" && rec["binding"][1]["min_slack"] == 0.0  # at the incumbent
    t = r["timings"]
    @test t["path"] == "reused" && t["build_seconds"] == 0 && t["solve_seconds"] > 0
    @test t["update_seconds"] > 0 && t["start_accepted"] === nothing && t["start_source"] === nothing
    # a round costs bound changes and a solve, never a rebuild
    @test BUILDS[] == 1 && live(s, h).model === model && num_variables(model) == nvars
    @test num_constraints(model; count_variable_in_set_constraints=true) == ncons
    @test all(v -> !is_fixed(v) && start_value(v) === nothing, lm.index.all)
    # the incumbent is the last solution, found by this handle under this state: it stands
    @test lm.last.handle == h && lm.last.version == lm.version && lm.last.record == rec
    @test rpc(s, "start"; handle=h, source="last", values=Dict())["started"] == 6
    @test [start_value(v) for v in lm.index.all] == [0.0, 0.0, 0.0, 1.0, 1.0, 1.0]
    rpc(s, "start"; handle=h, source="none", values=Dict())
    r = search_h(s, h; params=Dict("free" => 2, "stall" => 1))
    @test rows(r)[1][2] == 11.5 && r["record"]["bound"] == 12.0  # stood: no first solve
    # the same seed, the same trajectory; a start in effect forbids standing, and is restored
    stand!(s, h, ["F"])
    r2 = search_h(s, h)
    rpc(s, "start"; handle=h, source="values", values=Dict("select" => Dict("keys" => [["F"]], "values" => [1])))
    r3 = search_h(s, h)
    @test rows(r3) == [(1, 12.0, false, 2), (2, 12.0, false, 2), (3, 12.0, false, 2)]
    @test r3["record"]["objective"] == 12.0 && r3["record"]["bound"] ≈ 12.0
    @test r3["timings"]["start_source"] == "values" && r3["timings"]["start_accepted"] === nothing
    @test lm.start_source == "values" && start_value(lm.index.all[6]) == 1.0
    @test count(v -> start_value(v) !== nothing, lm.index.all) == 1
    rpc(s, "start"; handle=h, source="none", values=Dict())
    # the caller's fixes are never freed by a round and survive the search
    rpc(s, "fix"; handle=h, values=Dict("select" => Dict("keys" => [["A"], ["B"]], "values" => [0, 1])))
    r = search_h(s, h; params=Dict("free" => 10, "stall" => 1))
    @test rows(r) == [(1, r["record"]["objective"], false, 4)]        # 6 - 2 caller-fixed
    @test r["solution"]["selected"][1] == "B" && !("A" in r["solution"]["selected"])
    @test length(lm.fixed) == 2 && is_fixed(lm.index.all[1]) && is_fixed(lm.index.all[2])
    @test count(is_fixed, lm.index.all) == 2
    # the round limit, then the time limit, each the stop reason
    r = search_h(s, h; limits=Dict("rounds" => 1))
    @test r["record"]["termination"] == "SEARCH_ROUND_LIMIT" && length(r["trajectory"]) == 1
    r = search_h(s, h; limits=Dict("time_limit" => 1e-9))
    @test r["record"]["termination"] == "SEARCH_TIME_LIMIT" && isempty(r["trajectory"])
    @test r["record"]["status"] == "FEASIBLE_POINT"
    # no incumbent: the first solve finds no point; no round runs
    rpc(s, "fix"; handle=h, values=Dict("select" => Dict("keys" => [["C"], ["F"]], "values" => [1, 1])))
    r = search_h(s, h)
    @test r["record"]["termination"] == "SEARCH_NO_INCUMBENT" && r["record"]["status"] == "NO_SOLUTION"
    @test r["record"]["objective"] === nothing && r["record"]["gap"] === nothing
    @test r["record"]["bound"] === nothing  # an infeasible solve reports no bound
    @test solve_h(s, h)["record"]["bound"] === nothing
    @test isempty(r["trajectory"]) && r["solution"] == Dict("selected" => nothing)
    @test BUILDS[] == 1 && live(s, h).model === model
    # every refusal changes nothing
    version, last = lm.version, lm.last
    @test kind(search_h(s, h; search="nope")) == "unknown_search"
    @test kind(search_h(s, h; params=Dict("free" => 1))) == "bad_request"
    @test kind(search_h(s, h; params=Dict("free" => 0, "stall" => 1))) == "bad_request"
    @test kind(search_h(s, h; params=Dict("free" => 1, "stall" => 1, "x" => 1))) == "bad_request"
    for seed in (-1, 2^53, 1.5, true)
        @test kind(search_h(s, h; seed)) == "bad_request"
    end
    @test kind(search_h(s, h; limits=Dict("rounds" => 0))) == "bad_request"
    @test kind(search_h(s, h; limits=Dict("time_limit" => 0))) == "bad_request"
    @test kind(search_h(s, h; limits=Dict("nodes" => 1))) == "bad_request"
    @test kind(search_h(s, h; round_limits=Dict("node_limit" => 0))) == "bad_request"
    @test kind(search_h(s, "h99")) == "unknown_handle"
    @test lm.version == version && lm.last === last && length(lm.fixed) == 4
    r = open_ks(s; solver="NoLimits", options=Dict())
    @test kind(search_h(s, r["handle"]; round_limits=Dict("node_limit" => 5))) == "bad_limits"
    @test kind(search_h(s, r["handle"]; round_limits=Dict())) == "solve_failed"
    # a point whose objective the solver reports infinite: a named refusal, nothing changed
    r = open_ks(s; data=Dict("ids" => ["a", "b", "c"], "cost" => [1.0, 1.0, 1.0],
                             "value" => [1e20, 2.0, 3.0]), params=Dict("budget" => 2.0))
    inf = live(s, r["handle"])
    rec = solve_h(s, r["handle"])["record"]
    @test rec["status"] == "FEASIBLE_POINT" && rec["objective"] === nothing
    last_inf = inf.last
    for (hood, stall) in ((1, 1), (3, 1))
        @test kind(search_h(s, r["handle"]; params=Dict("free" => hood, "stall" => stall))) == "bad_data"
    end
    @test inf.last === last_inf
    # a finite incumbent {b} stands; a round's point (with a) is infinite
    inf.last =D.LastSolution(Float64[0, 1, 0], merge(inf.last.record, Dict{String,Any}("objective" => 2.0)),
                              r["handle"], inf.version)
    last_inf = inf.last
    @test kind(search_h(s, r["handle"]; params=Dict("free" => 3, "stall" => 1))) == "bad_data"
    @test inf.last === last_inf && isempty(inf.fixed)
    @test all(v -> !is_fixed(v) && start_value(v) === nothing, inf.index.all)
    # a two-dimensional group: keys in ascending order, element by element
    r = open_ga(s)
    g = r["handle"]
    lm2 = live(s, g)
    @test [lm2.index.groups[1].keys[p] for p in D.search_candidates(lm2)] ==
          [["i1", "b1"], ["i1", "b2"], ["i1", "b3"], ["i2", "b1"], ["i2", "b2"], ["i2", "b3"]]
    r = search_h(s, g; params=Dict("free" => 3, "stall" => 2))
    @test r["solution"] == Dict("assigned" => [["i1", "b2"], ["i2", "b3"]])
    @test r["record"]["termination"] == "SEARCH_DONE" && length(r["trajectory"]) == 2
end

@testset "search incumbent: each clause of the rule bites on the real worker" begin
    s = Session(models=8)
    h = open_search(s)["handle"]
    # it exists: a model never solved runs the first solve
    @test fresh(no_round(s, h))
    # control: all clauses hold, so the poor point stands (no solve, its objective)
    poor = stale!(s, h)
    r = no_round(s, h)
    @test r["record"]["objective"] == poor && r["timings"]["solve_seconds"] == 0
    # no start values: a start in effect forbids standing (and survives the search)
    stale!(s, h)
    rpc(s, "start"; handle=h, source="last", values=Dict())
    r = no_round(s, h)
    @test fresh(r) && r["timings"]["start_source"] == "last"
    rpc(s, "start"; handle=h, source="none", values=Dict())
    # the same handle: another holder of the pooled model, same data, no fixes, no starts
    stale!(s, h)
    rpc(s, "close"; handle=h)
    r = open_search(s)
    @test r["timings"]["path"] == "reused"
    h = r["handle"]
    @test fresh(no_round(s, h))
    # an update with the same data changes no state: the point stands
    poor = stale!(s, h)
    @test rpc(s, "update"; handle=h, data=Dict("value" => SEARCH_KS["value"]), params=nothing,
              components=Dict())["timings"]["path"] == "reused"
    @test no_round(s, h)["record"]["objective"] == poor
    # the data, in place and by a rebuild
    for program in ("budgeted_select", "budgeted_select_rebuild")
        g = open_search(s; program)["handle"]
        stale!(s, g)
        r = rpc(s, "update"; handle=g, data=Dict("value" => [5.0, 4.0, 4.0, 3.0, 2.4, 6.0]),
                params=nothing, components=Dict())
        @test r["timings"]["path"] == (program == "budgeted_select" ? "updated" : "rebuilt")
        @test fresh(no_round(s, g))
    end
    # the params
    stale!(s, h)
    rpc(s, "update"; handle=h, data=Dict(), params=Dict("budget" => 9.5), components=Dict())
    @test fresh(no_round(s, h))
    # the attached components (the cap's param already standing, so only they change)
    g = open_search(s; params=Dict("budget" => 9.0, "max_items" => 3))["handle"]
    stale!(s, g)
    r = rpc(s, "update"; handle=g, data=Dict(), params=nothing, components=Dict("max_items" => true))
    @test r["timings"]["path"] == "updated"
    @test fresh(no_round(s, g))
    # a fix
    stale!(s, h)
    rpc(s, "fix"; handle=h, values=Dict("select" => Dict("keys" => [["A"]], "values" => [1])))
    @test fresh(no_round(s, h))
    # a free: the optimum under F = 1 (11.5) is poor once F is released
    rpc(s, "free"; handle=h, targets="all")
    rpc(s, "fix"; handle=h, values=Dict("select" => Dict("keys" => [["F"]], "values" => [1])))
    r = solve_h(s, h)
    @test r["record"]["termination"] == "OPTIMAL" && r["record"]["objective"] < SEARCH_OPT
    rpc(s, "free"; handle=h, targets="all")
    @test fresh(no_round(s, h))
end

# --- per-solve limits take effect, for one solve only ----------------------------------

@testset "per-solve limits take effect and never leak into the next solve" begin
    s = Session()
    # the model's own time limit (a solver option) bounds every solve sent without one
    options = merge(Dict{String,Any}(OPTS), Dict("time_limit" => TEST_TIME_LIMIT))
    h = open_search(s; options)["handle"]
    model = live(s, h).model
    clean(r) = r["record"]["termination"] == "OPTIMAL" && r["record"]["objective"] == SEARCH_OPT
    r = solve_h(s, h; limits=Dict("time_limit" => 1e-6))
    @test r["record"]["termination"] == "TIME_LIMIT" && r["record"]["objective"] === nothing
    @test r["solution"] == Dict("selected" => nothing)
    @test clean(solve_h(s, h; limits=Dict()))
    @test get_attribute(model, MOI.TimeLimitSec()) == TEST_TIME_LIMIT
    r = solve_h(s, h; limits=Dict("mip_rel_gap" => 1e9))
    @test r["record"]["objective"] < SEARCH_OPT
    @test clean(solve_h(s, h; limits=Dict()))
    @test get_attribute(model, MOI.RelativeGapTolerance()) == 0.0
    # a solution limit (presolve off, so HiGHS branches): SOLUTION_LIMIT, the optimum unproven
    sl = Dict("ids" => ["a", "b", "c", "d", "e", "f"], "cost" => [10.0, 6.0, 13.0, 9.0, 5.0, 12.0],
              "value" => [10.5, 15.5, 7.5, 12.5, 17.5, 9.5])
    g = open_ks(s; data=sl, params=Dict("budget" => 28.0),
                options=merge(options, Dict("presolve" => "off")))["handle"]
    r = solve_h(s, g; limits=Dict("solution_limit" => 1))
    @test r["record"]["termination"] == "SOLUTION_LIMIT" && r["record"]["gap"] > 0
    r = solve_h(s, g; limits=Dict())
    @test r["record"]["termination"] == "OPTIMAL" && r["record"]["gap"] == 0.0
    @test get_attribute(live(s, g).model, MOI.SolutionLimit()) === nothing
    # a search's round limits apply to every round: a round given no time returns its start
    # (the incumbent), so nothing improves; without them round 1 finds the optimum
    poor = stale!(s, h)
    hood6 = Dict("free" => 6, "stall" => 2)
    r = search_h(s, h; params=hood6, round_limits=Dict("time_limit" => 1e-6))
    @test r["record"]["termination"] == "SEARCH_DONE"
    @test rows(r) == [(1, poor, false, 6), (2, poor, false, 6)]
    @test clean(solve_h(s, h; limits=Dict()))  # the round limit did not leak
    @test get_attribute(model, MOI.TimeLimitSec()) == TEST_TIME_LIMIT
    stale!(s, h)
    r = search_h(s, h; params=hood6, round_limits=Dict())
    @test rows(r) == [(1, SEARCH_OPT, true, 6), (2, SEARCH_OPT, false, 6), (3, SEARCH_OPT, false, 6)]
    # the overall round limit stops it after exactly that many rounds
    r = search_h(s, h; params=Dict("free" => 1, "stall" => 100), limits=Dict("rounds" => 3))
    @test r["record"]["termination"] == "SEARCH_ROUND_LIMIT" && length(r["trajectory"]) == 3
    @test clean(solve_h(s, h; limits=Dict()))
end

# --- a refused update leaves the handle as it was -----------------------------------------

@testset "a refused update leaves the handle as it was, on both reference programs" begin
    s = Session()
    # budgeted_select: b fixed at 1, the cap of one item attached, a start on b. The refused
    # update changes b's value (applied in place) before b's cost (refused): without the
    # rebuild the half-changed model would answer 9.0, not 2.5.
    h = open_ks(s; params=Dict("budget" => 4.0, "max_items" => 1),
                components=Dict("max_items" => true))["handle"]
    rpc(s, "fix"; handle=h, values=Dict("select" => Dict("keys" => [["b"]], "values" => [1])))
    rpc(s, "start"; handle=h, source="values", values=Dict("select" => Dict("keys" => [["b"]], "values" => [1])))
    before = solve_h(s, h)
    @test before["solution"] == Dict("selected" => ["b"]) && before["record"]["objective"] == 2.5
    digest = live(s, h).digest
    r = rpc(s, "update"; handle=h, data=Dict("value" => [3.0, 9.0, 4.0], "cost" => [1.0, 1e300, 3.0]),
            params=nothing, components=Dict())
    @test kind(r) == "bad_data"
    after = solve_h(s, h)
    @test after["solution"] == before["solution"] && after["record"] == merge(before["record"],
          Dict("seconds" => after["record"]["seconds"]))
    @test after["timings"]["start_source"] == "values"
    @test rpc(s, "fix"; handle=h, values=Dict())["fixed"] == 1
    @test rpc(s, "update"; handle=h, data=Dict(), params=nothing, components=Dict())["digest"] == digest
    @test start_value(live(s, h).index.all[2]) == 1.0
    # assignment: x[i2, b3] fixed at 0, max_per_bin attached, a start. The refused update
    # sets value[i1, b1] = 100 (first in update!'s order) before weight[i2, b3] (refused).
    g = open_ga(s; params=Dict("max_per_bin" => 1), components=Dict("max_per_bin" => true))["handle"]
    rpc(s, "fix"; handle=g, values=Dict("x" => Dict("keys" => [["i2", "b3"]], "values" => [0])))
    rpc(s, "start"; handle=g, source="values", values=Dict("x" => Dict("keys" => [["i1", "b1"]], "values" => [1])))
    before = solve_h(s, g)
    @test before["solution"] == Dict("assigned" => [["i1", "b1"], ["i2", "b2"]])
    @test before["record"]["objective"] == 6.5 && before["record"]["constraints"] == 8
    digest = live(s, g).digest
    r = rpc(s, "update"; handle=g, data=Dict("value" => [[100.0, 2.0, 0.0], [4.0, 5.5, 6.0]],
                                             "weight" => [[1.0, 1.0, 1.0], [2.0, 2.0, 1e300]]),
            params=nothing, components=Dict())
    @test kind(r) == "bad_data"
    after = solve_h(s, g)
    @test after["solution"] == before["solution"] && after["record"] == merge(before["record"],
          Dict("seconds" => after["record"]["seconds"]))
    @test after["timings"]["start_source"] == "values"
    @test rpc(s, "fix"; handle=g, values=Dict())["fixed"] == 1
    @test rpc(s, "update"; handle=g, data=Dict(), params=nothing, components=Dict())["digest"] == digest
end

@testset "lifecycle: program bounds and caller overlays" begin
    @testset "compatible cap changes, held and idle" begin
        for mode in (:direct, :conditional, :rebuild),
            (reopen, fixed) in ((false, 2.0), (true, 2.0), (true, 8.0))
            @testset "$mode reopen=$reopen fixed=$fixed" begin
                s = Session()
                p = D.lookup_program("test_lifecycle_$mode")
                opened = lifecycle_open(s, mode, 10.0)
                @test opened["ok"]
                if opened["ok"]
                    h = opened["handle"]
                    @test get(rpc(s, "fix"; handle=h, values=lifecycle_values(["x"], [fixed])),
                              "fixed", nothing) == 1
                    @test get(rpc(s, "start"; handle=h, source="values",
                                  values=lifecycle_values(["y"], [1.0])), "started", nothing) == 1
                    lifecycle_solve_to(s, h, fixed + 10.0)
                    lm = live(s, h)
                    model, builds, updates = lm.model, p.builds, p.updates
                    if reopen
                        @test rpc(s, "close"; handle=h)["ok"]
                        changed = lifecycle_open(s, mode, 3.0)
                    else
                        changed = lifecycle_update(s, h, 3.0)
                    end
                    @test changed["ok"]
                    if changed["ok"]
                        new_handle = changed["handle"]
                        next = live(s, new_handle)
                        @test new_handle == (reopen ? "h2" : h)
                        @test changed["timings"]["path"] == (mode === :rebuild ? "rebuilt" : "updated")
                        @test (next.model === model) == (mode !== :rebuild)
                        @test (p.builds - builds, p.updates - updates) ==
                              (mode === :rebuild ? (1, 0) : (0, 1))
                        # Pinned against the independent Python wire oracle.
                        @test changed["signature"] == opened["signature"] ==
                              "shape:f7891f95975961ac1521222d1097d964c7750c1e5a6277c7a65ecc080eba73be"
                        @test changed["digest"] ==
                              "1a1354b4738f214b3cb6b2b87fcba4fc1d9abdc813f0640ec7c924c525e50cff"
                        if reopen
                            @test isempty(next.fixed) && next.start === nothing && next.start_source === nothing
                            @test all(isnothing, start_value.(next.index.all))
                            @test next.last !== nothing && next.last.handle == h &&
                                  next.last.values ≈ [fixed, 10.0]
                            start = rpc(s, "start"; handle=new_handle, source="last", values=Dict())
                            @test get(start, "started", nothing) == 2
                            @test start_value.(next.index.all) == [fixed, 10.0]
                            @test rpc(s, "start"; handle=new_handle, source="none", values=Dict())["ok"]
                            fresh = search_h(s, new_handle; limits=Dict("time_limit" => 1e-9))
                            @test fresh["ok"] && fresh["record"]["objective"] ≈ 6.0 &&
                                  fresh["timings"]["solve_seconds"] > 0
                        else
                            @test lifecycle_restrictions(next.index.all[1]).fixed == fixed && length(next.fixed) == 1
                            @test next.start == Dict(2 => 1.0) && next.start_source == "values"
                            @test start_value.(next.index.all) == [nothing, 1.0]
                            lifecycle_solve_to(s, h, fixed + 3.0)
                            @test get(rpc(s, "free"; handle=h, targets="all"), "fixed", nothing) == 0
                        end
                        expected = (fixed=nothing, lower=0.0, upper=3.0)
                        @test all(==(expected), lifecycle_restrictions.(next.index.all))
                        lifecycle_solve_to(s, new_handle, 6.0)
                    end
                end
            end
        end
    end

    @testset "retained fix outside the new cap refuses transactionally" begin
        for mode in (:direct, :conditional, :rebuild)
            @testset "$mode" begin
                s = Session(models=2)
                opened = lifecycle_open(s, mode, 10.0; ids=["low", "high"])
                @test opened["ok"]
                if opened["ok"]
                    h = opened["handle"]
                    @test get(rpc(s, "fix"; handle=h, values=lifecycle_values(["low", "high"], [2.0, 8.0])),
                              "fixed", nothing) == 2
                    @test get(rpc(s, "start"; handle=h, source="values", values=lifecycle_values(["low"], [2.0])),
                              "started", nothing) == 1
                    lifecycle_solve_to(s, h, 10.0)
                    @test open_ks(s)["ok"]  # the held model is now the least recent
                    lm = live(s, h)
                    model = lm.model
                    before = lifecycle_state_snapshot(lm)
                    pool = lifecycle_pool_snapshot(s.w.pool)
                    refused = lifecycle_update(s, h, 3.0)
                    @test kind(refused) == "bad_value"
                    @test lifecycle_state_snapshot(live(s, h)) == before
                    @test lifecycle_pool_snapshot(s.w.pool) == pool
                    if mode === :rebuild
                        @test live(s, h).model === model
                    end
                    if kind(refused) == "bad_value"
                        message = refused["error"]["message"]
                        @test all(word -> occursin(word, message), ("quantity", "high", "8", "3"))
                        lifecycle_solve_to(s, h, 10.0)
                        targets = Dict("quantity" => Dict("keys" => [["high"]]))
                        @test get(rpc(s, "free"; handle=h, targets), "fixed", nothing) == 1
                        @test lifecycle_restrictions(live(s, h).index.all[2]).upper == 10.0
                        retry = lifecycle_update(s, h, 3.0)
                        @test retry["ok"] && retry["digest"] ==
                              "91acd3430df5826dd3914b5f1a956ee3b07663469f6ca0ad523322da2099fc9b"
                        lifecycle_solve_to(s, h, 5.0)
                        targets = Dict("quantity" => Dict("keys" => [["low"]]))
                        @test get(rpc(s, "free"; handle=h, targets), "fixed", nothing) == 0
                        @test lifecycle_restrictions(live(s, h).index.all[1]) ==
                              (fixed=nothing, lower=0.0, upper=3.0)
                        lifecycle_solve_to(s, h, 6.0)
                    end
                end
            end
        end
    end

    @testset "program equality survives caller free and pooled release" begin
        for release in ("subset", "all", "pool")
            @testset "$release" begin
                s = Session()
                opened = lifecycle_open(s, :intrinsic, 10.0)
                @test opened["ok"]
                if opened["ok"]
                    h = opened["handle"]
                    for _ in 1:2
                        @test get(rpc(s, "fix"; handle=h, values=lifecycle_values(["x"], [4.0])),
                                  "fixed", nothing) == 1
                    end
                    released = if release == "pool"
                        @test rpc(s, "close"; handle=h)["ok"]
                        reopened = lifecycle_open(s, :intrinsic, 10.0)
                        @test reopened["ok"] && reopened["timings"]["path"] == "reused"
                        reopened["ok"] ? reopened["handle"] : nothing
                    else
                        targets = release == "all" ? "all" : Dict("quantity" => Dict("keys" => [["x"]]))
                        @test get(rpc(s, "free"; handle=h, targets), "fixed", nothing) == 0
                        h
                    end
                    if released !== nothing
                        lm = live(s, released)
                        @test isempty(lm.fixed)
                        @test lifecycle_restrictions(lm.index.all[1]) == (fixed=4.0, lower=nothing, upper=nothing)
                        lifecycle_solve_to(s, released, 14.0)
                    end
                end
            end
        end
    end

    @testset "a conflicting caller fix leaves the valid earlier entry unmodified" begin
        s = Session(models=2)
        opened = lifecycle_open(s, :intrinsic, 10.0)
        @test opened["ok"]
        if opened["ok"]
            h = opened["handle"]
            @test get(rpc(s, "start"; handle=h, source="values",
                          values=lifecycle_values(["y"], [2.0])), "started", nothing) == 1
            lifecycle_solve_to(s, h, 14.0)
            @test open_ks(s)["ok"]
            before = lifecycle_state_snapshot(live(s, h))
            pool = lifecycle_pool_snapshot(s.w.pool)
            refused = rpc(s, "fix"; handle=h, values=lifecycle_values(["y", "x"], [3.0, 5.0]))
            @test kind(refused) == "bad_value"
            @test lifecycle_state_snapshot(live(s, h)) == before
            @test lifecycle_pool_snapshot(s.w.pool) == pool
            kind(refused) == "bad_value" && lifecycle_solve_to(s, h, 14.0)
        end
    end

    @testset "search restores the intrinsic equality on success and on a refused round" begin
        for fail in (false, true)
            @testset "fail=$fail" begin
                s = Session(models=2)
                p = D.lookup_program("test_lifecycle_intrinsic")
                opened = lifecycle_open(s, :intrinsic, 10.0; ids=["x", "y", "z"])
                @test opened["ok"]
                if opened["ok"]
                    h = opened["handle"]
                    @test get(rpc(s, "fix"; handle=h, values=lifecycle_values(["y"], [2.0])),
                              "fixed", nothing) == 1
                    @test get(rpc(s, "start"; handle=h, source="values",
                                  values=lifecycle_values(["y"], [2.0])), "started", nothing) == 1
                    lifecycle_solve_to(s, h, 16.0)
                    @test open_ks(s)["ok"]
                    lm = live(s, h)
                    model, builds = lm.model, p.builds
                    before = lifecycle_state_snapshot(lm)
                    pool = lifecycle_pool_snapshot(s.w.pool)
                    seen = []
                    original_hook = p.on_record
                    p.on_record = x -> begin
                        push!(seen, (lifecycle_restrictions.(x), start_value.(x)))
                        fail && length(seen) == 2 && D.refuse("bad_data", "lifecycle round record probe")
                    end
                    # Seed 0 frees z from the ordered [x, z] list. x belongs to the program.
                    result = try
                        search_h(s, h; params=Dict("free" => 1, "stall" => 2),
                                 seed=0, limits=Dict("rounds" => 1))
                    finally
                        p.on_record = original_hook
                    end
                    @test length(seen) == 2
                    if length(seen) == 2
                        @test seen[2][1] == before.restrictions
                        @test seen[2][2] == [4.0, 2.0, 10.0]
                    end
                    after = lifecycle_state_snapshot(live(s, h))
                    if fail
                        @test kind(result) == "bad_data" && occursin("lifecycle round record probe", result["error"]["message"])
                        @test after == before
                        @test lifecycle_pool_snapshot(s.w.pool) == pool
                    else
                        @test result["ok"] && length(result["trajectory"]) == 1 &&
                              result["trajectory"][1]["neighbourhood"] == 1
                        @test live(s, h).model === model && p.builds == builds
                        @test after == merge(before, (last=after.last,))
                    end
                    lifecycle_solve_to(s, h, 16.0)
                end
            end
        end
    end

    @testset "one-sided, unbounded and intrinsic domain transitions" begin
        bounded = LifecycleDomain(0.0, 10.0, nothing)
        lower = LifecycleDomain(0.0, nothing, nothing)
        upper = LifecycleDomain(nothing, 3.0, nothing)
        unbounded = LifecycleDomain(nothing, nothing, nothing)
        intrinsic = LifecycleDomain(nothing, nothing, 2.0)
        equal_bounds = LifecycleDomain(2.0, 2.0, nothing)
        transitions = [(bounded, lower), (lower, upper), (upper, unbounded),
                       (unbounded, bounded), (bounded, intrinsic),
                       (intrinsic, equal_bounds), (equal_bounds, intrinsic)]
        for (from, to) in transitions
            @testset "$from to $to" begin
                s = Session()
                r = rpc(s, "open"; program="test_lifecycle_domains", data=Dict("ids" => ["x"]),
                        params=lifecycle_domain_params(from), solver="HiGHS",
                        solver_options=OPTS, components=Dict())
                @test r["ok"]
                h = r["handle"]
                model = live(s, h).model
                @test rpc(s, "fix"; handle=h, values=lifecycle_values(["x"], [2.0]))["fixed"] == 1
                updated = rpc(s, "update"; handle=h, data=Dict(), params=lifecycle_domain_params(to),
                              components=Dict())
                @test updated["ok"] && updated["timings"]["path"] == "updated"
                @test live(s, h).model === model
                lifecycle_solve_to(s, h, 2.0)
                @test rpc(s, "free"; handle=h, targets="all")["fixed"] == 0
                @test lifecycle_restrictions(only(live(s, h).index.all)) ==
                      (fixed=to.equality, lower=to.lower, upper=to.upper)
                lifecycle_solve_to(s, h, something(to.equality, to.upper, 20.0))
            end
        end
        s = Session()
        r = rpc(s, "open"; program="test_lifecycle_domains", data=Dict("ids" => ["x"]),
                params=lifecycle_domain_params(intrinsic), solver="HiGHS",
                solver_options=OPTS, components=Dict())
        h = r["handle"]
        @test rpc(s, "fix"; handle=h, values=lifecycle_values(["x"], [2.0]))["fixed"] == 1
        lm = live(s, h)
        before = lifecycle_state_snapshot(lm)
        pool = lifecycle_pool_snapshot(s.w.pool)
        changed = LifecycleDomain(nothing, nothing, 3.0)
        rejected = rpc(s, "update"; handle=h, data=Dict(), params=lifecycle_domain_params(changed),
                       components=Dict())
        @test kind(rejected) == "bad_value"
        @test lifecycle_state_snapshot(lm) == before
        @test lifecycle_pool_snapshot(s.w.pool) == pool
        @test rpc(s, "free"; handle=h, targets="all")["fixed"] == 0
        @test rpc(s, "update"; handle=h, data=Dict(), params=lifecycle_domain_params(changed),
                  components=Dict())["ok"]
        lifecycle_solve_to(s, h, 3.0)
    end

    @testset "update hook and off-model rebuild construction failures do not commit" begin
        for mode in (:direct, :rebuild), scope in (:held, :idle)
            @testset "$mode $scope" begin
                s, h, lm = lifecycle_seeded_session(mode)
                p = lm.program
                scope == :idle && @test rpc(s, "close"; handle=h)["ok"]
                before = lifecycle_state_snapshot(lm)
                pool = lifecycle_pool_snapshot(s.w.pool)
                model = lm.model
                hook = mode == :direct ? :on_update : :on_build
                setproperty!(p, hook, setup -> setup.data.cap == 3.0 &&
                             D.refuse("bad_data", "fault after $hook changed solver state"))
                result = try
                    scope == :held ? lifecycle_update(s, h, 3.0) : lifecycle_open(s, mode, 3.0)
                finally
                    setproperty!(p, hook, identity)
                end
                @test kind(result) == "bad_data" && occursin("fault after", result["error"]["message"])
                @test lifecycle_state_snapshot(lm) == before
                @test lifecycle_pool_snapshot(s.w.pool) == pool
                @test mode != :rebuild || lm.model === model
                if scope == :idle
                    @test kind(solve_h(s, h)) == "unknown_handle"
                    retry = lifecycle_open(s, mode, 3.0)
                    @test retry["handle"] == "h$(pool.counters[1] + 1)"
                    lifecycle_solve_to(s, retry["handle"], 6.0)
                else
                    lifecycle_solve_to(s, h, 3.0)
                    @test lifecycle_update(s, h, 3.0)["ok"]
                    @test rpc(s, "free"; handle=h, targets="all")["fixed"] == 0
                    lifecycle_solve_to(s, h, 6.0)
                end
            end
        end
    end

    @testset "one-shot backend faults after partial writes preserve all caller state" begin
        for (mode, scope, phase) in ((:direct, :held, :delete_fix), (:direct, :idle, :delete_fix),
                                     (:direct, :held, :add_fix), (:direct, :idle, :clear_start),
                                     (:direct, :held, :write_start), (:rebuild, :held, :write_start))
            @testset "$mode $scope $phase" begin
                solver = "LifecycleFault"
                s, h, lm = lifecycle_seeded_session(mode; solver)
                scope == :idle && @test rpc(s, "close"; handle=h)["ok"]
                before = lifecycle_state_snapshot(lm)
                pool = lifecycle_pool_snapshot(s.w.pool)
                model = lm.model
                LIFECYCLE_FAULT[] = (phase, 2)
                result = try
                    scope == :held ? lifecycle_update(s, h, 3.0) :
                    lifecycle_open(s, mode, 3.0; solver)
                finally
                    @test LIFECYCLE_FAULT[] == (:none, 0)
                    LIFECYCLE_FAULT[] = (:none, 0)
                end
                @test kind(result) == "bad_data" &&
                      occursin("lifecycle backend fault: $phase", result["error"]["message"])
                @test lifecycle_state_snapshot(lm) == before
                @test lifecycle_pool_snapshot(s.w.pool) == pool
                @test mode != :rebuild || lm.model === model
                if scope == :idle
                    @test kind(solve_h(s, h)) == "unknown_handle"
                    retry = lifecycle_open(s, mode, 3.0; solver)
                    @test retry["handle"] == "h$(pool.counters[1] + 1)"
                    lifecycle_solve_to(s, retry["handle"], 6.0)
                else
                    lifecycle_solve_to(s, h, 3.0)
                    @test lifecycle_update(s, h, 3.0)["ok"]
                    @test rpc(s, "free"; handle=h, targets="all")["fixed"] == 0
                    lifecycle_solve_to(s, h, 6.0)
                end
            end
        end
        for (phase, op) in ((:add_fix, "fix"), (:write_fix, "fix"), (:delete_fix, "free"))
            @testset "$op fails after second $phase" begin
                setup_fixes = phase == :add_fix ? Float64[] : [1.0, 2.0]
                s, h, lm = lifecycle_seeded_session(:direct; solver="LifecycleFault", values=setup_fixes)
                before = lifecycle_state_snapshot(lm)
                pool = lifecycle_pool_snapshot(s.w.pool)
                LIFECYCLE_FAULT[] = (phase, 2)
                reply = try
                    op == "free" ? rpc(s, "free"; handle=h, targets="all") :
                    rpc(s, "fix"; handle=h, values=lifecycle_values(["x", "y"], [3.0, 4.0]))
                finally
                    @test LIFECYCLE_FAULT[] == (:none, 0)
                    LIFECYCLE_FAULT[] = (:none, 0)
                end
                @test kind(reply) == "bad_data" && occursin("lifecycle backend fault: $phase", reply["error"]["message"])
                @test lifecycle_state_snapshot(lm) == before
                @test lifecycle_pool_snapshot(s.w.pool) == pool
                lifecycle_solve_to(s, h, isempty(setup_fixes) ? 20.0 : 3.0)
            end
        end
    end

    @testset "failed cleanup and solution extraction preserve the prior search state" begin
        for phase in (:round_cleanup, :start_cleanup, :solution_hook)
            @testset "$phase" begin
                s, h, lm = lifecycle_seeded_session(:direct; solver="LifecycleFault",
                                                   ids=["w", "x", "y", "z"], values=[1.0])
                p = lm.program
                before = lifecycle_state_snapshot(lm)
                pool = lifecycle_pool_snapshot(s.w.pool)
                seen = Ref(0)
                if phase == :solution_hook
                    p.on_solution = _ -> D.refuse("bad_data", "lifecycle solution probe")
                else
                    p.on_record = _ -> begin
                        seen[] += 1
                        if seen[] == 2
                            fault = phase == :round_cleanup ? :delete_fix : :clear_start
                            LIFECYCLE_FAULT[] = (fault, 2)
                        end
                    end
                end
                result = try
                    search_h(s, h; params=Dict("free" => 1, "stall" => 2),
                             seed=0, limits=Dict("rounds" => 1))
                finally
                    p.on_record, p.on_solution = identity, identity
                    @test LIFECYCLE_FAULT[] == (:none, 0)
                    LIFECYCLE_FAULT[] = (:none, 0)
                end
                message = phase == :solution_hook ? "lifecycle solution probe" : "lifecycle backend fault"
                @test kind(result) == "bad_data" && occursin(message, result["error"]["message"])
                @test lifecycle_state_snapshot(lm) == before
                @test lifecycle_pool_snapshot(s.w.pool) == pool
                lifecycle_solve_to(s, h, 31.0)
            end
        end
    end

end

@testset "scenario wealth (ADR-0333): describe" begin
    s = Session()
    for (program, fields) in ((MEAN, ["base_wealth", "contracts", "profit", "upper"]),
                              (ENVELOPE, ["base_wealth", "contracts", "profit", "tangent_intercept",
                                          "tangent_slope", "upper"]))
        r = rpc(s, "describe"; program)
        @test r["program"] == program && r["update"] == false && r["components"] == []
        @test r["variables"] == Dict("units" => Dict("index" => ["contract"], "domain" => "integer"))
        @test sort(collect(keys(r["schema"]["fields"]))) == fields
        @test r["schema"]["fields"]["profit"] == Dict("type" => "float64", "dims" => ["contract", "scenario"])
        @test r["schema"]["fields"]["upper"] == Dict("type" => "int64", "dims" => ["contract"])
    end
    @test rpc(s, "describe"; program=MEAN)["schema"]["dims"] ==
          Dict("contract" => "contracts", "scenario" => nothing)
    @test rpc(s, "describe"; program=ENVELOPE)["schema"]["dims"] ==
          Dict("contract" => "contracts", "scenario" => nothing, "knot" => nothing)
end

@testset "scenario wealth case 1: the CVaR cap binds (E)" begin
    s = Session()
    profit = [[20.0, 20.0, 20.0, -40.0]]
    r = scenario_solve(s, MEAN, scenario_data(profit); beta=0.08)
    @test r["record"]["termination"] == "OPTIMAL" && units_of(r) == [2]
    @test r["record"]["objective"] ≈ 10.0 atol = 1e-9
    # The cap is tight: CVaR at x = 2 is 80 = beta w0, recomputed from x, never from eta.
    @test exact_cvar(scenario_losses(profit, [2]), 0.75) ≈ 80.0 atol = 1e-9
    @test cvar_row(r)["rows"] == 1 && cvar_row(r)["binding"] == 1
    @test abs(cvar_row(r)["min_slack"]) <= 1e-9
    r = scenario_solve(s, MEAN, scenario_data(profit); beta=1.0)
    @test units_of(r) == [10]
    @test r["record"]["objective"] ≈ 50.0 atol = 1e-9
end

@testset "scenario wealth cases 2-3: K and E differ; beta acts as the Kelly fraction" begin
    s = Session()
    profit = [[100.0, 100.0, 100.0, -100.0]]
    r = scenario_solve(s, MEAN, scenario_data(profit; upper=[9]); beta=1.0)
    @test units_of(r) == [9]
    @test r["record"]["objective"] ≈ 450.0 atol = 1e-9
    kelly(x) = (3 * log(1 + x / 10) + log(1 - x / 10)) / 4
    @test kelly(5) ≈ 0.130812 atol = 1e-6
    @test kelly(4) ≈ 0.124648 atol = 1e-6
    @test kelly(6) ≈ 0.12343 atol = 1e-5
    data = scenario_data(profit; upper=[9], knots=CASE2_KNOTS)
    r = scenario_solve(s, ENVELOPE, data; beta=1.0)
    @test r["record"]["termination"] == "OPTIMAL" && units_of(r) == [5]
    @test r["record"]["objective"] ≈ kelly(5) atol = 1e-9  # both wealths sit on knots: exact
    # The neighbours, fixed on a live model: each objective is the exact mean log there too.
    h = rpc(s, "open"; program=ENVELOPE, data, params=scenario_params(ENVELOPE; beta=1.0),
            solver="HiGHS", solver_options=OPTS, components=Dict())["handle"]
    for x in (4, 6)
        @test rpc(s, "fix"; handle=h, values=Dict("units" => Dict("keys" => [["c1"]], "values" => [x])))["fixed"] == 1
        r = solve_h(s, h)
        @test units_of(r) == [x]
        @test r["record"]["objective"] ≈ kelly(x) atol = 1e-9
        @test r["record"]["objective"] < kelly(5)
    end
    # Case 3: beta = 0.3 caps the tail loss 100 x at 300, so K stops at 3 below its optimum 5.
    r = scenario_solve(s, ENVELOPE, data; beta=0.3)
    @test units_of(r) == [3]
    @test r["record"]["objective"] ≈ kelly(3) atol = 1e-9
    @test abs(cvar_row(r)["min_slack"]) <= 1e-9
end

@testset "scenario wealth case 4: a sure gain fills to the displayed size (the domain bound)" begin
    s = Session()
    data = scenario_data([[5.0, 1.0, 2.0, 3.0]]; upper=[7], knots=CASE2_KNOTS)
    for program in (MEAN, ENVELOPE)
        r = scenario_solve(s, program, data; beta=1.0)
        @test r["record"]["termination"] == "OPTIMAL" && units_of(r) == [7]
    end
    @test scenario_solve(s, MEAN, data; beta=1.0)["record"]["objective"] ≈ 7 * 11 / 4 atol = 1e-9
end

@testset "scenario wealth case 5: both sides of one quote, at most one is taken" begin
    s = Session()
    # One call quote, bid 0.80 ask 0.90, multiplier 100, fee 1; value 150 in three of four
    # scenarios: buy = V - 90 - 1, sell = 80 - V - 1, so buy + sell = -12 in every scenario.
    value = [150.0, 150.0, 150.0, 0.0]
    data = scenario_data([value .- 91.0, 79.0 .- value]; upper=[5, 5], ids=["q:buy", "q:sell"],
                         knots=CASE2_KNOTS)
    for program in (MEAN, ENVELOPE)
        x = units_of(scenario_solve(s, program, data; beta=1.0))
        @test minimum(x) == 0 && x[1] > 0
    end
    @test units_of(scenario_solve(s, MEAN, data; beta=1.0)) == [5, 0]
end

@testset "scenario wealth: a held book over the cap leaves no feasible point, even x = 0" begin
    s = Session()
    # w0 = 900; at x = 0 the losses are (-100, -100, -100, 300): CVaR 300 > beta w0 = 90.
    base = [1000.0, 1000.0, 1000.0, 600.0]
    @test exact_cvar([sum(base) / 4 - b for b in base], 0.75) ≈ 300.0
    for program in (MEAN, ENVELOPE)
        data = scenario_data([[10.0, 10.0, 10.0, -10.0]]; base, knots=program == ENVELOPE ? CASE2_KNOTS : nothing)
        r = scenario_solve(s, program, data; beta=0.1)
        @test r["record"]["termination"] == "INFEASIBLE" && r["record"]["status"] == "NO_SOLUTION"
        @test r["solution"] == Dict("units" => nothing) && r["record"]["objective"] === nothing
        @test cvar_row(r)["min_slack"] === nothing
    end
end

@testset "scenario wealth: the floor keeps K inside the knots' range from below" begin
    s = Session()
    # Knots 0.5 .. 3, so the floor is 500. Below 0.5 the envelope falls by only 1 / (0.5 w0)
    # per unit of wealth where ln falls ever faster, so without the floor K fills to 15
    # (W / w0 = 0.25 in scenario 4); the exact mean log is highest at 12.5.
    knots = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0]
    profit = [[100.0, 100.0, 100.0, -50.0]]
    data = scenario_data(profit; upper=[15], knots)
    r = scenario_solve(s, ENVELOPE, data; beta=1.0, knots)
    @test r["record"]["termination"] == "OPTIMAL" && units_of(r) == [10]
    @test r["record"]["objective"] ≈ 0.5 * log(2) atol = 1e-9  # both wealths on knots: exact
    floor_row = binding_named(r, "floor")
    @test floor_row["rows"] == 4 && floor_row["binding"] == 1 && abs(floor_row["min_slack"]) <= 1e-9
    @test D.scenario_outcome(profit_matrix(profit), fill(W0, 4), [10], 0.75).min_wealth == 500.0
    exact(x) = (3 * log(1 + x / 10) + log(1 - 0.05x)) / 4
    @test exact(12) > exact(10) && exact(13) > exact(10)
    units, _ = solve_without(ENVELOPE, data, scenario_params(ENVELOPE; beta=1.0, knots), ["floor"])
    @test units == [15] && 1 - 0.05 * 15 < minimum(knots)
end

@testset "scenario wealth case 6: the cap stops K buying an upside tail" begin
    s = Session()
    profit = [[4000.0, -100.0, -100.0, -100.0]]
    data = scenario_data(profit; upper=[9], knots=CASE2_KNOTS)
    r = scenario_solve(s, ENVELOPE, data; beta=1.0)
    @test r["record"]["termination"] == "OPTIMAL" && units_of(r) == [1]
    @test r["record"]["objective"] ≈ 0.25 * log(1.9) + 0.75 * log(0.9) atol = 1e-9
    @test r["record"]["objective"] ≈ 0.081443 atol = 1e-6
    @test binding_named(r, "cap")["binding"] == 1
    exact(x) = (log(1 + 4x) + 3 * log(1 - x / 10)) / 4
    @test exact(1) ≈ 0.323339 atol = 1e-6
    @test exact(2) ≈ 0.381948 atol = 1e-6
    @test exact(3) ≈ 0.373731 atol = 1e-6
    o = D.scenario_outcome(profit_matrix(profit), fill(W0, 4), [1], 0.75; points=CASE2_KNOTS)
    @test o.mean_log ≈ 0.25 * log(5) + 0.75 * log(0.9) atol = 1e-12
    @test o.beyond_knots == 1
    @test abs(o.envelope_gap) <= 1e-12  # 0.9 is a knot; scenario 1 sits below ln 5 by ln 5 - ln 1.9
    @test log(5) - log(1.9) ≈ 0.9676 atol = 1e-4
    # The cap row is what holds it: the same instance without the cap rows fills to 9.
    units, objective = solve_without(ENVELOPE, data, scenario_params(ENVELOPE; beta=1.0), ["cap"])
    @test units == [9]
    @test objective ≈ (log(1.9) - 1 + 37 / 1.9 + 3 * log(0.1)) / 4 atol = 1e-9
    @test objective ≈ 3.0519 atol = 1e-4
end

@testset "scenario wealth case 7: ruin is infeasible in the model, not refused afterwards" begin
    s = Session()
    profit = [[-1000.0, -1000.0, -1000.0, -1000.0]]
    r = scenario_solve(s, ENVELOPE, scenario_data(profit; upper=[5], knots=CASE2_KNOTS); beta=1.0)
    @test r["record"]["termination"] == "OPTIMAL" && r["record"]["status"] == "FEASIBLE_POINT"
    @test units_of(r) == [0]
    K = D.ScenarioEnvelopeWealth()
    q = D.typed_params(K, scenario_params(ENVELOPE; beta=1.0), String[])
    @test q.objective.wealth_floor == 100.0
    err = refusal(() -> D.check_outcome(K, (; min_wealth=50.0), q))
    @test err isa D.Refusal && err.kind == "solve_failed" && occursin("floor", err.message)
    @test D.check_outcome(K, (; min_wealth=100.0), q) === nothing
    @test D.check_outcome(K, (; min_wealth=100.0 - 1e-8), q) === nothing  # within the binding tolerance
    @test refusal(() -> D.check_outcome(K, (; min_wealth=100.0 - 1e-6), q)) isa D.Refusal
    # Params that are not K's typed params fail loudly; they never reach the accepting default.
    @test_throws TypeError D.check_outcome(K, (; min_wealth=50.0), nothing)
end

@testset "scenario wealth: the record counts and names" begin
    s = Session()
    profit = [[20.0, 20.0, 20.0, -40.0], [1.0, -1.0, 1.0, -1.0]]
    n, na, nr = 4, 2, length(CASE2_KNOTS)
    r = scenario_solve(s, MEAN, scenario_data(profit); beta=0.08)
    @test r["record"]["variables"] == na + 2n + 1 && r["record"]["constraints"] == 2n + 1
    @test [row["name"] for row in r["record"]["binding"]] == ["cvar"]
    r = scenario_solve(s, ENVELOPE, scenario_data(profit; knots=CASE2_KNOTS); beta=0.08)
    @test r["record"]["variables"] == na + 3n + 1 && r["record"]["constraints"] == 2n + 1 + n * nr + 2n
    @test [(row["name"], row["rows"]) for row in r["record"]["binding"]] ==
          [("cvar", 1), ("envelope", n * nr), ("floor", n), ("cap", n)]
    @test binding_named(r, "envelope")["binding"] >= n && abs(binding_named(r, "envelope")["min_slack"]) <= 1e-9
end

@testset "scenario wealth acceptance 8: the exact recompute and the tangents, pinned to Python" begin
    profit = [[20.0, 20.0, 20.0, -40.0]]
    o = D.scenario_outcome(profit_matrix(profit), fill(W0, 4), [2], 0.75)
    @test o.w0 == W0 && o.min_wealth == 920.0
    @test o.expected_gain ≈ 10.0 atol = 1e-12
    @test o.cvar ≈ 80.0 atol = 1e-12
    @test o.cvar ≈ exact_cvar(scenario_losses(profit, [2]), 0.75) atol = 1e-12  # the breakpoint oracle
    @test o.mean_log ≈ 0.75 * log(1.04) + 0.25 * log(0.92) atol = 1e-12
    @test o.beyond_knots === nothing && o.envelope_gap === nothing
    fixture = D.parse_json(read(PARITY, String))
    @test o.eta == fixture["cvar"][1]["eta"]  # the Python quantile rule picks -40, not 80
    @test length(fixture["cvar"]) == 3 && length(fixture["envelope"]) == 3
    for case in fixture["cvar"]
        got = D.scenario_outcome(profit_matrix(case["profit"]), Float64.(case["base_wealth"]),
                                 Int.(case["units"]), case["alpha"])
        @test abs(got.cvar - case["cvar"]) <= 1e-9
        @test abs(got.eta - case["eta"]) <= 1e-9
        @test abs(got.w0 - got.min_wealth - maximum(case["losses"])) <= 1e-9
    end
    e = D.log_envelope([0.5, 1.0, 2.0], 1000.0)
    @test e.slope ≈ [0.002, 0.001, 0.0005] atol = 1e-15
    @test e.intercept ≈ [-1.693147, -1.0, -0.306853] atol = 1e-6
    @test e.wealth_floor == 500.0
    @test e.utility_cap ≈ 0.693147 atol = 1e-6
    for case in fixture["envelope"]
        got = D.log_envelope(Float64.(case["points"]), case["w0"])
        @test maximum(abs.(got.intercept .- case["intercept"])) <= 1e-9
        @test maximum(abs.(got.slope .- case["slope"])) <= 1e-9
    end
    # The data and params the program reads are the ones log_envelope gives.
    e = D.log_envelope(CASE2_KNOTS, W0)
    t = tangents(CASE2_KNOTS)
    @test e.intercept ≈ t["tangent_intercept"] atol = 1e-12
    @test e.slope ≈ t["tangent_slope"] atol = 1e-15
    @test e.wealth_floor ≈ scenario_params(ENVELOPE; beta=1.0)["wealth_floor"] atol = 1e-12
    @test e.utility_cap == scenario_params(ENVELOPE; beta=1.0)["utility_cap"]
end

@testset "scenario wealth: a live model rebuilds on a change (no update! hook)" begin
    s = Session()
    params = Dict("alpha" => 0.75, "beta" => 0.08)
    o(data) = rpc(s, "open"; program=MEAN, data, params, solver="HiGHS", solver_options=OPTS,
                  components=Dict())
    first = o(scenario_data([[20.0, 20.0, 20.0, -40.0]]))
    @test first["timings"]["path"] == "built" && units_of(solve_h(s, first["handle"])) == [2]
    rpc(s, "close"; handle=first["handle"])
    again = o(scenario_data([[20.0, 20.0, 20.0, -20.0]]))  # CVaR 20 x <= 80: x = 4
    @test again["timings"]["path"] == "rebuilt" && units_of(solve_h(s, again["handle"])) == [4]
    @test kind(rpc(s, "fix"; handle=again["handle"],
                   values=Dict("units" => Dict("keys" => [["c1"]], "values" => [11])))) == "bad_value"
    @test kind(rpc(s, "fix"; handle=again["handle"],
                   values=Dict("units" => Dict("keys" => [["c1"]], "values" => [1.5])))) == "bad_value"
end

@testset "scenario wealth acceptance 9: refusals" begin
    s = Session()
    good = scenario_data([[20.0, 20.0, 20.0, -40.0]]; knots=CASE2_KNOTS)
    params(program, alpha, beta) = scenario_params(program; alpha, beta)
    sol(program, data, p) = rpc(s, "solve"; program, data, params=p, solver="HiGHS", solver_options=OPTS)
    for program in (MEAN, ENVELOPE)
        data = program == MEAN ? scenario_data([[20.0, 20.0, 20.0, -40.0]]) : good
        @test sol(program, data, params(program, 0.75, 0.08))["record"]["termination"] == "OPTIMAL"
        for p in (params(program, 0.0, 0.08), params(program, 1.0, 0.08), params(program, 1.5, 0.08),
                  params(program, true, 0.08), params(program, 0.75, -0.1), params(program, 0.75, true),
                  Dict{String,Any}("alpha" => 0.75),
                  merge(params(program, 0.75, 0.08), Dict{String,Any}("w0" => 1000.0)))
            @test kind(sol(program, data, p)) == "bad_request"
        end
        for bad in (merge(data, Dict("contracts" => ["a", "b"])),                       # contract dims disagree
                    merge(data, Dict("base_wealth" => [1000.0, 1000.0, 1000.0])),       # scenario dims disagree
                    merge(data, Dict("upper" => [-1])),                                 # a negative size
                    merge(data, Dict("base_wealth" => [0.0, 0.0, 0.0, 0.0])),           # w0 = 0
                    merge(data, Dict("profit" => [Float64[]], "base_wealth" => Float64[])))  # no scenario
            @test kind(sol(program, bad, params(program, 0.75, 0.08))) == "bad_data"
        end
    end
    for bad in (merge(good, Dict("tangent_slope" => [0.0; good["tangent_slope"][2:end]])),  # y <= 0 has no tangent
                merge(good, Dict("tangent_slope" => -good["tangent_slope"])),
                merge(good, Dict("tangent_intercept" => good["tangent_intercept"][1:end-1])),
                merge(good, Dict("tangent_intercept" => Float64[], "tangent_slope" => Float64[])))
        @test kind(sol(ENVELOPE, bad, params(ENVELOPE, 0.75, 0.08))) == "bad_data"
    end
    # The envelope's range params: a floor > 0 and a finite cap, both numbers.
    k = params(ENVELOPE, 0.75, 0.08)
    for (name, v) in (("wealth_floor", 0.0), ("wealth_floor", -100.0), ("wealth_floor", true),
                      ("wealth_floor", "100"), ("utility_cap", nothing), ("utility_cap", false))
        @test kind(sol(ENVELOPE, good, merge(k, Dict{String,Any}(name => v)))) == "bad_request"
    end
    # A missing or an extra name: the message names it.
    r = sol(ENVELOPE, good, delete!(copy(k), "utility_cap"))
    @test kind(r) == "bad_request" && occursin("missing [\"utility_cap\"]", r["error"]["message"])
    r = sol(MEAN, scenario_data([[20.0, 20.0, 20.0, -40.0]]),
            merge(params(MEAN, 0.75, 0.08), Dict{String,Any}("utility_cap" => 0.6)))
    @test kind(r) == "bad_request" && occursin("extra [\"utility_cap\"]", r["error"]["message"])
    # The Julia functions refuse what they cannot compute.
    pm = profit_matrix([[20.0, 20.0, 20.0, -40.0]])
    for (f, want) in ((() -> D.scenario_outcome(pm, fill(W0, 3), [2], 0.75), "bad_data"),
                      (() -> D.scenario_outcome(pm, fill(W0, 4), [2, 1], 0.75), "bad_data"),
                      (() -> D.scenario_outcome(pm, fill(W0, 4), [-1], 0.75), "bad_data"),
                      (() -> D.scenario_outcome(pm, fill(W0, 4), [2], 1.0), "bad_request"),
                      (() -> D.scenario_outcome(pm, fill(0.0, 4), [2], 0.75), "bad_data"),
                      (() -> D.scenario_outcome(pm, fill(W0, 4), [2], 0.75; points=[0.0, 1.0]), "bad_data"),
                      (() -> D.log_envelope(Float64[], W0), "bad_data"),
                      (() -> D.log_envelope([0.5, -1.0], W0), "bad_data"),
                      (() -> D.log_envelope([0.5, Inf], W0), "bad_data"),
                      (() -> D.log_envelope([0.5, 1.0], 0.0), "bad_data"))
        err = refusal(f)
        @test err isa D.Refusal && err.kind == want
    end
end

@testset "scenario wealth acceptance 10: solve_program in process is the wire solve" begin
    s = Session()
    cases = ((MEAN, [[20.0, 20.0, 20.0, -40.0]], [10], 0.08),
             (MEAN, [[20.0, 20.0, 20.0, -40.0]], [10], 1.0),
             (MEAN, [[100.0, 100.0, 100.0, -100.0]], [9], 1.0),
             (ENVELOPE, [[100.0, 100.0, 100.0, -100.0]], [9], 1.0))
    for (program, profit, upper, beta) in cases
        data = scenario_data(profit; upper, knots=program == ENVELOPE ? CASE2_KNOTS : nothing)
        wire = scenario_solve(s, program, data; beta)
        @test wire["ok"]
        out = D.solve_program(program, native_data(data), scenario_params(program; beta);
                              options=Dict{String,Any}(OPTS), limits=LIMITS)
        @test out.solution == wire["solution"]
        record = D.parse_json(D.canonical_json(out.record))
        @test delete!(record, "seconds") == delete!(copy(wire["record"]), "seconds")
    end
    data = native_data(scenario_data([[20.0, 20.0, 20.0, -40.0]]))
    params = scenario_params(MEAN; beta=0.08)
    @test D.solve_program(MEAN, data, params).solution["units"] == [2]  # default solver, no limits
    # The native data is checked as the wire's is, with the same refusal kinds.
    bad_kind(d; program=MEAN, p=params, kw...) = (e = refusal(() -> D.solve_program(program, d, p; kw...));
                                                  e === nothing ? nothing : e.kind)
    @test bad_kind(merge(data, Dict{String,Any}("profit" => [20.0 20.0 20.0 -40.0; 1.0 1.0 1.0 1.0]))) == "bad_data"
    @test bad_kind(merge(data, Dict{String,Any}("profit" => [20.0 20.0 20.0]))) == "bad_data"
    @test bad_kind(merge(data, Dict{String,Any}("profit" => [[20.0, 20.0, 20.0, -40.0]]))) == "bad_data"
    @test bad_kind(merge(data, Dict{String,Any}("base_wealth" => [1000.0, NaN, 1000.0, 1000.0]))) == "bad_data"
    @test bad_kind(merge(data, Dict{String,Any}("upper" => [10.0]))) == "bad_data"
    @test bad_kind(merge(data, Dict{String,Any}("contracts" => [:c1]))) == "bad_data"
    @test bad_kind(merge(data, Dict{String,Any}("w0" => 1000.0))) == "bad_data"
    @test bad_kind(delete!(copy(data), "upper")) == "bad_data"
    @test bad_kind(merge(data, Dict{String,Any}("profit" => [20 20 20 -40]))) === nothing  # an int64 is a float64
    @test bad_kind(data; program="no_such_program") == "unknown_program"
    @test bad_kind(data; solver="no_such_solver") == "unknown_solver"
    @test bad_kind(data; limits=Dict{String,Any}("rounds" => 1)) == "bad_request"
    @test bad_kind(data; options=Dict{String,Any}("threads" => [1])) == "bad_request"
    @test bad_kind(data; p=Dict{String,Any}("alpha" => 0.75)) == "bad_request"
end

@testset "scenario wealth acceptance 11: the optional hooks param_names and check_outcome" begin
    E, K = D.ScenarioMeanWealth(), D.ScenarioEnvelopeWealth()
    @test D.param_names(E) == ("alpha", "beta")
    @test D.param_names(K) == ("alpha", "beta", "wealth_floor", "utility_cap")
    # A program with no method of its own: check_outcome accepts, param_names has no fallback.
    @test D.check_outcome(Bare(), (; min_wealth=-1.0), nothing) === nothing
    @test_throws MethodError D.param_names(Bare())
    @test_throws MethodError D.exact_params(Bare(), Dict{String,Any}())
    # The mean program takes the default guard; the existing programs never opt in.
    q = D.typed_params(E, scenario_params(MEAN; beta=0.1), String[])
    @test q.objective === nothing
    @test D.check_outcome(E, (; min_wealth=-1.0), q) === nothing
    for p in (D.BudgetedSelect(), D.Assignment())
        @test !hasmethod(D.param_names, Tuple{typeof(p)})
        @test D.check_outcome(p, nothing, nothing) === nothing
    end
    # exact_params returns the raw object itself, or names what is missing and extra.
    raw = Dict{String,Any}("alpha" => 0.75, "beta" => 0.1)
    @test D.exact_params(E, raw) === raw
    err = refusal(() -> D.exact_params(E, Dict{String,Any}("alpha" => 0.75, "w0" => 1.0)))
    @test err.kind == "bad_request"
    @test occursin("missing [\"beta\"]", err.message) && occursin("extra [\"w0\"]", err.message)
end

include("rules.jl")

@testset "ADR-0338 check_placebo: zero gain at the reference price, none at execution" begin
    # four scenarios: the mean of [2, 0, 2, 0] is 1, its sample sd sqrt(4/3), its standard error 1/sqrt(3)
    reference = [1.0 -1.0 1.0 -1.0; 2.0 0.0 2.0 0.0]
    execution = reference .- [1.5, 1.5]
    out = D.check_placebo(reference, execution, 2.0)
    @test out.reference_gain == [0.0, 1.0] && out.gain == [-1.5, -0.5]
    @test out.standard_error[1] ≈ sqrt(4 / 3) / 2 atol = 1e-12
    @test out.standard_error[2] ≈ 1 / sqrt(3) atol = 1e-12
    # 1 / (1 / sqrt 3) = 1.732 standard errors: inside 2, outside 1.5, naming the contract
    err = refusal(() -> D.check_placebo(reference, execution, 1.5; contracts=["c1", "c2"]))
    @test err.kind == "placebo_failed" && occursin("c2", err.message) && occursin("standard errors", err.message)
    # Amendment 1: a mean execution gain refuses only beyond z of its own standard errors; c1's
    # execution row [1.25, -0.75, 1.25, -0.75] has mean 0.25 and standard error sqrt(4/3)/2 = 0.577,
    # so 2 standard errors are 1.155: a gain of 0.25 (sampling noise) or 1.0 passes, 1.25 refuses
    @test D.check_placebo(reference, reference .- [-0.25, 1.5], 2.0).gain[1] == 0.25
    @test D.check_placebo(reference, reference .- [-1.0, 1.5], 2.0).gain[1] == 1.0
    err = refusal(() -> D.check_placebo(reference, reference .- [-1.25, 1.5], 2.0; contracts=["c1", "c2"]))
    @test err.kind == "placebo_failed" && occursin("c1", err.message) && occursin("execution", err.message)
    @test occursin("standard errors", err.message)
    @test D.check_placebo(reference, reference .- [0.0, 1.5], 2.0).gain[1] == 0.0
    # a constant execution row has no spread: any positive gain refuses
    @test refusal(() -> D.check_placebo([0.0 0.0 0.0], [0.5 0.5 0.5], 3.0)).kind == "placebo_failed"
    # ADR-0338 C2N2: a simulator that under-prices the law (negative mean reference gain) refuses too
    @test refusal(() -> D.check_placebo([-0.5 -0.5 -0.5], [-1.0 -1.0 -1.0], 3.0)).kind == "placebo_failed"
    @test occursin("reference", refusal(() -> D.check_placebo([-0.5 -0.5 -0.5], [-1.0 -1.0 -1.0], 3.0)).message)
    # constant rows: zero spread, so any departure refuses and none passes
    @test D.check_placebo([0.0 0.0 0.0], [-1.0 -1.0 -1.0], 3.0).standard_error == [0.0]
    @test refusal(() -> D.check_placebo([0.5 0.5 0.5], [-1.0 -1.0 -1.0], 3.0)).kind == "placebo_failed"
    # shapes, sizes and the stated number of standard errors
    @test refusal(() -> D.check_placebo(reference, execution[:, 1:3], 2.0)).kind == "bad_data"
    @test refusal(() -> D.check_placebo(reference[:, 1:1], execution[:, 1:1], 2.0)).kind == "bad_data"
    @test refusal(() -> D.check_placebo([NaN 0.0], [0.0 0.0], 2.0)).kind == "bad_data"
    @test refusal(() -> D.check_placebo(reference, execution, 2.0; contracts=["c1"])).kind == "bad_data"
    for z in (0.0, -1.0, Inf, NaN, true)
        @test refusal(() -> D.check_placebo(reference, execution, z)).kind == "bad_request"
    end
end

end # testset DskitJuMP
