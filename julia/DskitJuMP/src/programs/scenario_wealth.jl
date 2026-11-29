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
# The two programs differ only in `add_objective!`; nothing branches on kind.
#
#   scenario_mean_wealth      maximise (1/N) sum_w wealth[w] - w0
#   scenario_envelope_wealth  maximise (1/N) sum_w u[w] with u[w] free and the tangent rows
#                             u[w] - slope[r] wealth[w] <= intercept[r]  for every w, r
#
# The tangents arrive as data in wealth units (Python builds them from ln(W / w0) with
# the toolkit's tangent envelope), so this program never evaluates a logarithm and a
# point outside the tangents' range is the caller's to refuse. The solution is the units
# per contract only: eta and excess are not unique at an optimum (any eta between the
# tail quantiles is tight), and HiGHS gives no duals on a MILP, so neither is reported;
# the record's `cvar` row carries the cap's slack. No update! hook: a change rebuilds.

"""The two scenario wealth programs (see the file header); concrete subtypes add an objective."""
abstract type ScenarioWealth <: Program end

"""`scenario_mean_wealth`: expected wealth gain under the CVaR cap (ADR-0333 objective E)."""
struct ScenarioMeanWealth <: ScenarioWealth end

"""`scenario_envelope_wealth`: the mean of a tangent envelope of log wealth (objective K)."""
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

"""The params every scenario wealth program takes, exactly."""
const SCENARIO_PARAMS = ("alpha", "beta")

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
    ScenarioParams(alpha, beta)

The typed params: the CVaR tail level and the allowed tail loss as a fraction of w0.
"""
struct ScenarioParams
    alpha::Float64
    beta::Float64
end

"""
    ScenarioState(units, wealth, eta, excess, tail, cvar, objective_rows)

The live model's references; `objective_rows` holds the envelope's tangent rows (empty
for the mean program).
"""
struct ScenarioState
    units::Vector{VariableRef}
    wealth::Vector{VariableRef}
    eta::VariableRef
    excess::Vector{VariableRef}
    tail::Vector{LessRef}
    cvar::Vector{LessRef}
    objective_rows::Vector{LessRef}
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

"""
    add_objective!(model, p, setup, wealth)

Set program `p`'s objective over the scenario `wealth` variables; return its extra rows
(`LessRef[]` when it adds none).
"""
function add_objective! end

function add_objective!(model::Model, ::ScenarioMeanWealth, setup::Setup, wealth::Vector{VariableRef})
    d = setup.data
    mean = AffExpr(-d.w0)
    for v in wealth
        add_to_expression!(mean, 1.0 / length(wealth), v)
    end
    @objective(model, Max, mean)
    return LessRef[]
end

function add_objective!(model::Model, ::ScenarioEnvelopeWealth, setup::Setup, wealth::Vector{VariableRef})
    t = setup.data.objective
    n = length(wealth)
    u = @variable(model, [1:n])
    rows = Vector{LessRef}(undef, n * length(t.slope))
    k = 0
    for w in 1:n, r in eachindex(t.slope)
        rows[k += 1] = @constraint(model, u[w] - t.slope[r] * wealth[w] <= t.intercept[r])
    end
    objective = AffExpr(0.0)
    for v in u
        add_to_expression!(objective, 1.0 / n, v)
    end
    @objective(model, Max, objective)
    return rows
end

"""The concrete program's own record rows, after the shared `cvar` row."""
objective_groups(::ScenarioMeanWealth, ::ScenarioState) = Pair{String,Vector{LessRef}}[]
objective_groups(::ScenarioEnvelopeWealth, state::ScenarioState) =
    Pair{String,Vector{LessRef}}["envelope" => state.objective_rows]

# --- the shared lifecycle -------------------------------------------------------------

function typed_data(p::ScenarioWealth, cols::Columns)
    profit = row_major_matrix(column(cols, "profit", Float64))
    base = column(cols, "base_wealth", Float64).values
    upper = column(cols, "upper", Int64).values
    isempty(base) && refuse("bad_data", "at least one scenario is required")
    all(q -> q >= 0, upper) || refuse("bad_data", "every upper (displayed size) must be >= 0")
    w0 = sum(base) / length(base)
    (isfinite(w0) && w0 > 0) ||
        refuse("bad_data", "the mean base wealth w0 must be finite and > 0, got $w0")
    return ScenarioData(column(cols, "contracts", String).values, profit, base, upper, w0,
                        objective_data(p, cols))
end

"""A wire number as a `Float64`, or `nothing` when it is not one (a bool is not a number)."""
param_number(v) = v isa Float64 ? v : (v isa Int ? Float64(v) : nothing)

function typed_params(p::ScenarioWealth, raw::Dict{String,Any}, ::Vector{String})
    sort!(collect(keys(raw))) == sort!(collect(SCENARIO_PARAMS)) ||
        refuse("bad_request", "$(program_name(p)) params are exactly {alpha, beta}")
    alpha, beta = param_number(raw["alpha"]), param_number(raw["beta"])
    (alpha !== nothing && 0 < alpha < 1) ||
        refuse("bad_request", "alpha must be a number in (0, 1), got $(repr(raw["alpha"]))")
    (beta !== nothing && isfinite(beta) && beta >= 0) ||
        refuse("bad_request", "beta must be a finite number >= 0, got $(repr(raw["beta"]))")
    return ScenarioParams(alpha, beta)
end

function build!(model::Model, p::ScenarioWealth, setup::Setup{<:ScenarioData,ScenarioParams})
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

function constraint_groups(p::ScenarioWealth, state::ScenarioState, ::Setup)
    return Pair{String,Vector{LessRef}}["cvar" => state.cvar, objective_groups(p, state)...]
end

function solution(::ScenarioWealth, state::ScenarioState, ::Setup, at)
    at === nothing && return Dict{String,Any}("units" => nothing)
    return Dict{String,Any}("units" => Int[Int(at(x)) for x in state.units])
end
