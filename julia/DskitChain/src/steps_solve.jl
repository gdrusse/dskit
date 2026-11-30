# The kernels of steps 8a, 8, 9 and the solve (ADR-0334 addendum 1, item 1). They run at solve
# cutoffs after the update steps, reach carried state only through their `StateView`, and hand
# their results to the next step as working values of the cutoff (`put_work!`, `work`): the
# centred cells, the fitted copula, the scenario values, the solution. When the copula fit
# stops, `refit_copula!` sets the `:stopped` working value and the later steps log it and return.

# --- the settings of the solve-time steps -------------------------------------------------------

"""The sections of `settings` the solve-time steps own (the chain task's `SETTINGS_KEYS` adds them)."""
const SOLVE_KEYS = ("centring", "copula", "scenarios", "program", "book")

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
`settings.scenarios` {count, seed}, `settings.program` {name, params, data_builders, data,
outcome, cash} and `settings.book` {name, ...}. Refuses (`bad_config`, or `unknown_program`)
a null value, an unknown key, and a program, data builder, outcome or book that is not
registered, naming it; a book type without `profit_matrix` refuses too. Returns a named tuple
the run merges into its settings.
"""
function solve_settings(config::RunConfig, cells::Vector{String})
    object_with("settings.centring", setting(config, "settings", "centring"), ("alpha",))
    alpha = number_in(config, 0, 1, "settings", "centring", "alpha")
    copula = candidate_from(setting(config, "settings", "copula"), cells, "settings.copula")
    object_with("settings.scenarios", setting(config, "settings", "scenarios"), ("count", "seed"))
    scenarios = (count=int_setting(config, 1, "settings", "scenarios", "count"),
                 seed=int_setting(config, 0, "settings", "scenarios", "seed"))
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
    return (cells=cells, centring=(alpha=alpha,), copula=copula, scenarios=scenarios, program=program,
            book=book_from(setting(config, "settings", "book")))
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
    scenario_values(uniforms, cells, map_values, levels, pending, origin)

The value of each cell and scenario: the uniform `uniforms[i, s]` of the cell `cells[i]` taken
through the inverse of the cell's map (`map_values[cell, :]` at the thresholds `levels`), then
through the inverse CDF of the cell's pending forecast of `origin`. Refuses (`bad_data`) a cell
with no pending row of that origin.
"""
function scenario_values(uniforms::AbstractMatrix, cells::Vector{Int}, map_values::AbstractMatrix, levels, pending, origin::Int)
    size(uniforms, 1) == length(cells) || refuse("bad_data", "one row of uniforms per usable cell")
    values = Matrix{Float64}(undef, size(uniforms))
    for (i, g) in enumerate(cells)
        row = get(pending, (origin, g), nothing)
        row === nothing && refuse("bad_data", "no pending forecast of (origin, cell) = $((origin, g)) for its scenario values")
        inverse = ThresholdMap(levels, map_values[g, :])
        forecast = MixtureForecast(row.weights, row.centres, row.widths)
        for s in axes(uniforms, 2)
            values[i, s] = forecast_quantile(forecast, row.level, row.scale, map_invert(inverse, uniforms[i, s]))
        end
    end
    return values
end

"""
Step 9: draw `settings.scenarios.count` uniforms from the fitted copula on the stream of
(seed, cutoff) and turn them into scenario values with the current map and the pending
forecasts of the current origin. The working value `:values` is a `ScenarioValues`.
"""
function scenarios!(view::StateView, tick::Tick, env::ChainEnv)
    stopped!(env, tick, view.step.id) && return nothing
    names = env.settings.names
    maps, pending = readable(view, names.map), readable(view, names.pending)
    fit = work(env.scratch, :copula)
    haskey(maps.versions, tick.next) || refuse("bad_data", "no map version for origin $(tick.next)")
    draws = env.settings.scenarios
    uniforms = DskitCopulas.sample_copula(cutoff_rng(draws.seed, tick.next), fit.model, draws.count)
    values = scenario_values(uniforms, fit.cells, version(maps, tick.next), thresholds(env), pending, tick.next)
    put_work!(env.scratch, :values, ScenarioValues(fit.cells, values))
    note!(env, tick, view.step.id, "$(draws.count) scenarios over cells $(fit.cells)")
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
    solve!(view, tick, env; solver_result = DskitJuMP.solve_program)

The solve: the value matrix (`work`), the configured book's `profit_matrix`, each configured
data builder, `solver_result(name, data, params)`, the configured outcome function on the
returned units, and `check_outcome` of the program with its own typed params; the working value
`:solution` and a note with the units, the objective, the outcome and whether a guard ran. It
reads no carried state. A stopped solve logs and returns; a missing value matrix refuses.
`solver_result` is private (a test's stand-in for the solver); no config key reaches it.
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
    result = solver_result(program.name, data, params)
    units = result.solution["units"]
    units === nothing && refuse("solve_failed", "$(program.name) at cutoff $(tick.next) returned no point")
    outcome = program.outcome(data, units, params; options...)
    p = DskitJuMP.lookup_program(program.name)
    typed = DskitJuMP.typed_params(p, params, String[])
    DskitJuMP.check_outcome(p, outcome, typed)
    guards = has_guard(p, outcome, typed) ? "passed" : "none"
    put_work!(env.scratch, :solution, (units=units, outcome=outcome, record=result.record))
    fields = Dict{String,Any}("units" => units, "objective" => result.record["objective"], "guards" => guards)
    for (key, value) in pairs(outcome)
        fields[String(key)] = value
    end
    note!(env, tick, step, "$(program.name): units $(units), objective $(result.record["objective"]); guards: $(guards)", fields)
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
