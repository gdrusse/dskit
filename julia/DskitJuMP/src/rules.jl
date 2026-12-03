# The fixed-rule arms of the optimizer ablation (ADR-0338 decision item 1): ways to size
# integer units of contracts against the same contracts x scenarios profit matrix as the
# scenario wealth programs (programs/scenario_wealth.jl), without a solver. They sit
# beside `ScenarioWealth` so that an ablation scores every arm, program or rule, by the
# one exact recompute `scenario_outcome` at the same alpha, beta and base wealth.
#
#   cash         zero units: the reference every arm is measured from.
#   equal_risk   one unit per admissible contract (displayed size >= 1), times the least
#                admissible displayed size, then down-scaled by `scale_to_cvar` until the
#                exact CVaR meets beta w0: the same count on every admissible contract.
#   greedy       from zero, add the unit with the best expected gain per unit of added
#                exact CVaR, among the units that gain more than nothing and keep CVaR
#                <= beta w0 (a unit that does not raise CVaR ranks first; ties go to the
#                larger gain, then the lowest index), until none fits.
#
# A rule is a singleton subtype of `ScenarioRule`: it names itself (`rule_name`), lists
# its params (`param_names`, checked by `exact_params`) and supplies `choose_units`;
# `rule_units` validates once and dispatches. Nothing branches on a rule's name. The
# integer down-scaling to a CVaR target has one owner, `scale_to_cvar`, beside
# `scenario_outcome`.

"""
    ScenarioRule

The abstract type of a fixed sizing rule on a scenario profit matrix (see the file
header). A concrete rule `R <: ScenarioRule` supplies `rule_name(r)`, `param_names(r)`
(a tuple of strings) and `choose_units(r, profit, base_wealth, upper, params)`; a rule
that reads no param also adds `rule_params(r, raw)` returning `nothing` (the default
reads the CVaR target, alpha and beta, into a `ScenarioParams`).

# Examples

    rule_units(GreedyRule(), [20.0 20.0 20.0 -40.0], fill(1000.0, 4), [10],
               Dict{String,Any}("alpha" => 0.75, "beta" => 0.08))  # [2]
"""
abstract type ScenarioRule end

"""`cash`: zero units of every contract.

# Examples

    rule_units(CashRule(), [5.0 5.0], [1000.0, 1000.0], [3], Dict{String,Any}())  # [0]
"""
struct CashRule <: ScenarioRule end

"""`equal_risk`: the same unit count on every admissible contract, scaled to the CVaR target.

# Examples

    rule_units(EqualRiskRule(), [20.0 20.0 20.0 -40.0; 10.0 -10.0 10.0 -10.0], fill(1000.0, 4),
               [10, 5], Dict{String,Any}("alpha" => 0.75, "beta" => 0.12))  # [2, 2]
"""
struct EqualRiskRule <: ScenarioRule end

"""`greedy`: add the unit with the best expected gain per unit of CVaR until the cap binds.

# Examples

    rule_units(GreedyRule(), [20.0 20.0 20.0 -40.0; 30.0 -10.0 30.0 -10.0], fill(1000.0, 4),
               [10, 5], Dict{String,Any}("alpha" => 0.75, "beta" => 0.1))  # [1, 5]
"""
struct GreedyRule <: ScenarioRule end

rule_name(::CashRule) = "cash"
rule_name(::EqualRiskRule) = "equal_risk"
rule_name(::GreedyRule) = "greedy"

param_names(::CashRule) = ()
param_names(::EqualRiskRule) = CVAR_PARAMS
param_names(::GreedyRule) = CVAR_PARAMS

params_owner(r::ScenarioRule) = rule_name(r)

"""Every rule, one instance each: `scenario_rule` looks names up here."""
const SCENARIO_RULES = (CashRule(), EqualRiskRule(), GreedyRule())

"""
    scenario_rule(name) -> ScenarioRule

The rule whose `rule_name` is `name`; `bad_request` naming the known rules if none is.
"""
function scenario_rule(name::AbstractString)
    for r in SCENARIO_RULES
        rule_name(r) == name && return r
    end
    refuse("bad_request", "unknown rule $(repr(name)); the rules are $(collect(rule_name.(SCENARIO_RULES)))")
end

"""
    rule_params(r, raw)

Rule `r`'s typed params from `raw` (already exact): by default the CVaR target as a
`ScenarioParams` with no objective params; `nothing` for a rule that reads none.
"""
rule_params(::ScenarioRule, raw::Dict{String,Any}) =
    ScenarioParams(checked_alpha(raw["alpha"]), checked_beta(raw["beta"]), nothing)
rule_params(::CashRule, ::Dict{String,Any}) = nothing

"""
    choose_units(r, profit, base_wealth, upper, params) -> Vector{Int}

Rule `r`'s units on data and params `rule_units` has already checked.
"""
function choose_units end

choose_units(::CashRule, profit, base_wealth, upper, ::Nothing) = zeros(Int, size(profit, 1))

function choose_units(::EqualRiskRule, profit, base_wealth, upper, q::ScenarioParams)
    admissible = upper .>= 1
    start = any(admissible) ? minimum(upper[admissible]) .* admissible : zeros(Int, length(upper))
    return scale_to_cvar(profit, base_wealth, start, q.alpha, q.beta)
end

# A loose bound for every candidate dot product and CVaR intermediate.
# The factor 64 covers dot/sum rounding (n*eps < 1/4), base/loss subtraction,
# tail excess and division by 1-alpha. Unsupported or extreme inputs keep
# the original evaluation path, including its nonfinite-wealth refusals.
function _finite_greedy_candidates(profit, base, upper, alpha)
    eltype(profit) === Float64 || return false
    n = max(length(upper), length(base))
    n * eps(Float64) < 0.25 || return false
    magnitude = maximum(abs, base; init=0.0) +
                length(upper) * Float64(maximum(upper; init=0)) *
                maximum(abs, profit; init=0.0)
    return isfinite(magnitude) && magnitude < floatmax(Float64) * (1-alpha) / 64
end

function choose_units(::GreedyRule, profit, base_wealth, upper, q::ScenarioParams)
    x = zeros(Int, length(upper))
    # `scenario_outcome`'s checks and its CVaR, step for step, without the logs a candidate
    # never reads: each cvar equals `scenario_outcome(profit, base_wealth, x, q.alpha).cvar` bit for bit.
    alpha, base, w0 = scenario_inputs(profit, base_wealth, x, q.alpha)
    cvar_of(units) = first(wealth_cvar(units_wealth(profit, base, units), w0, alpha))
    current = cvar_of(x)
    within_cvar(current, q.beta, w0) || over_cap(q.beta, w0)
    gains = vec(sum(profit; dims=2)) ./ size(profit, 2)  # the exact expected gain of one unit
    finite_candidates = _finite_greedy_candidates(profit, base, upper, alpha)
    while true
        best, best_key, best_cvar = 0, (-Inf, -Inf), current
        for a in eachindex(x)
            (x[a] < upper[a] && gains[a] > 0) || continue
            # Every possible key is <= (Inf, gain); strict ties retain the
            # earlier incumbent. Skip only when arithmetic cannot refuse.
            finite_candidates && (Inf, gains[a]) <= best_key && continue
            x[a] += 1
            cvar = cvar_of(x)
            x[a] -= 1
            within_cvar(cvar, q.beta, w0) || continue
            risk = cvar - current
            key = (risk <= 0 ? Inf : gains[a] / risk, gains[a])
            key > best_key && ((best, best_key, best_cvar) = (a, key, cvar))  # strict: a tie keeps the lower a
        end
        best == 0 && return x
        x[best] += 1
        current = best_cvar
    end
end

"""
    rule_units(r, profit, base_wealth, upper, params) -> Vector{Int}

The units rule `r` holds of each contract: `profit` is contracts x scenarios, as for
`scenario_outcome`; `base_wealth` one value per scenario; `upper` the displayed size of
each contract (integers >= 0); `params` exactly `param_names(r)`. Every rule's units lie
in 0:upper, and every rule with a CVaR target meets beta w0 on the exact recompute.

`bad_request` for params that are not exactly the rule's or are out of range; `bad_data`
when the shapes disagree, a size is negative, w0 is not finite and > 0, or (for a rule
with a CVaR target) even zero units exceed it.
"""
function rule_units(r::ScenarioRule, profit::AbstractMatrix{<:Real}, base_wealth::AbstractVector{<:Real},
                    upper::AbstractVector{<:Integer}, params::Dict{String,Any})
    q = rule_params(r, exact_params(r, params))
    na, n = size(profit)
    length(base_wealth) == n ||
        refuse("bad_data", "base_wealth has $(length(base_wealth)) scenarios, profit has $n")
    length(upper) == na || refuse("bad_data", "upper has $(length(upper)) contracts, profit has $na")
    all(u -> u >= 0, upper) || refuse("bad_data", "every upper (displayed size) must be >= 0")
    mean_base_wealth(Float64.(base_wealth))
    return choose_units(r, profit, base_wealth, Int.(upper), q)
end
