# The scenario wealth programs (ADR-0333): size integer units of contracts against an
# opaque contracts x scenarios profit matrix under a Rockafellar-Uryasev CVaR cap.
#
# Sets: contracts a (one side of one quote), scenarios w (N of them), tangent points r
# (the envelope program only). Given: profit[a, w] of one unit held to expiry, the base
# wealth b[w] (cash plus the held book's value in w), the displayed size upper[a], the
# tail level alpha in (0, 1) and the allowed tail loss beta >= 0 as a fraction of
# w0 = (1/N) sum_w b[w] (derived here from b, never sent twice). Decisions: units[a] in
# {0, ..., upper[a]} (a domain, not a policy row: one cannot fill more than displayed),
# wealth[w] free, eta free, excess[w] >= 0.
#
#   wealth  wealth[w] = b[w] + sum_a profit[a, w] units[a]                    for every w
#   tail    w0 - wealth[w] - eta - excess[w] <= 0                              for every w
#   cvar    eta + (1 / ((1 - alpha) N)) sum_w excess[w] <= beta w0
#
# The two programs differ only in hooks (the data and params they read, `add_objective!`,
# `param_names`, `check_outcome`); nothing branches on kind.
#
#   scenario_mean_wealth      maximise (1/N) sum_w wealth[w] - w0
#   scenario_envelope_wealth  maximise (1/N) sum_w u[w], u[w] free, subject to
#     envelope  u[w] - slope[r] wealth[w] <= intercept[r]                     for every w, r
#     floor     wealth[w] >= wealth_floor                                     for every w
#     cap       u[w] <= utility_cap                                           for every w
#
# The tangents arrive as data in wealth units and the floor and cap as params;
# `log_envelope` builds all four from tangent points y[r] and w0 (slope 1/(y w0),
# intercept ln y - 1, wealth_floor y_min w0, utility_cap ln y_max). The envelope equals
# ln(W / w0) only at the knots. Below y_min it stays finite where ln falls to minus
# infinity, so the floor keeps every scenario inside the knots' range from below (ruin is
# infeasible in the model, not refused afterwards). Above y_max it grows linearly where ln
# flattens, so the cap holds it at ln y_max: the program under-values upside beyond the
# knots and never over-values it. Between knots it stays an upper bound of ln.
#
# The program never evaluates a logarithm. The solution is the units per contract only:
# eta and excess are not unique at an optimum (any eta between the tail quantiles is
# tight), and HiGHS gives no duals on a MILP, so neither is reported; the record's `cvar`
# row carries the cap's slack. `scenario_outcome` recomputes the outcome from the data and
# the units, never from solver values, with the Python owners' rules (`weighted_cvar`,
# `tangent_utility`), pinned by the committed fixture test/fixtures/scenario_parity.json.
# No update! hook: a change rebuilds.

"""The two scenario wealth programs (see the file header); concrete subtypes add an objective."""
abstract type ScenarioWealth <: Program end

"""`scenario_mean_wealth`: expected wealth gain under the CVaR cap (ADR-0333 objective E)."""
struct ScenarioMeanWealth <: ScenarioWealth end

"""`scenario_envelope_wealth`: the mean of a capped tangent envelope of log wealth above a
wealth floor, under the CVaR cap (ADR-0333 objective K)."""
struct ScenarioEnvelopeWealth <: ScenarioWealth end

"""The fields every scenario wealth program reads."""
const SCENARIO_FIELDS = [FieldSpec("contracts", "string", ["contract"]),
                         FieldSpec("profit", "float64", ["contract", "scenario"]),
                         FieldSpec("base_wealth", "float64", ["scenario"]),
                         FieldSpec("upper", "int64", ["contract"])]

"""The dimensions every scenario wealth program reads: scenarios are positions."""
const SCENARIO_DIMS = Pair{String,Union{Nothing,String}}["contract" => "contracts", "scenario" => nothing]

"""The envelope program's extra fields: one tangent line per knot, in wealth units."""
const ENVELOPE_FIELDS = [FieldSpec("tangent_intercept", "float64", ["knot"]),
                         FieldSpec("tangent_slope", "float64", ["knot"])]

const SCENARIO_GROUPS = [GroupSpec("units", ["contract"], "integer")]

"""The params every scenario wealth program reads: the CVaR tail level and allowed loss."""
const CVAR_PARAMS = ("alpha", "beta")
"""The most units one contract may hold for `scale_to_cvar`, which enumerates every `j / units[a]` exactly."""
const MAX_SCALED_UNITS = 1_000_000

"""The envelope program's own params: the range its tangents are trusted on."""
const RANGE_PARAMS = ("wealth_floor", "utility_cap")

param_names(::ScenarioMeanWealth) = CVAR_PARAMS
param_names(::ScenarioEnvelopeWealth) = (CVAR_PARAMS..., RANGE_PARAMS...)

"""
    ScenarioData{T}(contracts, profit, base_wealth, upper, w0, objective)

The typed data: `profit` is contracts x scenarios, `w0` the mean base wealth, and
`objective` the concrete program's own data (`nothing` for the mean program).
"""
struct ScenarioData{T}
    contracts::Vector{String}
    profit::Matrix{Float64}
    base_wealth::Vector{Float64}
    upper::Vector{Int}
    w0::Float64
    objective::T
end

"""
    Tangents(intercept, slope)

The envelope's tangent lines: `u <= intercept[r] + slope[r] * wealth`.
"""
struct Tangents
    intercept::Vector{Float64}
    slope::Vector{Float64}
end

"""
    EnvelopeRange(wealth_floor, utility_cap)

The envelope program's own params: the least wealth any scenario may end with (> 0, in
wealth units) and the most utility any scenario may count (in units of ln(W / w0)).
"""
struct EnvelopeRange
    wealth_floor::Float64
    utility_cap::Float64
end

"""
    ScenarioParams{T}(alpha, beta, objective)

The typed params: the CVaR tail level, the allowed tail loss as a fraction of w0, and
the concrete program's own params (`nothing` for the mean program, an `EnvelopeRange`
for the envelope program).
"""
struct ScenarioParams{T}
    alpha::Float64
    beta::Float64
    objective::T
end

"""
    ScenarioState(units, wealth, eta, excess, tail, cvar, objective_rows)

The live model's references; `objective_rows` holds the concrete program's own named row
groups, in record order (none for the mean program).
"""
struct ScenarioState
    units::Vector{VariableRef}
    wealth::Vector{VariableRef}
    eta::VariableRef
    excess::Vector{VariableRef}
    tail::Vector{LessRef}
    cvar::Vector{LessRef}
    objective_rows::Vector{Pair{String,Vector{LessRef}}}
end

program_name(::ScenarioMeanWealth) = "scenario_mean_wealth"
program_name(::ScenarioEnvelopeWealth) = "scenario_envelope_wealth"
variable_groups(::ScenarioWealth) = SCENARIO_GROUPS

"""The scenario mean program's schema: the shared fields only."""
const MEAN_SCHEMA = Schema(SCENARIO_FIELDS, SCENARIO_DIMS)

"""The envelope program's schema: the shared fields and the tangents over `knot`."""
const ENVELOPE_SCHEMA = Schema(vcat(SCENARIO_FIELDS, ENVELOPE_FIELDS),
                               vcat(SCENARIO_DIMS, Pair{String,Union{Nothing,String}}["knot" => nothing]))

schema(::ScenarioMeanWealth) = MEAN_SCHEMA
schema(::ScenarioEnvelopeWealth) = ENVELOPE_SCHEMA

# --- the hooks a concrete scenario program supplies -----------------------------------

"""The concrete program's own typed data from `cols` (`nothing` when it reads none)."""
function objective_data end

objective_data(::ScenarioMeanWealth, ::Columns) = nothing

function objective_data(::ScenarioEnvelopeWealth, cols::Columns)
    intercept = column(cols, "tangent_intercept", Float64).values
    slope = column(cols, "tangent_slope", Float64).values
    isempty(slope) && refuse("bad_data", "the envelope needs at least one tangent")
    all(s -> s > 0, slope) ||
        refuse("bad_data", "every tangent_slope must be > 0 (a tangent of an increasing utility)")
    return Tangents(intercept, slope)
end

"""The concrete program's own typed params from `raw` (`nothing` when it reads none)."""
function objective_params end

objective_params(::ScenarioMeanWealth, ::Dict{String,Any}) = nothing

function objective_params(::ScenarioEnvelopeWealth, raw::Dict{String,Any})
    lowest, highest = wire_number(raw["wealth_floor"]), wire_number(raw["utility_cap"])
    (lowest !== nothing && isfinite(lowest) && lowest > 0) ||
        refuse("bad_request", "wealth_floor must be a finite number > 0 (wealth units), " *
                              "got $(repr(raw["wealth_floor"]))")
    (highest !== nothing && isfinite(highest)) ||
        refuse("bad_request", "utility_cap must be a finite number, got $(repr(raw["utility_cap"]))")
    return EnvelopeRange(lowest, highest)
end

"""
    add_objective!(model, p, setup, wealth)

Set program `p`'s objective over the scenario `wealth` variables; return its own named
row groups in record order (none when it adds no row).
"""
function add_objective! end

function add_objective!(model::Model, ::ScenarioMeanWealth, setup::Setup, wealth::Vector{VariableRef})
    d = setup.data
    mean = AffExpr(-d.w0)
    for v in wealth
        add_to_expression!(mean, 1.0 / length(wealth), v)
    end
    @objective(model, Max, mean)
    return Pair{String,Vector{LessRef}}[]
end

function add_objective!(model::Model, ::ScenarioEnvelopeWealth, setup::Setup, wealth::Vector{VariableRef})
    t, bounds = setup.data.objective, setup.params.objective
    n = length(wealth)
    u = @variable(model, [1:n])
    envelope = Vector{LessRef}(undef, n * length(t.slope))
    k = 0
    for w in 1:n, r in eachindex(t.slope)
        envelope[k += 1] = @constraint(model, u[w] - t.slope[r] * wealth[w] <= t.intercept[r])
    end
    # Affine rows, not variable bounds: each is a record row with its own slack.
    floor_rows = LessRef[@constraint(model, AffExpr(0.0, wealth[w] => -1.0) <= -bounds.wealth_floor)
                         for w in 1:n]
    cap_rows = LessRef[@constraint(model, AffExpr(0.0, u[w] => 1.0) <= bounds.utility_cap)
                       for w in 1:n]
    objective = AffExpr(0.0)
    for v in u
        add_to_expression!(objective, 1.0 / n, v)
    end
    @objective(model, Max, objective)
    return Pair{String,Vector{LessRef}}["envelope" => envelope, "floor" => floor_rows, "cap" => cap_rows]
end

# --- the shared lifecycle -------------------------------------------------------------

function typed_data(p::ScenarioWealth, cols::Columns)
    profit = row_major_matrix(column(cols, "profit", Float64))
    base = column(cols, "base_wealth", Float64).values
    upper = column(cols, "upper", Int64).values
    all(q -> q >= 0, upper) || refuse("bad_data", "every upper (displayed size) must be >= 0")
    return ScenarioData(column(cols, "contracts", String).values, profit, base, upper,
                        mean_base_wealth(base), objective_data(p, cols))
end

"""The mean base wealth w0 of `base`; `bad_data` unless it is finite and > 0."""
function mean_base_wealth(base::AbstractVector{Float64})
    isempty(base) && refuse("bad_data", "at least one scenario is required")
    w0 = sum(base) / length(base)
    (isfinite(w0) && w0 > 0) ||
        refuse("bad_data", "the mean base wealth w0 must be finite and > 0, got $w0")
    return w0
end

"""The tail level `v` as a `Float64` in (0, 1); `bad_request` naming the value if not."""
function checked_alpha(v)
    alpha = wire_number(v)
    (alpha !== nothing && 0 < alpha < 1) ||
        refuse("bad_request", "alpha must be a number in (0, 1), got $(repr(v))")
    return alpha
end

function typed_params(p::ScenarioWealth, raw::Dict{String,Any}, ::Vector{String})
    exact_params(p, raw)
    return ScenarioParams(checked_alpha(raw["alpha"]), checked_beta(raw["beta"]), objective_params(p, raw))
end

"""The allowed tail loss `v` as a `Float64`, finite and >= 0; `bad_request` naming it if not."""
function checked_beta(v)
    beta = wire_number(v)
    (beta !== nothing && isfinite(beta) && beta >= 0) ||
        refuse("bad_request", "beta must be a finite number >= 0, got $(repr(v))")
    return beta
end

function build!(model::Model, p::ScenarioWealth, setup::Setup{<:ScenarioData,<:ScenarioParams})
    d, q = setup.data, setup.params
    na, n = size(d.profit)
    units = @variable(model, [a = 1:na], Int, lower_bound = 0, upper_bound = d.upper[a])
    wealth = @variable(model, [1:n])
    eta = @variable(model)
    excess = @variable(model, [1:n], lower_bound = 0)
    for w in 1:n
        expr = AffExpr(0.0, wealth[w] => 1.0)
        for a in 1:na
            add_to_expression!(expr, -d.profit[a, w], units[a])
        end
        @constraint(model, expr == d.base_wealth[w])
    end
    tail = Vector{LessRef}(undef, n)
    for w in 1:n
        tail[w] = @constraint(model, -wealth[w] - eta - excess[w] <= -d.w0)
    end
    cap = AffExpr(0.0, eta => 1.0)
    for z in excess
        add_to_expression!(cap, 1.0 / ((1 - q.alpha) * n), z)
    end
    cvar = LessRef[@constraint(model, cap <= q.beta * d.w0)]
    rows = add_objective!(model, p, setup, wealth)
    return ScenarioState(units, wealth, eta, excess, tail, cvar, rows)
end

variables(::ScenarioWealth, state::ScenarioState) = Any[state.units]

function constraint_groups(::ScenarioWealth, state::ScenarioState, ::Setup)
    return Pair{String,Vector{LessRef}}["cvar" => state.cvar, state.objective_rows...]
end

function solution(::ScenarioWealth, state::ScenarioState, ::Setup, at)
    at === nothing && return Dict{String,Any}("units" => nothing)
    return Dict{String,Any}("units" => Int[Int(at(x)) for x in state.units])
end

# --- the envelope's data, the exact recompute and the guard ---------------------------

"""
    log_envelope(points, w0) -> (; intercept, slope, wealth_floor, utility_cap)

The envelope program's data and range params for ln(W / w0) with tangents at the wealth
ratios `points` (W = y w0, every y finite and > 0): `slope[r] = 1 / (y[r] w0)` and
`intercept[r] = ln y[r] - 1` in wealth units (the tangent u <= ln y - 1 + W / (y w0),
equal to `tangent_utility` at gamma 1 in the pyomo pack), `wealth_floor = y_min w0` and
`utility_cap = ln y_max`. `bad_data` when a point or w0 cannot carry a tangent.

# Examples

    e = log_envelope([0.5, 1.0, 2.0], 1000.0)
    e.slope         # [0.002, 0.001, 0.0005]
    e.wealth_floor  # 500.0
"""
function log_envelope(points::AbstractVector{<:Real}, w0::Real)
    isempty(points) && refuse("bad_data", "the envelope needs at least one tangent point")
    all(y -> isfinite(y) && y > 0, points) ||
        refuse("bad_data", "every tangent point y = W / w0 must be finite and > 0")
    (isfinite(w0) && w0 > 0) || refuse("bad_data", "w0 must be finite and > 0, got $w0")
    ys = Float64.(points)
    return (; intercept=[log(y) - 1 for y in ys], slope=[1 / (y * w0) for y in ys],
            wealth_floor=minimum(ys) * w0, utility_cap=log(maximum(ys)))
end

"""
    weighted_cvar(losses, weights, alpha) -> (cvar, eta)

The exact CVaR of a discrete weighted loss distribution by the pyomo pack's
`weighted_cvar` rule, step for step: eta is the first loss, in sorted order, whose
cumulative weight reaches alpha, and cvar = eta + sum(weights * max(loss - eta, 0)) /
(1 - alpha).
"""
function weighted_cvar(losses::Vector{Float64}, weights::Vector{Float64}, alpha::Float64)
    order = sortperm(losses)
    cum = cumsum(weights[order])
    eta = losses[order[min(searchsortedfirst(cum, alpha), length(losses))]]
    return eta + sum(weights .* max.(losses .- eta, 0.0)) / (1 - alpha), eta
end

"""
    scenario_outcome(profit, base_wealth, units, alpha; points = nothing)

The exact outcome of `units` (one per contract, integers >= 0) on equally weighted
scenarios, recomputed from the data, never from solver values. `profit` is contracts x
scenarios. Returns a named tuple:

- `w0`: the mean base wealth; `min_wealth`: the least scenario wealth W[w];
- `expected_gain`: mean W - w0;
- `cvar`, `eta`: the exact CVaR at `alpha` of the losses w0 - W and its quantile (the
  pyomo pack's `weighted_cvar` rule);
- `mean_log`: mean ln(W / w0), `-Inf` when a scenario's wealth is <= 0;
- with tangent `points` (see `log_envelope`), `beyond_knots`: the scenarios with
  W / w0 above y_max, and `envelope_gap`: the largest amount by which the program's
  utility (the tangent envelope, capped at ln y_max) exceeds ln(W / w0) over the
  scenarios (`Inf` at a wealth <= 0; at most zero when every W / w0 is a knot or above
  y_max). Both `nothing` without points.

`bad_data` or `bad_request` when the shapes disagree or a value cannot be computed with.
"""
function scenario_outcome(profit::AbstractMatrix{<:Real}, base_wealth::AbstractVector{<:Real},
                          units::AbstractVector{<:Integer}, alpha::Real; points=nothing)
    a, base, w0 = scenario_inputs(profit, base_wealth, units, alpha)
    n = size(profit, 2)
    wealth = units_wealth(profit, base, units)
    cvar, eta = wealth_cvar(wealth, w0, a)
    logs = [W > 0 ? log(W / w0) : -Inf for W in wealth]
    beyond, gap = nothing, nothing
    if points !== nothing
        e = log_envelope(points, w0)
        model_u = [min(minimum(e.intercept .+ e.slope .* W), e.utility_cap) for W in wealth]
        beyond = count(W -> W / w0 > maximum(points), wealth)
        gap = maximum(model_u .- logs)
    end
    return (; expected_gain=sum(wealth) / n - w0, cvar, eta, mean_log=sum(logs) / n,
            min_wealth=minimum(wealth), w0, beyond_knots=beyond, envelope_gap=gap)
end

"""
    scenario_inputs(profit, base_wealth, units, alpha) -> (alpha, base, w0)

`scenario_outcome`'s checks of its inputs, in its order: the shapes, the unit counts >= 0,
alpha in (0, 1) and w0 finite and > 0. Returns the checked alpha, the base wealth as
`Float64` and w0.
"""
function scenario_inputs(profit::AbstractMatrix{<:Real}, base_wealth::AbstractVector{<:Real},
                         units::AbstractVector{<:Integer}, alpha::Real)
    na, n = size(profit)
    length(base_wealth) == n ||
        refuse("bad_data", "base_wealth has $(length(base_wealth)) scenarios, profit has $n")
    length(units) == na || refuse("bad_data", "units has $(length(units)) contracts, profit has $na")
    all(x -> x >= 0, units) || refuse("bad_data", "every unit count must be >= 0")
    a = checked_alpha(Float64(alpha))
    base = Float64.(base_wealth)
    return a, base, mean_base_wealth(base)
end

"""
The scenario wealth `base + units' profit` of checked `units` on the `Float64` base wealth
`base` (`scenario_inputs`); `bad_data` unless every scenario wealth is finite.
"""
function units_wealth(profit::AbstractMatrix{<:Real}, base::Vector{Float64}, units::AbstractVector{<:Integer})
    wealth = base .+ vec(permutedims(Float64.(units)) * profit)
    all(isfinite, wealth) || refuse("bad_data", "every scenario wealth must be finite")
    return wealth
end

"""The exact CVaR at the checked `alpha` of the losses w0 - W of equally weighted scenario wealth `wealth`, by `weighted_cvar`: (cvar, eta)."""
wealth_cvar(wealth, w0, alpha) =
    weighted_cvar(w0 .- wealth, fill(1.0 / length(wealth), length(wealth)), alpha)

"""
    scenario_cvar(profit, base_wealth, units, alpha) -> (; cvar, w0)

`scenario_outcome`'s `cvar` and `w0` of `units`, bit for bit and with its refusals, without
the parts of the outcome a CVaR test does not read (the logs, the envelope).
"""
function scenario_cvar(profit::AbstractMatrix{<:Real}, base_wealth::AbstractVector{<:Real},
                       units::AbstractVector{<:Integer}, alpha::Real)
    a, base, w0 = scenario_inputs(profit, base_wealth, units, alpha)
    cvar, _ = wealth_cvar(units_wealth(profit, base, units), w0, a)
    return (; cvar, w0)
end

"""
    within_cvar(cvar, beta, w0)

Whether an exact `cvar` meets the cap `beta w0`, to the record's binding tolerance
(relative to the cap when it is above one), so a cap met exactly is never lost to rounding.
"""
within_cvar(cvar::Real, beta::Real, w0::Real) = cvar <= beta * w0 + BINDING_TOL * max(1.0, abs(beta * w0))

"""
    scale_to_cvar(profit, base_wealth, units, alpha, beta) -> Vector{Int}

The one owner of integer down-scaling to a CVaR target (ADR-0338): the units
`floor(s * units)`, one common scale `s` in [0, 1] for every contract, at the largest `s`
whose exact CVaR at `alpha` (`scenario_cvar`, `scenario_outcome`'s) is at most `beta w0`. The original
units are checked first; smaller scales are enumerated only when needed. Only the scales
where some contract's count changes (`j / units[a]`) are tried, from the largest down, in
exact rational arithmetic; `units` that already meet the target come back unchanged. It
scales and never re-optimises: a vector that is no common scale of `units` is never
returned, even when it would meet the target. `e_cvar_scaled` is the units of
`scenario_mean_wealth` solved at one beta, scaled here to a smaller one.

`bad_data` when the shapes disagree (as `scenario_outcome`) or when even zero units exceed
the target (a base wealth over the cap: nothing scales down to it); `bad_request` for an
alpha outside (0, 1) or a beta that is not finite and >= 0, or for a contract with more than
`MAX_SCALED_UNITS` units (the exact `Rational{Int}` scales would overflow or exhaust memory).

# Examples

    profit = [20.0 20.0 20.0 -40.0]                         # CVaR of k units: 40 k
    scale_to_cvar(profit, fill(1000.0, 4), [10], 0.75, 0.08)  # [2]
"""
function scale_to_cvar(profit::AbstractMatrix{<:Real}, base_wealth::AbstractVector{<:Real},
                       units::AbstractVector{<:Integer}, alpha::Real, beta::Real)
    b = checked_beta(beta)
    all(u -> u <= MAX_SCALED_UNITS, units) ||
        refuse("bad_request", "scale_to_cvar takes at most $(MAX_SCALED_UNITS) units per contract, got $(maximum(units))")
    # The first scale is always one: validate and test it before allocating all
    # smaller scales. Return a fresh Int vector, as the enumerated path does.
    x = Int[u for u in units]
    out = scenario_cvar(profit, base_wealth, x, alpha)
    within_cvar(out.cvar, b, out.w0) && return x
    scales = sort!(unique!(push!(Rational{Int}[j // u for u in units if u > 0 for j in 0:u], 1 // 1)); rev=true)
    for s in Iterators.drop(scales, 1)
        x = Int[fld(s.num * u, s.den) for u in units]
        out = scenario_cvar(profit, base_wealth, x, alpha)
        within_cvar(out.cvar, b, out.w0) && return x
    end
    over_cap(b, mean_base_wealth(Float64.(base_wealth)))
end

"""
    check_placebo(reference, profit, z; contracts) -> (; reference_gain, standard_error, gain)

The pricing-law placebo (ADR-0338): on equally weighted scenarios drawn from the law that
priced the contracts, a contract's expected gain per unit at its reference price with no
cost (a row of `reference`, contracts x scenarios) is zero up to sampling error, and its
expected gain at execution (the same row of `profit`) is not positive up to sampling error.
Returns each contract's mean reference gain, its standard error (sample sd / sqrt(n)) and its
mean execution gain. Refuses (`placebo_failed`, naming the first contract that breaks it) a
mean reference gain more than `z` standard errors from zero, or a mean execution gain more
than `z` of its own standard errors above zero (ADR-0338 amendment 1); both comparisons
allow the record's binding tolerance, relative to the row's largest magnitude. `contracts` names the rows (their positions by default).

`bad_data` when the shapes differ, a row has fewer than two scenarios, a value is not
finite or `contracts` has another length; `bad_request` for a `z` that is not finite and > 0.

# Examples

    check_placebo([1.0 -1.0 1.0 -1.0], [-0.5 -2.5 -0.5 -2.5], 3.0)   # passes: gains 0 and -1.5
"""
function check_placebo(reference::AbstractMatrix{<:Real}, profit::AbstractMatrix{<:Real}, z::Real;
                       contracts=string.(1:size(reference, 1)))
    (!(z isa Bool) && isfinite(z) && z > 0) || refuse("bad_request", "the placebo's standard errors must be finite and > 0, got $(z)")
    size(reference) == size(profit) ||
        refuse("bad_data", "the reference profit is $(size(reference)), the execution profit $(size(profit))")
    na, n = size(reference)
    n >= 2 || refuse("bad_data", "a placebo needs at least two scenarios, got $(n)")
    length(contracts) == na || refuse("bad_data", "$(length(contracts)) contract names for $(na) contracts")
    (all(isfinite, reference) && all(isfinite, profit)) || refuse("bad_data", "every placebo profit must be finite")
    ref, exe = Float64.(reference), Float64.(profit)
    mean_of(row) = sum(row) / n
    error_of(row, mean) = sqrt(sum(abs2, row .- mean) / (n - 1) / n)
    reference_gain = [mean_of(ref[c, :]) for c in 1:na]
    standard_error = [error_of(ref[c, :], reference_gain[c]) for c in 1:na]
    gain = [mean_of(exe[c, :]) for c in 1:na]
    slack(row) = BINDING_TOL * max(1.0, maximum(abs, row))
    for c in 1:na
        abs(reference_gain[c]) <= z * standard_error[c] + slack(ref[c, :]) ||
            refuse("placebo_failed", "contract $(contracts[c]) gains $(reference_gain[c]) per unit at its reference " *
                                     "price, more than $(z) standard errors ($(standard_error[c]) each) from zero")
        gain_error = error_of(exe[c, :], gain[c])
        gain[c] <= z * gain_error + slack(exe[c, :]) ||
            refuse("placebo_failed", "contract $(contracts[c]) gains $(gain[c]) per unit at execution, more than " *
                                     "$(z) standard errors ($(gain_error) each) above zero")
    end
    return (; reference_gain, standard_error, gain)
end

"""Refuse (`bad_data`): even zero units exceed the CVaR target `beta w0`."""
over_cap(beta, w0) = refuse("bad_data", "even zero units exceed the CVaR target beta w0 = $(beta * w0): " *
                                        "the base wealth alone is over the cap")

"""
    check_outcome(::ScenarioEnvelopeWealth, outcome, params)

Refuse (`solve_failed`) an exact outcome whose least scenario wealth is below the wealth
floor by more than the record's binding tolerance (relative to the floor when it is
above one). The floor row already forbids it; this catches a point the solver met only
to its own tolerance (an integer rounded to the next unit, say). `params` are the typed
params (`typed_params`); the method takes any type so that other params fail loudly here
instead of reaching the accepting default. The mean program has no floor and takes the
default.
"""
function check_outcome(::ScenarioEnvelopeWealth, outcome, params)
    wealth_floor = (params::ScenarioParams{EnvelopeRange}).objective.wealth_floor
    outcome.min_wealth >= wealth_floor - BINDING_TOL * max(1.0, abs(wealth_floor)) ||
        refuse("solve_failed", "the exact recompute leaves a scenario at wealth " *
                               "$(outcome.min_wealth), below the wealth floor $wealth_floor")
    return nothing
end
