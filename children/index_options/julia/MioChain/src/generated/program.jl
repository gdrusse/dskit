# Generated from declaration 'mio_chain' (sha256 590c673e2a61dd6e3438dbd246ee36c9bef1f037858ea25f21385e24f97511fb). Do not edit.
_flat(x::JuMP.ConstraintRef) = [x]
_flat(x) = vec(collect(x))

struct DeclaredMioChainMean <: DskitJuMP.Program end
DskitJuMP.program_name(::DeclaredMioChainMean) = "mio_chain_mean"
DskitJuMP.param_names(::DeclaredMioChainMean) = ("alpha", "beta")

DskitJuMP.schema(::DeclaredMioChainMean) = DskitJuMP.Schema(
    [DskitJuMP.FieldSpec("contracts", "string", ["contract"]),
     DskitJuMP.FieldSpec("profit", "float64", ["contract", "scenario"]),
     DskitJuMP.FieldSpec("base_wealth", "float64", ["scenario"]),
     DskitJuMP.FieldSpec("upper", "int64", ["contract"])],
    Pair{String,Union{Nothing,String}}["contract" => "contracts", "scenario" => nothing])
DskitJuMP.variable_groups(::DeclaredMioChainMean) = [DskitJuMP.GroupSpec("units", ["contract"], "integer")]

function DskitJuMP.typed_data(::DeclaredMioChainMean, cols::DskitJuMP.Columns)
    contracts = DskitJuMP.column(cols, "contracts", String).values
    profit = DskitJuMP.row_major_matrix(DskitJuMP.column(cols, "profit", Float64))
    base_wealth = DskitJuMP.column(cols, "base_wealth", Float64).values
    upper = DskitJuMP.column(cols, "upper", Int64).values
    all(x -> x >= 0, upper) || DskitJuMP.refuse("bad_data", "every upper must be in [0, inf]")
    n_contract = length(contracts)
    n_scenario = size(profit, 2)
    w0 = ((1 / n_scenario) * sum(base_wealth[s] for s in 1:n_scenario))
    all(x -> x > 0, w0) || DskitJuMP.refuse("bad_data", "every w0 must be in (0, inf]")
    return (; contracts, profit, base_wealth, upper, n_contract, n_scenario, w0)
end

function DskitJuMP.typed_params(p::DeclaredMioChainMean, raw::Dict{String,Any}, ::Vector{String})
    DskitJuMP.exact_params(p, raw)
    alpha = DskitJuMP.wire_number(raw["alpha"])
    let value = alpha
        (value !== nothing && isfinite(value) && value > 0 && value < 1) ||
            DskitJuMP.refuse("bad_request", "alpha must be a finite number in (0, 1), got " * repr(raw["alpha"]))
    end
    beta = DskitJuMP.wire_number(raw["beta"])
    let value = beta
        (value !== nothing && isfinite(value) && value >= 0) ||
            DskitJuMP.refuse("bad_request", "beta must be a finite number in [0, inf], got " * repr(raw["beta"]))
    end
    return (; alpha, beta)
end

function DskitJuMP.build!(model::JuMP.Model, ::DeclaredMioChainMean, setup::DskitJuMP.Setup)
    d, q = setup.data, setup.params
    units = JuMP.@variable(model, [c = 1:d.n_contract], integer = true, lower_bound = 0, upper_bound = d.upper[c])
    wealth = JuMP.@variable(model, [s = 1:d.n_scenario])
    eta = JuMP.@variable(model)
    excess = JuMP.@variable(model, [s = 1:d.n_scenario], lower_bound = 0)
    wealth_balance = JuMP.@constraint(model, [s = 1:d.n_scenario], wealth[s] == (d.base_wealth[s] + sum((d.profit[c, s] * units[c]) for c in 1:d.n_contract)))
    tail = JuMP.@constraint(model, [s = 1:d.n_scenario], excess[s] >= ((d.w0 - wealth[s]) - eta))
    cvar = JuMP.@constraint(model, (eta + ((1 / ((1 - q.alpha) * d.n_scenario)) * sum(excess[s] for s in 1:d.n_scenario))) <= (q.beta * d.w0))
    JuMP.@objective(model, Max, (((1 / d.n_scenario) * sum(wealth[s] for s in 1:d.n_scenario)) - d.w0))
    return (; units, wealth, eta, excess, wealth_balance, tail, cvar)
end

DskitJuMP.variables(::DeclaredMioChainMean, state) = Any[state.units]
function DskitJuMP.solution(::DeclaredMioChainMean, state, ::DskitJuMP.Setup, at)
    at === nothing && return Dict{String,Any}("units" => nothing)
    return Dict{String,Any}("units" => Int[Int(at(v)) for v in state.units])
end
DskitJuMP.constraint_groups(::DeclaredMioChainMean, state, ::DskitJuMP.Setup) = Pair{String,Vector}["cvar" => _flat(state.cvar)]

struct DeclaredMioChainEnvelope <: DskitJuMP.Program end
DskitJuMP.program_name(::DeclaredMioChainEnvelope) = "mio_chain_envelope"
DskitJuMP.param_names(::DeclaredMioChainEnvelope) = ("alpha", "beta", "wealth_floor", "utility_cap")

DskitJuMP.schema(::DeclaredMioChainEnvelope) = DskitJuMP.Schema(
    [DskitJuMP.FieldSpec("contracts", "string", ["contract"]),
     DskitJuMP.FieldSpec("profit", "float64", ["contract", "scenario"]),
     DskitJuMP.FieldSpec("base_wealth", "float64", ["scenario"]),
     DskitJuMP.FieldSpec("upper", "int64", ["contract"]),
     DskitJuMP.FieldSpec("tangent_intercept", "float64", ["knot"]),
     DskitJuMP.FieldSpec("tangent_slope", "float64", ["knot"])],
    Pair{String,Union{Nothing,String}}["contract" => "contracts", "scenario" => nothing, "knot" => nothing])
DskitJuMP.variable_groups(::DeclaredMioChainEnvelope) = [DskitJuMP.GroupSpec("units", ["contract"], "integer")]

function DskitJuMP.typed_data(::DeclaredMioChainEnvelope, cols::DskitJuMP.Columns)
    contracts = DskitJuMP.column(cols, "contracts", String).values
    profit = DskitJuMP.row_major_matrix(DskitJuMP.column(cols, "profit", Float64))
    base_wealth = DskitJuMP.column(cols, "base_wealth", Float64).values
    upper = DskitJuMP.column(cols, "upper", Int64).values
    all(x -> x >= 0, upper) || DskitJuMP.refuse("bad_data", "every upper must be in [0, inf]")
    tangent_intercept = DskitJuMP.column(cols, "tangent_intercept", Float64).values
    tangent_slope = DskitJuMP.column(cols, "tangent_slope", Float64).values
    all(x -> x > 0, tangent_slope) || DskitJuMP.refuse("bad_data", "every tangent_slope must be in (0, inf]")
    n_contract = length(contracts)
    n_scenario = size(profit, 2)
    n_knot = length(tangent_intercept)
    w0 = ((1 / n_scenario) * sum(base_wealth[s] for s in 1:n_scenario))
    all(x -> x > 0, w0) || DskitJuMP.refuse("bad_data", "every w0 must be in (0, inf]")
    return (; contracts, profit, base_wealth, upper, tangent_intercept, tangent_slope, n_contract, n_scenario, n_knot, w0)
end

function DskitJuMP.typed_params(p::DeclaredMioChainEnvelope, raw::Dict{String,Any}, ::Vector{String})
    DskitJuMP.exact_params(p, raw)
    alpha = DskitJuMP.wire_number(raw["alpha"])
    let value = alpha
        (value !== nothing && isfinite(value) && value > 0 && value < 1) ||
            DskitJuMP.refuse("bad_request", "alpha must be a finite number in (0, 1), got " * repr(raw["alpha"]))
    end
    beta = DskitJuMP.wire_number(raw["beta"])
    let value = beta
        (value !== nothing && isfinite(value) && value >= 0) ||
            DskitJuMP.refuse("bad_request", "beta must be a finite number in [0, inf], got " * repr(raw["beta"]))
    end
    wealth_floor = DskitJuMP.wire_number(raw["wealth_floor"])
    let value = wealth_floor
        (value !== nothing && isfinite(value) && value > 0) ||
            DskitJuMP.refuse("bad_request", "wealth_floor must be a finite number in (0, inf], got " * repr(raw["wealth_floor"]))
    end
    utility_cap = DskitJuMP.wire_number(raw["utility_cap"])
    let value = utility_cap
        (value !== nothing && isfinite(value)) ||
            DskitJuMP.refuse("bad_request", "utility_cap must be a finite number in [-inf, inf], got " * repr(raw["utility_cap"]))
    end
    return (; alpha, beta, wealth_floor, utility_cap)
end

function DskitJuMP.build!(model::JuMP.Model, ::DeclaredMioChainEnvelope, setup::DskitJuMP.Setup)
    d, q = setup.data, setup.params
    units = JuMP.@variable(model, [c = 1:d.n_contract], integer = true, lower_bound = 0, upper_bound = d.upper[c])
    wealth = JuMP.@variable(model, [s = 1:d.n_scenario])
    eta = JuMP.@variable(model)
    excess = JuMP.@variable(model, [s = 1:d.n_scenario], lower_bound = 0)
    utility = JuMP.@variable(model, [s = 1:d.n_scenario])
    wealth_balance = JuMP.@constraint(model, [s = 1:d.n_scenario], wealth[s] == (d.base_wealth[s] + sum((d.profit[c, s] * units[c]) for c in 1:d.n_contract)))
    tail = JuMP.@constraint(model, [s = 1:d.n_scenario], excess[s] >= ((d.w0 - wealth[s]) - eta))
    cvar = JuMP.@constraint(model, (eta + ((1 / ((1 - q.alpha) * d.n_scenario)) * sum(excess[s] for s in 1:d.n_scenario))) <= (q.beta * d.w0))
    envelope = JuMP.@constraint(model, [s = 1:d.n_scenario, r = 1:d.n_knot], utility[s] <= (d.tangent_intercept[r] + (d.tangent_slope[r] * wealth[s])))
    floor = JuMP.@constraint(model, [s = 1:d.n_scenario], wealth[s] >= q.wealth_floor)
    cap = JuMP.@constraint(model, [s = 1:d.n_scenario], utility[s] <= q.utility_cap)
    JuMP.@objective(model, Max, ((1 / d.n_scenario) * sum(utility[s] for s in 1:d.n_scenario)))
    return (; units, wealth, eta, excess, utility, wealth_balance, tail, cvar, envelope, floor, cap)
end

DskitJuMP.variables(::DeclaredMioChainEnvelope, state) = Any[state.units]
function DskitJuMP.solution(::DeclaredMioChainEnvelope, state, ::DskitJuMP.Setup, at)
    at === nothing && return Dict{String,Any}("units" => nothing)
    return Dict{String,Any}("units" => Int[Int(at(v)) for v in state.units])
end
DskitJuMP.constraint_groups(::DeclaredMioChainEnvelope, state, ::DskitJuMP.Setup) = Pair{String,Vector}["cvar" => _flat(state.cvar), "envelope" => _flat(state.envelope), "floor" => _flat(state.floor), "cap" => _flat(state.cap)]

function DskitJuMP.check_outcome(::DeclaredMioChainEnvelope, outcome, params)
    (outcome.min_wealth >= params.wealth_floor - 1e-09 * max(1.0, abs(params.wealth_floor))) ||
        DskitJuMP.refuse("solve_failed", "guard floor_held failed: The exact least scenario wealth is not below the floor.")
    return nothing
end

function register_declared_programs!()
    DskitJuMP.register_program!(DeclaredMioChainMean())
    DskitJuMP.register_program!(DeclaredMioChainEnvelope())
    return nothing
end
