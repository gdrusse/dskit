# ADR-0338 decision item 1: the fixed-rule arms (`ScenarioRule`) and `scale_to_cvar`, the
# one owner of integer down-scaling to a CVaR target. Included by runtests.jl, whose
# helpers (`W0`, `profit_matrix`, `refusal`, `scenario_data`, `native_data`,
# `scenario_params`, `MEAN`) it uses.
#
# Every case below has four equally weighted scenarios, constant base wealth w0 = 1000
# and alpha = 0.75, so the CVaR of the losses w0 - W is exactly the worst scenario's loss
# (eta is the third smallest loss and the tail holds one scenario of weight 1/4): every
# expected value is a hand sum.

"""Rule params: alpha 0.75 unless given, and beta."""
rule_params(; alpha=0.75, beta) = Dict{String,Any}("alpha" => alpha, "beta" => beta)

"""The units of `rule` on profit rows `rows` at base wealth w0 = 1000 in every scenario."""
rule_on(rule, rows, upper, params) = D.rule_units(rule, profit_matrix(rows), fill(W0, 4), upper, params)

@testset "ADR-0338 scale_to_cvar: the largest common scale whose exact CVaR meets beta w0" begin
    one = [[20.0, 20.0, 20.0, -40.0]]  # CVaR of k units = 40 k
    @test D.scale_to_cvar(profit_matrix(one), fill(W0, 4), [10], 0.75, 0.08) == [2]  # 80 <= 80
    @test D.scale_to_cvar(profit_matrix(one), fill(W0, 4), [10], 0.75, 0.079) == [1]
    @test D.scale_to_cvar(profit_matrix(one), fill(W0, 4), [1], 0.75, 0.08) == [1]   # met: unchanged
    @test D.scale_to_cvar(profit_matrix(one), fill(W0, 4), [10], 0.75, 0.0) == [0]   # cash meets 0
    @test D.scale_to_cvar(profit_matrix(one), fill(W0, 4), [0], 0.75, 0.08) == [0]
    # Two contracts: k(s) = (floor 10 s, floor 5 s), CVaR 40 k1 + 10 k2. At s = 1/5 it is
    # (2, 1) with 90 > 80, so the answer is s = 1/10, (1, 0): a common scale, never a
    # re-optimisation ((2, 0) also meets 80 but is no scale of (10, 5)).
    two = [[20.0, 20.0, 20.0, -40.0], [10.0, -10.0, 10.0, -10.0]]
    @test D.scale_to_cvar(profit_matrix(two), fill(W0, 4), [10, 5], 0.75, 0.08) == [1, 0]
    @test D.scale_to_cvar(profit_matrix(two), fill(W0, 4), [10, 5], 0.75, 0.09) == [2, 1]
    # The scaled units' exact outcome meets the target, recomputed by scenario_outcome.
    x = D.scale_to_cvar(profit_matrix(two), fill(W0, 4), [10, 5], 0.75, 0.09)
    @test D.scenario_outcome(profit_matrix(two), fill(W0, 4), x, 0.75).cvar ≈ 90.0 atol = 1e-9
end

@testset "ADR-0338 e_cvar_scaled: e_cvar solved at beta, then scaled to a smaller beta" begin
    data = native_data(scenario_data([[20.0, 20.0, 20.0, -40.0]]))
    at_one = D.solve_program(MEAN, data, scenario_params(MEAN; beta=1.0)).solution["units"]
    @test at_one == [10]
    @test D.scale_to_cvar(data["profit"], data["base_wealth"], at_one, 0.75, 0.08) == [2]
end

@testset "ADR-0338 scale_to_cvar refusals" begin
    pm = profit_matrix([[10.0, 10.0, 10.0, -10.0]])
    # A held book over the cap: even zero units exceed beta w0 (CVaR 300 > 90), so no
    # down-scaling meets it.
    err = refusal(() -> D.scale_to_cvar(pm, [1000.0, 1000.0, 1000.0, 600.0], [5], 0.75, 0.1))
    @test err isa D.Refusal && err.kind == "bad_data"
    for (f, want) in ((() -> D.scale_to_cvar(pm, fill(W0, 3), [5], 0.75, 0.1), "bad_data"),
                      (() -> D.scale_to_cvar(pm, fill(W0, 4), [5, 1], 0.75, 0.1), "bad_data"),
                      (() -> D.scale_to_cvar(pm, fill(W0, 4), [-1], 0.75, 0.1), "bad_data"),
                      (() -> D.scale_to_cvar(pm, fill(W0, 4), [5], 1.0, 0.1), "bad_request"),
                      (() -> D.scale_to_cvar(pm, fill(W0, 4), [5], 0.75, -0.1), "bad_request"),
                      (() -> D.scale_to_cvar(pm, fill(W0, 4), [5], 0.75, Inf), "bad_request"))
        err = refusal(f)
        @test err isa D.Refusal && err.kind == want
    end
end

@testset "ADR-0338 rules: names, params tuples and lookup" begin
    rules = (D.CashRule(), D.EqualRiskRule(), D.GreedyRule())
    @test D.rule_name.(rules) == ("cash", "equal_risk", "greedy")
    @test D.param_names(D.CashRule()) == ()
    @test D.param_names(D.EqualRiskRule()) == ("alpha", "beta")
    @test D.param_names(D.GreedyRule()) == ("alpha", "beta")
    @test all(r -> D.scenario_rule(D.rule_name(r)) === r, rules)
    err = refusal(() -> D.scenario_rule("nominal"))
    @test err isa D.Refusal && err.kind == "bad_request" && occursin("nominal", err.message)
end

@testset "ADR-0338 CashRule: zero units, whatever the data" begin
    rows = [[20.0, 20.0, 20.0, -40.0], [5.0, 5.0, 5.0, 5.0]]
    @test rule_on(D.CashRule(), rows, [10, 3], Dict{String,Any}()) == [0, 0]
end

@testset "ADR-0338 EqualRiskRule: one unit per admissible contract, then scaled" begin
    rows = [[20.0, 20.0, 20.0, -40.0], [10.0, -10.0, 10.0, -10.0]]
    # Admissible: upper >= 1. Start at min upper = 5 on each, k(s) = (5 s, 5 s), CVaR 50 j:
    # j = 2 gives 100 <= 120, j = 3 gives 150.
    @test rule_on(D.EqualRiskRule(), rows, [10, 5], rule_params(beta=0.12)) == [2, 2]
    # A contract displayed at size 0 is not admissible: start (10, 0), CVaR 40 k <= 80.
    @test rule_on(D.EqualRiskRule(), rows, [10, 0], rule_params(beta=0.08)) == [2, 0]
    @test rule_on(D.EqualRiskRule(), rows, [0, 0], rule_params(beta=0.08)) == [0, 0]
    # A generous cap: every admissible contract at the least displayed size.
    @test rule_on(D.EqualRiskRule(), rows, [10, 5], rule_params(beta=1.0)) == [5, 5]
end

@testset "ADR-0338 GreedyRule: best expected gain per unit of CVaR until the cap binds" begin
    # c1 gains 5 a unit for 40 of CVaR; c2 gains 10 for 10 (CVaR 40 k1 + 10 k2). Greedy
    # fills c2 to its size 5 (CVaR 50), then c1 once (90 <= 100); a second c1 is 130.
    rows = [[20.0, 20.0, 20.0, -40.0], [30.0, -10.0, 30.0, -10.0]]
    @test rule_on(D.GreedyRule(), rows, [10, 5], rule_params(beta=0.1)) == [1, 5]
    # A sure gain lowers CVaR (-5 a unit): taken first, to its size 3 (CVaR -15); then c1
    # at 40 a unit: 25, 65, and 105 > 80 stops it.
    rows = [[20.0, 20.0, 20.0, -40.0], [5.0, 5.0, 5.0, 5.0]]
    @test rule_on(D.GreedyRule(), rows, [10, 3], rule_params(beta=0.08)) == [2, 3]
    # A unit with no positive expected gain is never added, whatever the cap.
    @test rule_on(D.GreedyRule(), [[-1.0, -1.0, -1.0, -1.0], [10.0, -10.0, 10.0, -10.0]],
                  [10, 10], rule_params(beta=1.0)) == [0, 0]
    # Ties go to the lowest index: two identical contracts, the first fills first.
    same = [[20.0, 20.0, 20.0, -40.0], [20.0, 20.0, 20.0, -40.0]]
    @test rule_on(D.GreedyRule(), same, [10, 10], rule_params(beta=0.08)) == [2, 0]
    # beta 0 with constant base wealth: only a unit that does not raise CVaR fits.
    @test rule_on(D.GreedyRule(), rows, [10, 3], rule_params(beta=0.0)) == [0, 3]
end

@testset "ADR-0338 rule refusals" begin
    rows = [[20.0, 20.0, 20.0, -40.0]]
    for rule in (D.EqualRiskRule(), D.GreedyRule())
        for (p, want) in ((rule_params(alpha=1.0, beta=0.1), "bad_request"),
                          (rule_params(beta=-0.1), "bad_request"),
                          (Dict{String,Any}("alpha" => 0.75), "bad_request"),
                          (merge(rule_params(beta=0.1), Dict{String,Any}("w0" => 1.0)), "bad_request"))
            err = refusal(() -> rule_on(rule, rows, [10], p))
            @test err isa D.Refusal && err.kind == want
        end
        # A held book over the cap: no unit count meets it, not even zero.
        err = refusal(() -> D.rule_units(rule, profit_matrix([[10.0, 10.0, 10.0, -10.0]]),
                                         [1000.0, 1000.0, 1000.0, 600.0], [5], rule_params(beta=0.1)))
        @test err isa D.Refusal && err.kind == "bad_data"
    end
    err = refusal(() -> rule_on(D.CashRule(), rows, [10], rule_params(beta=0.1)))
    @test err isa D.Refusal && err.kind == "bad_request" && occursin("extra [\"alpha\", \"beta\"]", err.message)
    @test occursin("exactly String[]", err.message) && !occursin("Union", err.message)  # ADR-0338 C2N1
    big = refusal(() -> D.scale_to_cvar(profit_matrix([[1.0, 1.0, 1.0, -1.0]]), fill(1000.0, 4), [D.MAX_SCALED_UNITS + 1], 0.75, 0.1))
    @test big isa D.Refusal && big.kind == "bad_request"  # ADR-0338 C2N3
    for rule in (D.CashRule(), D.EqualRiskRule(), D.GreedyRule())
        p = Dict{String,Any}(n => n == "alpha" ? 0.75 : 0.1 for n in D.param_names(rule))
        for (upper, base) in (([10, 1], fill(W0, 4)), ([-1], fill(W0, 4)), ([10], fill(W0, 3)),
                              ([10], fill(0.0, 4)))
            err = refusal(() -> D.rule_units(rule, profit_matrix(rows), base, upper, p))
            @test err isa D.Refusal && err.kind == "bad_data"
        end
    end
end

@testset "ADR-0338 rules: every CVaR rule stays in 0:upper and meets beta w0 on random shapes" begin
    # A fixed linear congruential stream, so the cases are the same on every run.
    state = UInt64(20261201)
    draw() = (state = state * 6364136223846793005 + 1442695040888963407; Float64(state >> 11) / 2.0^53)
    for case in 1:200, rule in (D.EqualRiskRule(), D.GreedyRule())
        na, n = 1 + floor(Int, 6draw()), 2 + floor(Int, 11draw())
        profit = [round(60 * (draw() - 0.45); digits=1) for _ in 1:na, _ in 1:n]
        base = [W0 + round(100 * (draw() - 0.5); digits=1) for _ in 1:n]  # a held-book offset
        upper = [floor(Int, 8draw()) for _ in 1:na]
        if case % 5 == 0  # ties: identical contracts
            profit[:, :] .= profit[1:1, :]
            upper .= upper[1]
        end
        alpha, beta = 0.5 + 0.45draw(), 0.2draw()
        params = Dict{String,Any}("alpha" => alpha, "beta" => beta)
        zero_out = D.scenario_outcome(profit, base, zeros(Int, na), alpha)
        D.within_cvar(zero_out.cvar, beta, zero_out.w0) || continue  # cash already over the cap: bad_data, tested above
        units = D.rule_units(rule, profit, base, upper, params)
        out = D.scenario_outcome(profit, base, units, alpha)
        @test all(0 .<= units .<= upper)
        @test D.within_cvar(out.cvar, beta, out.w0)
    end
end

"""
The greedy rule as first written, each candidate scored by a full `scenario_outcome`: the
reference the CVaR-only `choose_units(::GreedyRule, ...)` must match unit for unit.
"""
function greedy_by_outcome(profit, base, upper, alpha, beta)
    x = zeros(Int, length(upper))
    current = D.scenario_outcome(profit, base, x, alpha)
    gains = vec(sum(profit; dims=2)) ./ size(profit, 2)
    while true
        best, best_key, best_out = 0, (-Inf, -Inf), current
        for a in eachindex(x)
            (x[a] < upper[a] && gains[a] > 0) || continue
            x[a] += 1
            out = D.scenario_outcome(profit, base, x, alpha)
            x[a] -= 1
            D.within_cvar(out.cvar, beta, out.w0) || continue
            risk = out.cvar - current.cvar
            key = (risk <= 0 ? Inf : gains[a] / risk, gains[a])
            key > best_key && ((best, best_key, best_out) = (a, key, out))
        end
        best == 0 && return x
        x[best] += 1
        current = best_out
    end
end

"""`scale_to_cvar` as first written, each scale tested by a full `scenario_outcome`."""
function scaled_by_outcome(profit, base, units, alpha, beta)
    scales = sort!(unique!(push!(Rational{Int}[j // u for u in units if u > 0 for j in 0:u], 1 // 1)); rev=true)
    for s in scales
        x = Int[fld(s.num * u, s.den) for u in units]
        out = D.scenario_outcome(profit, base, x, alpha)
        D.within_cvar(out.cvar, beta, out.w0) && return x
    end
    return nothing
end

@testset "the CVaR-only path equals scenario_outcome bit for bit (greedy, scale_to_cvar)" begin
    # A fixed linear congruential stream, so the cases are the same on every run; unrounded
    # profits and base wealth, so the products carry rounding the CVaR comparisons see.
    state = UInt64(20261202)
    draw() = (state = state * 6364136223846793005 + 1442695040888963407; Float64(state >> 11) / 2.0^53)
    kept = 0
    for case in 1:150
        na, n = 1 + floor(Int, 6draw()), 2 + floor(Int, 15draw())
        profit = [60 * (draw() - 0.45) for _ in 1:na, _ in 1:n]
        base = [W0 + 100 * (draw() - 0.5) for _ in 1:n]
        upper = [floor(Int, 9draw()) for _ in 1:na]
        if case % 5 == 0  # ties: identical contracts
            profit[:, :] .= profit[1:1, :]
            upper .= upper[1]
        end
        alpha, beta = 0.5 + 0.45draw(), 0.2draw()
        units = [floor(Int, 9draw()) for _ in 1:na]
        out = D.scenario_outcome(profit, base, units, alpha)
        cvar_only = D.scenario_cvar(profit, base, units, alpha)
        @test cvar_only.cvar === out.cvar && cvar_only.w0 === out.w0
        zero_out = D.scenario_outcome(profit, base, zeros(Int, na), alpha)
        D.within_cvar(zero_out.cvar, beta, zero_out.w0) || continue  # cash over the cap: bad_data, tested above
        kept += 1
        params = Dict{String,Any}("alpha" => alpha, "beta" => beta)
        @test D.rule_units(D.GreedyRule(), profit, base, upper, params) == greedy_by_outcome(profit, base, upper, alpha, beta)
        @test D.scale_to_cvar(profit, base, units, alpha, beta) == scaled_by_outcome(profit, base, units, alpha, beta)
    end
    @test kept > 50
    # The CVaR-only path keeps scenario_outcome's refusals.
    pm = profit_matrix([[1.0e308, 1.0e308, 1.0e308, 1.0e308]])
    err = refusal(() -> D.scenario_cvar(pm, fill(W0, 4), [2], 0.75))
    @test err isa D.Refusal && err.kind == "bad_data" && occursin("finite", err.message)
    err = refusal(() -> D.scenario_cvar(pm, fill(W0, 3), [1], 0.75))
    @test err isa D.Refusal && err.kind == "bad_data"
    err = refusal(() -> D.scenario_cvar(pm, fill(W0, 4), [1], 1.5))
    @test err isa D.Refusal && err.kind == "bad_request"
end

@testset "already-feasible sizes do not enumerate smaller portfolios" begin
    # A zero-profit book is already within its cap at any position size. Checking
    # it should cost by contracts/scenarios, not enumerate all possible unit counts.
    profit, base = zeros(100, 32), fill(1000.0, 32)
    small, large = ones(Int, 100), fill(1000, 100)
    for units in (small, large, Int32.(large), view(large, :))
        got = D.scale_to_cvar(profit, base, units, 0.75, 0.08)
        @test got == units
        @test got isa Vector{Int}
        @test got !== units
    end
    # Calls above warm compilation; relative allocations avoid machine-speed limits.
    small_bytes = @allocated D.scale_to_cvar(profit, base, small, 0.75, 0.08)
    large_bytes = @allocated D.scale_to_cvar(profit, base, large, 0.75, 0.08)
    @test large_bytes <= 4 * small_bytes
end

struct GreedyProductProbe <: AbstractMatrix{Float64}
    data::Matrix{Float64}
    products::Base.RefValue{Int}
end
Base.size(m::GreedyProductProbe) = size(m.data)
Base.getindex(m::GreedyProductProbe, i::Int, j::Int) = m.data[i, j]
function D.units_wealth(m::GreedyProductProbe, base::Vector{Float64}, units::AbstractVector{<:Integer})
    m.products[] += 1
    return D.units_wealth(m.data, base, units)
end

@testset "greedy avoids full products for provably losing candidates" begin
    profit = GreedyProductProbe(repeat(reshape(collect(100.0:-1:1), :, 1), 1, 32), Ref(0))
    units = D.rule_units(D.GreedyRule(), profit, fill(1000.0, 32), ones(Int, 100),
                         Dict{String,Any}("alpha"=>0.75, "beta"=>0.08))
    @test units == ones(Int, 100)
    @test profit.products[] <= 2size(profit, 1)
end

@testset "greedy screening preserves near-cap, near-tie and cancelling choices" begin
    for magnitude in (1.0, 1e8, 1e15), alpha in (0.5, 0.75, 1-1e-12)
        profit = [3.0 3.0 3.0 -4.0; 3.0 3.0 3.0 -4.0;
                  magnitude -magnitude magnitude -magnitude]
        profit[2,4] = nextfloat(profit[2,4])
        base, upper = fill(1000.0, 4), [3,3,1]
        cvar = D.scenario_outcome(profit, base, [1,0,0], alpha).cvar
        for beta in (max(0.0, cvar/1000), max(0.0, prevfloat(cvar/1000)), 0.02)
            expected = greedy_by_outcome(profit, base, upper, alpha, beta)
            got = D.rule_units(D.GreedyRule(), profit, base, upper,
                               Dict{String,Any}("alpha"=>alpha, "beta"=>beta))
            @test got == expected
        end
    end
end
