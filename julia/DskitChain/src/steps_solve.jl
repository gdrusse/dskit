# The kernels of steps 8a, 8, 9 and the solve (ADR-0334 addendum 1, item 1). They run at solve
# cutoffs after the update steps, reach carried state only through their `StateView`, and hand
# their results to the next step as working values of the cutoff (`put_work!`, `work`): the
# centred cells, the fitted copula, the scenario values, the solution. When the copula fit
# stops, `refit_copula!` sets the `:stopped` working value and the later steps log it and return.

# --- the settings of the solve-time steps -------------------------------------------------------

"""
The sections of `settings` the solve-time steps own (the chain task's `SETTINGS_KEYS` adds them);
`arms` (see `arms_from`) and `placebo` (see `placebo_from`) are optional.
"""
const SOLVE_KEYS = ("centring", "copula", "scenarios", "program", "book", "arms", "placebo")

"""The keys of `settings.program`: the program, its params, its data builders and their `data`, the outcome and the cash."""
const PROGRAM_KEYS = ("name", "params", "data_builders", "data", "outcome", "cash")

"""The data builders, by name: `builder(config, base) -> (; data, params, outcome_options)`."""
const DATA_BUILDERS = Registry{Any}("data builder", "bad_config")

"""The exact recomputes of a solve's outcome, by name: `outcome(data, units, params; options...)`."""
const OUTCOMES = Registry{Any}("outcome", "bad_config")

"""
    register_data_builder!(name, builder)

Register `builder(config, base) -> (; data, params, outcome_options)` under `name`. `base` is
`(; data, params)` so far; the builder returns the data fields and params it adds and the
keywords it hands the outcome function. It reads its own settings from `config` under
`settings.program.data` (a null refuses there).
"""
register_data_builder!(name::AbstractString, builder) = register!(DATA_BUILDERS, name, builder)

"""
    register_outcome!(name, f)

Register `f(data, units, params; options...) -> NamedTuple` under `name`: the exact outcome of
`units`, recomputed from the data, never from solver values.
"""
register_outcome!(name::AbstractString, f) = register!(OUTCOMES, name, f)

"""The data fields of the scenario wealth programs the solve fills (pinned to DskitJuMP's schema by a test)."""
const SCENARIO_DATA = (contracts="contracts", profit="profit", base_wealth="base_wealth", upper="upper")

"""The data fields the log envelope adds (pinned to DskitJuMP's envelope schema by a test)."""
const ENVELOPE_DATA = (intercept="tangent_intercept", slope="tangent_slope")

"""The tail-level param the scenario wealth recompute takes (one of DskitJuMP's CVaR params, pinned by a test)."""
const TAIL_PARAM = "alpha"

"""The allowed-loss param a scaled arm's `scale_beta` stays below (one of DskitJuMP's CVaR params, pinned by a test)."""
const CAP_PARAM = "beta"

"""`setting(config, keys...)` as a number in `(lo, hi)` (open bounds); refuses (`bad_config`) naming the path."""
function number_in(config::RunConfig, lo::Real, hi::Real, keys::AbstractString...)
    value = setting(config, keys...)
    (value isa Real && !(value isa Bool) && isfinite(value) && lo < value < hi) ||
        refuse("bad_config", "$(join(keys, ".")) must be a number in ($(lo), $(hi))")
    return Float64(value)
end

"""`setting(config, keys...)` as an integer of at least `minimum`; refuses (`bad_config`) naming the path."""
int_setting(config::RunConfig, minimum::Int, keys::AbstractString...) =
    int_at(join(keys, "."), setting(config, keys...), minimum)

"""
    solve_settings(config, cells)

The settings of the solve-time steps over the roster `cells`, checked when the task starts:
`settings.centring` {alpha}, `settings.copula` (one candidate, as `copula_terms` takes),
`settings.scenarios` {count, seed} with an optional `source` (`source_from`), `settings.program`
{name, params, data_builders, data, outcome, cash}, `settings.book` {name, ...}, the optional
`settings.arms` (`arms_from`) and the optional `settings.placebo` (`placebo_from`). Refuses
(`bad_config`, or `unknown_program`) a null value, an unknown key, and a program, data builder,
outcome, book, rule or source that is not registered, naming it; a book type without
`profit_matrix` refuses too. Returns a named tuple the run merges into its settings.
"""
function solve_settings(config::RunConfig, cells::Vector{String})
    object_with("settings.centring", setting(config, "settings", "centring"), ("alpha",))
    alpha = number_in(config, 0, 1, "settings", "centring", "alpha")
    copula = candidate_from(setting(config, "settings", "copula"), cells, "settings.copula")
    object_with("settings.scenarios", without_key(setting(config, "settings", "scenarios"), SOURCE_KEY), ("count", "seed"))
    scenarios = (count=int_setting(config, 1, "settings", "scenarios", "count"),
                 seed=int_setting(config, 0, "settings", "scenarios", "seed"), source=source_from(config))
    doc = object_with("settings.program", setting(config, "settings", "program"), PROGRAM_KEYS)
    name = setting(config, "settings", "program", "name")
    name isa String || refuse("bad_config", "settings.program.name must be a program name")
    DskitJuMP.lookup_program(name)
    params = setting(config, "settings", "program", "params")
    params isa Dict{String,Any} || refuse("bad_config", "settings.program.params must be an object")
    builders = setting(config, "settings", "program", "data_builders")
    (builders isa Vector{Any} && all(b -> b isa String, builders)) ||
        refuse("bad_config", "settings.program.data_builders must be a list of names")
    setting(config, "settings", "program", "data") isa Dict{String,Any} ||
        refuse("bad_config", "settings.program.data must be an object")
    outcome = setting(config, "settings", "program", "outcome")
    outcome isa String || refuse("bad_config", "settings.program.outcome must be a name")
    cash = number_in(config, 0, Inf, "settings", "program", "cash")
    program = (name=name, params=params, builders=[b => lookup(DATA_BUILDERS, b) for b in builders],
               outcome=lookup(OUTCOMES, outcome), cash=cash, config=config)
    book = book_from(setting(config, "settings", "book"))
    return (cells=cells, centring=(alpha=alpha,), copula=copula, scenarios=scenarios, program=program,
            book=book, arms=arms_from(config, name, params), placebo=placebo_from(config, scenarios.source, book))
end

"""A copy of the object `value` without `key` (any other value as it is), for a check of its other keys."""
without_key(value, key::AbstractString) = value isa Dict{String,Any} ? delete!(copy(value), key) : value

# --- the scenario sources and the placebo (ADR-0338 decision item 3) -------------------------------

"""
    ScenarioSource

How step 9 turns a cell's copula uniform into the level it takes through the cell's pending
forecast's inverse CDF: one method `level_map(source, levels, map_row) -> (u -> level)` per
concrete type, and `source_note(source)` for the step's note (empty by default).
"""
abstract type ScenarioSource end

"""Today's draw (the default): each uniform through the inverse of the cell's current map."""
struct CorrectedSource <: ScenarioSource end

"""
The placebo's draw: each uniform as it is, so a cell's values follow its pending forecast's own
law, the law that priced a synthetic book; the map is not applied.
"""
struct PricingLawSource <: ScenarioSource end

"""
    level_map(source, levels, map_row) -> (u -> level)

The level a uniform `u` of one cell is taken to under `source`, given the cell's map values
`map_row` at the thresholds `levels`.
"""
function level_map end

level_map(::CorrectedSource, levels, map_row) = (inverse = ThresholdMap(levels, map_row); u -> map_invert(inverse, u))
level_map(::PricingLawSource, levels, map_row) = identity

"""The words a source adds to step 9's note: none by default."""
source_note(::ScenarioSource) = ""
source_note(::PricingLawSource) = " from the pricing law"

"""Whether a source's values follow the law that priced the book: only the pricing law's do."""
follows_pricing_law(::ScenarioSource) = false
follows_pricing_law(::PricingLawSource) = true

"""The optional key of `settings.scenarios` that names its source."""
const SOURCE_KEY = "source"

"""The scenario sources a config may name, by name; without `settings.scenarios.source`, `corrected`."""
const SCENARIO_SOURCES = ("corrected" => CorrectedSource(), "pricing_law" => PricingLawSource())

"""The source of `settings.scenarios.source`, or `CorrectedSource()` without it; refuses (`bad_config`) another name."""
function source_from(config::RunConfig)
    haskey(setting(config, "settings", "scenarios"), SOURCE_KEY) || return CorrectedSource()
    name = setting(config, "settings", "scenarios", SOURCE_KEY)
    i = findfirst(entry -> entry.first == name, SCENARIO_SOURCES)
    i === nothing && refuse("bad_config", "settings.scenarios.source $(repr(name)) is not a source; " *
                                          "the sources are $(collect(first.(SCENARIO_SOURCES)))")
    return SCENARIO_SOURCES[i].second
end

"""
    reference_profit_matrix(book, values::ScenarioValues, tick) -> (; contracts, profit, upper)

The placebo's reference: `profit_matrix` of `book` with every contract at its reference price
and no cost, the same contracts in the same order. Optional: a book without a method cannot
run a placebo (`placebo_from` refuses it at start). No fallback method.
"""
function reference_profit_matrix end

"""Whether the solve checks the pricing-law placebo: `NoPlacebo` or `PricingLawPlacebo`, one method of `placebo!` each."""
abstract type Placebo end

"""No placebo (the default): the solve is unchanged."""
struct NoPlacebo <: Placebo end

"""
    PricingLawPlacebo(standard_errors)

Before the arms, `DskitJuMP.check_placebo` on the book's reference and execution profit
matrices: the solve refuses (`placebo_failed`) when a contract's mean reference gain is more
than `standard_errors` standard errors from zero, or its mean execution gain is more than
`standard_errors` of its own standard errors above zero (ADR-0338 amendment 1).
"""
struct PricingLawPlacebo <: Placebo
    standard_errors::Float64
end

"""The keys of `settings.placebo`."""
const PLACEBO_KEYS = ("standard_errors",)

"""
    placebo_from(config, source, book)

Without `settings.placebo`, `NoPlacebo()`. With it, {standard_errors} (a number in (0, Inf)):
`PricingLawPlacebo`, which needs a `source` that follows the pricing law and a `book` with a
`reference_profit_matrix` method; refuses (`bad_config`) otherwise, naming what is missing.
"""
function placebo_from(config::RunConfig, source::ScenarioSource, book)
    haskey(setting(config, "settings"), "placebo") || return NoPlacebo()
    object_with("settings.placebo", setting(config, "settings", "placebo"), PLACEBO_KEYS)
    z = number_in(config, 0, Inf, "settings", "placebo", "standard_errors")
    follows_pricing_law(source) ||
        refuse("bad_config", "settings.placebo needs settings.scenarios.source \"pricing_law\": its values must follow the law that priced the book")
    hasmethod(reference_profit_matrix, Tuple{typeof(book),ScenarioValues,Tick}) ||
        refuse("bad_config", "settings.placebo needs a book with a reference_profit_matrix method; $(typeof(book)) has none")
    return PricingLawPlacebo(z)
end

"""
    placebo!(placebo, env, tick, step, values, priced)

The placebo of the solve on the scenario `values` and the book's `priced` profit matrix: nothing
for `NoPlacebo`; for `PricingLawPlacebo`, `DskitJuMP.check_placebo` (refusing as it does) and a
note with each contract's mean reference gain, its standard error and its mean execution gain.
"""
placebo!(::NoPlacebo, env, tick, step, values, priced) = nothing

function placebo!(p::PricingLawPlacebo, env, tick, step, values, priced)
    reference = reference_profit_matrix(env.settings.book, values, tick)
    reference.contracts == priced.contracts ||
        refuse("bad_data", "the book's reference profit matrix names other contracts than its profit matrix")
    out = DskitJuMP.check_placebo(reference.profit, priced.profit, p.standard_errors; contracts=priced.contracts)
    note!(env, tick, step, "placebo: passed over $(length(priced.contracts)) contracts within $(p.standard_errors) standard errors",
          Dict{String,Any}("standard_errors" => p.standard_errors, "reference_gain" => out.reference_gain,
                           "standard_error" => out.standard_error, "gain" => out.gain))
    return nothing
end

# --- the arms of the solve (ADR-0338 decision item 2) ---------------------------------------------

"""
    SolveArm

One way the solve chooses integer units on the cutoff's one profit matrix. Every arm of a solve
shares the value matrix, the book's `profit_matrix`, the data builders' data, the params (so
alpha and beta), the cash and the outcome function, and is scored by that one outcome. A
concrete arm supplies `choose(arm, inputs, solver_result) -> (; units, record, check)`,
`guard(arm, chosen, outcome)` (which reads `check`) and `arm_note(arm, chosen, guards) -> (text, fields)`.

# Examples

    ProgramArm("e_cvar", "scenario_mean_wealth", OwnInputs(), nothing)
    RuleArm("cash", DskitJuMP.CashRule())
"""
abstract type SolveArm end

"""Which of the solve's data and params a program arm hands its program: `AllInputs` or `OwnInputs`."""
abstract type InputScope end

"""Every data field and param the solve built: the program of `settings.program` alone (today's solve)."""
struct AllInputs <: InputScope end

"""Only the data fields of the program's schema and the params of its `param_names`: an arm beside others."""
struct OwnInputs <: InputScope end

"""
    ProgramArm(name, program, scope, scale_beta)

The arm `name`: the registered `program` solved on its `scope` of the inputs; with `scale_beta`
(a number below the solve's beta) its units are then scaled by `DskitJuMP.scale_to_cvar` to
that smaller beta (`e_cvar_scaled`), and with `nothing` they are kept.

# Examples

    ProgramArm("e_cvar_scaled", "scenario_mean_wealth", OwnInputs(), 0.04)
"""
struct ProgramArm{S<:Union{Nothing,Float64}} <: SolveArm
    name::String
    program::String
    scope::InputScope
    scale_beta::S
end

"""
    RuleArm(name, rule)

The arm `name`: the units of `DskitJuMP.rule_units(rule, ...)` on the solve's profit matrix, base
wealth and bounds, with the params the rule names.

# Examples

    RuleArm("greedy", DskitJuMP.GreedyRule())
"""
struct RuleArm <: SolveArm
    name::String
    rule::DskitJuMP.ScenarioRule
end

"""The keys of one object of `settings.arms`: its name, exactly one of program or rule, and a program arm's optional `scale_beta`."""
const ARM_KEYS = ("name", "program", "rule", "scale_beta")

"""The keys that say what an arm is, each with the parser of `(what, name, object, params)` into its arm."""
const ARM_KINDS = ("program" => (args...) -> program_arm(args...), "rule" => (args...) -> rule_arm(args...))

"""
    arms_from(config, program, params)

The arms of the solve. Without `settings.arms`, the one arm `program` (`settings.program.name`)
on all the inputs: today's solve. With it, a non-empty list of objects {name, program} (with an
optional `scale_beta`) or {name, rule}, solved in order, each named once; `settings.program`
still supplies the params, data builders, data, outcome and cash, and the first arm's solution
is the cutoff's `:solution`. Refuses (`bad_config`, or `unknown_program`) naming the arm.
"""
function arms_from(config::RunConfig, program::String, params::Dict{String,Any})
    haskey(setting(config, "settings"), "arms") || return SolveArm[ProgramArm(program, program, AllInputs(), nothing)]
    list = setting(config, "settings", "arms")
    (list isa Vector{Any} && !isempty(list)) || refuse("bad_config", "settings.arms must be a non-empty list of arms")
    arms = SolveArm[]
    for (i, a) in enumerate(list)
        what = "settings.arms[$(i)]"
        a isa Dict{String,Any} || refuse("bad_config", "$(what) must be an object")
        for key in sort!(collect(keys(a)))
            (key in ARM_KEYS || key == NOTES_KEY) || refuse("bad_config", "unknown key $(what).$(key)")
        end
        name = get(a, "name", nothing)
        (name isa String && !isempty(name)) || refuse("bad_config", "$(what).name must be a non-empty name")
        any(arm -> arm.name == name, arms) && refuse("bad_config", "settings.arms repeats the arm name $(repr(name))")
        kinds = [parse for (key, parse) in ARM_KINDS if haskey(a, key)]
        length(kinds) == 1 ||
            refuse("bad_config", "$(what) holds exactly one of $(join(first.(ARM_KINDS), ", "))")
        push!(arms, only(kinds)(what, name, a, params))
    end
    return arms
end

"""The program arm of the object `a` at `what`: a registered program with `param_names`, and an optional `scale_beta` in [0, beta)."""
function program_arm(what::AbstractString, name::String, a::Dict{String,Any}, params::Dict{String,Any})
    program = a["program"]
    program isa String || refuse("bad_config", "$(what).program must be a program name")
    p = DskitJuMP.lookup_program(program)
    hasmethod(DskitJuMP.param_names, Tuple{typeof(p)}) ||
        refuse("bad_config", "$(what): the program $(program) declares no param_names, so an arm cannot select its params")
    hasmethod(DskitJuMP.schema, Tuple{typeof(p)}) ||
        refuse("bad_config", "$(what): the program $(program) declares no schema, so an arm cannot select its data")
    haskey(a, "scale_beta") || return ProgramArm(name, program, OwnInputs(), nothing)
    beta, cap = a["scale_beta"], get(params, CAP_PARAM, nothing)
    (cap isa Real && !(cap isa Bool)) ||
        refuse("bad_config", "$(what).scale_beta needs settings.program.params.$(CAP_PARAM) as a number")
    (beta isa Real && !(beta isa Bool) && isfinite(beta) && 0 <= beta < cap) ||
        refuse("bad_config", "$(what).scale_beta must be a number in [0, $(cap)), below settings.program.params.$(CAP_PARAM)")
    return ProgramArm(name, program, OwnInputs(), Float64(beta))
end

"""The rule arm of the object `a` at `what`: a rule `DskitJuMP.scenario_rule` knows whose params `params` supply; `scale_beta` refuses."""
function rule_arm(what::AbstractString, name::String, a::Dict{String,Any}, params::Dict{String,Any})
    haskey(a, "scale_beta") && refuse("bad_config", "$(what).scale_beta applies to a program arm only")
    rule = a["rule"]
    known = [DskitJuMP.rule_name(r) for r in DskitJuMP.SCENARIO_RULES]
    (rule isa String && rule in known) ||
        refuse("bad_config", "$(what).rule $(repr(rule)) is not a rule; the rules are $(known)")
    chosen = DskitJuMP.scenario_rule(rule)
    absent = [n for n in DskitJuMP.param_names(chosen) if !haskey(params, n)]
    isempty(absent) ||
        refuse("bad_config", "$(what): the rule $(rule) needs settings.program.params to hold $(absent)")
    return RuleArm(name, chosen)
end

# --- step 8a: centring ---------------------------------------------------------------------------

"""The value a centred PIT is tested against: a w above it counts upper, a w equal to it lower."""
const CENTRE = 0.5

"""
    centring_sample(rows, cell, hmax, m)

The centring sample of `cell` (ADR-0334 addendum 1, item 1): the cell's rows of the joint record
in increasing origin order, kept at positions 1, 1 + hmax, ..., 1 + (n - 1) hmax with
n = floor(m / hmax) (n = 0 when hmax = 0). Kept origins are at least hmax sessions apart, so
their forecast windows do not overlap, and a kept row stays kept as m grows. Refuses
(`bad_data`, naming the cell) when the cell's row count differs from its settled count `m` or an
origin repeats. The one place the sample rule lives in Julia.
"""
function centring_sample(rows, cell::Integer, hmax::Integer, m::Integer)
    own = sort!([r for r in rows if r.g == cell]; by=r -> r.a)
    length(own) == m ||
        refuse("bad_data", "cell $(cell) has $(length(own)) rows in the joint record, not its settled count $(m)")
    allunique(r.a for r in own) || refuse("bad_data", "cell $(cell) has a repeated origin in the joint record")
    hmax >= 0 || refuse("bad_data", "cell $(cell) has a negative horizon $(hmax)")
    n = hmax == 0 ? 0 : m ÷ hmax
    return own[[1 + i * hmax for i in 0:n-1]]
end

"""
    sign_test_p(k, n)

The two-sided exact sign test of `k` upper values among `n`: min(1, 2 P(X <= min(k, n - k)))
with X binomial(n, 1/2); 1 when n = 0.
"""
function sign_test_p(k::Integer, n::Integer)
    0 <= k <= n || refuse("bad_data", "a sign test needs 0 <= k <= n, got k = $(k), n = $(n)")
    n == 0 && return 1.0
    return min(1.0, 2 * cdf(Binomial(n, 0.5), min(k, n - k)))
end

"""
Step 8a: the sign test of each cell on its centring sample; the cells whose p is not below
`settings.centring.alpha` are the working value `:centred`.
"""
function centre!(view::StateView, tick::Tick, env::ChainEnv)
    names = env.settings.names
    record, counters = readable(view, names.record), readable(view, names.counters)
    horizon = readable(view, names.horizon)
    alpha = env.settings.centring.alpha
    bycell = [eltype(record.rows)[] for _ in eachindex(counters.values)]
    for r in record.rows
        push!(bycell[r.g], r)
    end
    centred, tests = Int[], Dict{String,Any}[]
    for g in eachindex(counters.values)
        sample = centring_sample(bycell[g], g, horizon.values[g], counters.values[g])
        k = count(r -> r.w > CENTRE, sample)
        p = sign_test_p(k, length(sample))
        p < alpha || push!(centred, g)
        push!(tests, Dict{String,Any}("cell" => g, "n" => length(sample), "k" => k, "p" => p))
    end
    put_work!(env.scratch, :centred, centred)
    note!(env, tick, view.step.id, "centred cells $(centred)", Dict{String,Any}("centred" => centred, "tests" => tests))
    return nothing
end

# --- step 8: the copula ---------------------------------------------------------------------------

"""Whether a pending row of this disposition can be solved on: only an issued row carries a forecast."""
solvable(::Issued) = true
solvable(::Disposition) = false

"""Stop this cutoff's solve: set `:stopped` to `reason` and log `no solve: <reason>`."""
function stop!(env::ChainEnv, tick::Tick, step::Symbol, reason::AbstractString)
    put_work!(env.scratch, STOPPED, String(reason))
    note!(env, tick, step, "no solve: $(reason)")
    return nothing
end

"""When the solve stopped, log `no solve: <reason>` for `step` and return true; else false."""
function stopped!(env::ChainEnv, tick::Tick, step::Symbol)
    reason = stop_reason(env.scratch)
    reason === nothing && return false
    note!(env, tick, step, "no solve: $(reason)")
    return true
end

"""
Step 8: refit the copula at this cutoff on the joint record over the usable cells (centred, and
holding an issued pending forecast of the current origin; a held row does not count). Every
record row is known by this cutoff. The working value `:copula` is (cells, model,
diagnostics). No usable cell, no score pair over them, or a fit the data cannot support
(`ArgumentError` of DskitCopulas) stops the solve with its reason.
"""
function refit_copula!(view::StateView, tick::Tick, env::ChainEnv)
    names = env.settings.names
    record, pending = readable(view, names.record), readable(view, names.pending)
    step = view.step.id
    usable = Int[]
    for g in work(env.scratch, :centred)
        row = get(pending, (tick.next, g), nothing)
        row !== nothing && solvable(disposition(env, row.reason)) && push!(usable, g)
    end
    isempty(usable) && return stop!(env, tick, step, "no usable cell at cutoff $(tick.next)")
    c, roster = env.settings.copula, env.settings.cells
    position = Dict(g => i for (i, g) in enumerate(usable))
    pairs = [(position[a], position[b]) for (a, b) in c.options.score_pairs if haskey(position, a) && haskey(position, b)]
    isempty(pairs) && return stop!(env, tick, step, "no score pair over the usable cells $(roster[usable])")
    records = records_from([r for r in record.rows if haskey(position, r.g)], roster, r -> tick.next)
    fitted = try
        DskitCopulas.fit_copula(records, tick.next, roster[usable]; family=c.family, merge(c.options, (score_pairs=pairs,))...)
    catch err
        err isa ArgumentError || rethrow()
        return stop!(env, tick, step, "the copula fit refused: $(err.msg)")
    end
    put_work!(env.scratch, :copula, (cells=usable, model=fitted.model, diagnostics=fitted.diagnostics))
    note!(env, tick, step, "copula over cells $(usable), df $(fitted.model.df)",
          Dict{String,Any}("cells" => usable, "df" => json_number(fitted.model.df)))
    return nothing
end

# --- step 9: the scenarios ------------------------------------------------------------------------

"""The random stream of the scenarios drawn at `session` under `seed`: one stream per (seed, session)."""
function cutoff_rng(seed::Integer, session::Integer)
    (seed >= 0 && session >= 0) || refuse("bad_config", "a scenario stream needs seed and session >= 0")
    return Random.Xoshiro(UInt64[seed, session])
end

"""
    scenario_values(uniforms, cells, map_values, levels, pending, origin; source = CorrectedSource())

The value of each cell and scenario: the uniform `uniforms[i, s]` of the cell `cells[i]` taken
to a level by `source` (`level_map`; by default through the inverse of the cell's map,
`map_values[cell, :]` at the thresholds `levels`), then through the inverse CDF of the cell's
pending forecast of `origin`. Refuses (`bad_data`) a cell with no pending row of that origin.
"""
function scenario_values(uniforms::AbstractMatrix, cells::Vector{Int}, map_values::AbstractMatrix, levels, pending, origin::Int;
                         source::ScenarioSource=CorrectedSource())
    size(uniforms, 1) == length(cells) || refuse("bad_data", "one row of uniforms per usable cell")
    values = Matrix{Float64}(undef, size(uniforms))
    for (i, g) in enumerate(cells)
        row = get(pending, (origin, g), nothing)
        row === nothing && refuse("bad_data", "no pending forecast of (origin, cell) = $((origin, g)) for its scenario values")
        level = level_map(source, levels, map_values[g, :])
        forecast = MixtureForecast(row.weights, row.centres, row.widths)
        for s in axes(uniforms, 2)
            values[i, s] = forecast_quantile(forecast, row.level, row.scale, level(uniforms[i, s]))
        end
    end
    return values
end

"""
Step 9: draw `settings.scenarios.count` uniforms from the fitted copula on the stream of
(seed, cutoff) and turn them into scenario values with the configured source (by default
through the current map) and the pending forecasts of the current origin. The working value
`:values` is a `ScenarioValues`.
"""
function scenarios!(view::StateView, tick::Tick, env::ChainEnv)
    stopped!(env, tick, view.step.id) && return nothing
    names = env.settings.names
    maps, pending = readable(view, names.map), readable(view, names.pending)
    fit = work(env.scratch, :copula)
    haskey(maps.versions, tick.next) || refuse("bad_data", "no map version for origin $(tick.next)")
    draws = env.settings.scenarios
    uniforms = DskitCopulas.sample_copula(cutoff_rng(draws.seed, tick.next), fit.model, draws.count)
    values = scenario_values(uniforms, fit.cells, version(maps, tick.next), thresholds(env), pending, tick.next;
                             source=draws.source)
    put_work!(env.scratch, :values, ScenarioValues(fit.cells, values))
    note!(env, tick, view.step.id, "$(draws.count) scenarios$(source_note(draws.source)) over cells $(fit.cells)")
    return nothing
end

# --- the solve ------------------------------------------------------------------------------------

"""
Whether the `check_outcome` that ran on `outcome` and `params` of program `p` is a guard of the
program's own, not DskitJuMP's accepting default (dispatch on the actual argument types).
"""
has_guard(p::DskitJuMP.Program, outcome, params) =
    which(DskitJuMP.check_outcome, Tuple{typeof(p),typeof(outcome),typeof(params)}) !==
    which(DskitJuMP.check_outcome, Tuple{DskitJuMP.Program,Any,Any})

"""
    solve_inputs(program, priced, n)

The inputs every arm of a solve shares: the data of the book's `priced` profit matrix over `n`
scenarios at the configured cash, then each configured data builder's data and params, and the
keywords the builders hand the outcome function: `(; data, params, options)`.
"""
function solve_inputs(program, priced, n::Integer)
    data = Dict{String,Any}(SCENARIO_DATA.contracts => priced.contracts, SCENARIO_DATA.profit => priced.profit,
                            SCENARIO_DATA.base_wealth => fill(program.cash, n), SCENARIO_DATA.upper => priced.upper)
    params = Dict{String,Any}(program.params)
    options = NamedTuple()
    for (_, builder) in program.builders
        added = builder(program.config, (; data, params))
        merge!(data, added.data)
        merge!(params, added.params)
        options = merge(options, added.outcome_options)
    end
    return (; data, params, options)
end

"""The data and params of the inputs program `p` reads under `scope` (see `AllInputs`, `OwnInputs`)."""
scoped(::AllInputs, p, data, params) = (data, params)
function scoped(::OwnInputs, p, data, params)
    fields = Set(f.name for f in DskitJuMP.schema(p).fields)
    return (Dict{String,Any}(k => v for (k, v) in data if k in fields), own_params(p, params))
end

"""The params of `params` that `owner` (a program or a rule) names in its `param_names`."""
own_params(owner, params) = Dict{String,Any}(k => params[k] for k in DskitJuMP.param_names(owner) if haskey(params, k))

"""The arm's units after its scale: kept without `scale_beta`; `DskitJuMP.scale_to_cvar` to it with one."""
scaled_units(::Nothing, units, data, params) = units
scaled_units(beta::Float64, units, data, params) =
    DskitJuMP.scale_to_cvar(data[SCENARIO_DATA.profit], data[SCENARIO_DATA.base_wealth], units, params[TAIL_PARAM], beta)

"""
    choose(arm, inputs, solver_result) -> (; units, record, check)

The units `arm` holds on the solve's shared `inputs`, the solver record (`nothing` for a rule) and
what `guard` reads. A program that returns no point refuses (`solve_failed`).
"""
function choose(arm::ProgramArm, inputs, solver_result)
    p = DskitJuMP.lookup_program(arm.program)
    data, params = scoped(arm.scope, p, inputs.data, inputs.params)
    result = solver_result(arm.program, data, params)
    solved = result.solution["units"]
    solved === nothing && refuse("solve_failed", "$(arm.program) at cutoff $(inputs.cutoff) returned no point")
    units = scaled_units(arm.scale_beta, solved, data, params)
    return (units=units, record=result.record, check=(program=p, params=params, solved=solved))
end

function choose(arm::RuleArm, inputs, solver_result)
    data = inputs.data
    upper = data[SCENARIO_DATA.upper]
    all(u -> u isa Integer, upper) || refuse("bad_data", "the book's bounds must be integers for the rule $(arm.name)")
    units = DskitJuMP.rule_units(arm.rule, data[SCENARIO_DATA.profit], data[SCENARIO_DATA.base_wealth],
                                 collect(Int, upper), own_params(arm.rule, inputs.params))
    return (units=units, record=nothing, check=nothing)
end

"""
    guard(arm, chosen, outcome) -> "passed" or "none"

A program arm's `check_outcome` with the program's own typed params (refusing as it does), and
whether a guard of the program's own ran; a rule meets its CVaR target by construction: "none".
"""
function guard(::ProgramArm, chosen, outcome)
    p = chosen.check.program
    typed = DskitJuMP.typed_params(p, chosen.check.params, String[])
    DskitJuMP.check_outcome(p, outcome, typed)
    return has_guard(p, outcome, typed) ? "passed" : "none"
end

guard(::RuleArm, chosen, outcome) = "none"

"""The scale part of a program arm's note: nothing unscaled; the solved units and the beta when scaled."""
scale_note(::Nothing, solved) = ("", Dict{String,Any}())
scale_note(beta::Float64, solved) =
    (" (solved $(solved), scaled to beta $(beta))", Dict{String,Any}("solved_units" => solved, "scale_beta" => beta))

"""
    arm_note(arm, chosen, guards) -> (text, fields)

The note of one arm before its outcome fields: a program arm's units, objective and guards (as
the one-program solve always wrote them), a rule arm's units and rule.
"""
function arm_note(arm::ProgramArm, chosen, guards)
    objective = chosen.record["objective"]
    detail, extra = scale_note(arm.scale_beta, chosen.check.solved)
    fields = merge(Dict{String,Any}("units" => chosen.units, "objective" => objective, "guards" => guards), extra)
    return "$(arm.name): units $(chosen.units)$(detail), objective $(objective); guards: $(guards)", fields
end

arm_note(arm::RuleArm, chosen, guards) =
    ("$(arm.name): units $(chosen.units), rule $(DskitJuMP.rule_name(arm.rule)); guards: $(guards)",
     Dict{String,Any}("units" => chosen.units, "rule" => DskitJuMP.rule_name(arm.rule), "guards" => guards))

"""
    solve!(view, tick, env; solver_result = DskitJuMP.solve_program)

The solve: the value matrix (`work`), the configured book's `profit_matrix`, each configured
data builder (`solve_inputs`), then for each arm of `settings` in order (`arms_from`) its units
(`choose`: `solver_result(name, data, params)` for a program, `DskitJuMP.rule_units` for a rule),
the configured outcome function on those units with the shared data and params, and `guard`; one
note per arm with the units, the objective or rule, the outcome and whether a guard ran. With
`settings.placebo`, `placebo!` runs before the arms and notes (or refuses) first. The
working value `:solution` is the first arm's (units, outcome, record) and `:arms` every arm's
(name, units, outcome, record). A config without `settings.arms` has the one arm of its program,
on all the inputs: the one-program solve, unchanged. It reads no carried state. A stopped solve
logs and returns; a missing value matrix refuses. `solver_result` is private (a test's stand-in
for the solver); no config key reaches it.
"""
function solve!(view::StateView, tick::Tick, env::ChainEnv; solver_result=DskitJuMP.solve_program)
    step = view.step.id
    stopped!(env, tick, step) && return nothing
    values = work(env.scratch, :values)
    program = env.settings.program
    priced = profit_matrix(env.settings.book, values, tick)
    n = size(values.values, 2)
    (size(priced.profit) == (length(priced.contracts), n) && length(priced.upper) == length(priced.contracts)) ||
        refuse("bad_data", "the book's profit matrix must be contracts x $(n) scenarios with one bound per contract")
    placebo!(env.settings.placebo, env, tick, step, values, priced)
    inputs = merge(solve_inputs(program, priced, n), (cutoff=tick.next,))
    solutions = NamedTuple[]
    for arm in env.settings.arms
        chosen = choose(arm, inputs, solver_result)
        outcome = program.outcome(inputs.data, chosen.units, inputs.params; inputs.options...)
        text, fields = arm_note(arm, chosen, guard(arm, chosen, outcome))
        for (key, value) in pairs(outcome)
            fields[String(key)] = value
        end
        push!(solutions, (name=arm.name, units=chosen.units, outcome=outcome, record=chosen.record))
        note!(env, tick, step, text, fields)
    end
    first_arm = first(solutions)
    put_work!(env.scratch, :solution, (units=first_arm.units, outcome=first_arm.outcome, record=first_arm.record))
    put_work!(env.scratch, :arms, solutions)
    return nothing
end

# --- the registered builder and outcome -----------------------------------------------------------

"""
The data builder `log_envelope`: tangents of ln(W / w0) at `settings.program.data.knots`
(`DskitJuMP.log_envelope` at the mean base wealth), their floor and cap params, and the knots
for the outcome.
"""
function envelope_data(config::RunConfig, base)
    knots = setting(config, "settings", "program", "data", "knots")
    (knots isa Vector{Any} && !isempty(knots) && all(x -> x isa Real && !(x isa Bool), knots)) ||
        refuse("bad_config", "settings.program.data.knots must be a non-empty list of numbers")
    points = Float64.(knots)
    e = DskitJuMP.log_envelope(points, DskitJuMP.mean_base_wealth(Float64.(base.data[SCENARIO_DATA.base_wealth])))
    return (data=Dict{String,Any}(ENVELOPE_DATA.intercept => e.intercept, ENVELOPE_DATA.slope => e.slope),
            params=Dict{String,Any}(name => getproperty(e, Symbol(name)) for name in DskitJuMP.RANGE_PARAMS),
            outcome_options=(points=points,))
end

"""The outcome `scenario_wealth`: `DskitJuMP.scenario_outcome` of the units on the solve's data at its tail level."""
scenario_wealth(data, units, params; options...) =
    DskitJuMP.scenario_outcome(data[SCENARIO_DATA.profit], data[SCENARIO_DATA.base_wealth], units,
                               params[TAIL_PARAM]; options...)
