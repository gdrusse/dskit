# Tests of MioChain (ADR-0334 addendum 1, U5b): the option book, the generated conformance of the
# child's chain on a synthetic fixture of its declared tables, the solve session and the entry.
# Run: julia --project=children/index_options/julia/MioChain children/index_options/julia/MioChain/test/runtests.jl

using Test
using Dates
using DskitChain
using DskitJuMP
using MioChain

include("support.jl")

module Conformance
using DskitChain
using DskitJuMP
using JuMP
using Test
import Main.MioChain: STEPS, STATE, DeclaredMioChainMean, DeclaredMioChainEnvelope
include(joinpath(@__DIR__, "..", "src", "generated", "conformance.jl"))
end

"""The generated conformance of one traced run: its failure lines and comparison counts."""
conformance_of(traced) = Conformance.conformance_failures((trace=traced.trace, settings=CONFORMANCE_SETTINGS))

@testset "option book: payoffs and the two sides (acceptance 5)" begin
    @test payoff(CallPayoff(), 97.4984, 95.0, 100.0) ≈ 249.84 atol = 1e-9
    @test payoff(PutPayoff(), 97.4984, 95.0, 100.0) == 0.0
    @test payoff(PutPayoff(), 90.0, 95.0, 100.0) ≈ 500.0
    q = (bid=1.90, ask=2.00, bid_size=3, ask_size=4)
    @test side_profit(Buy(), 249.84, q, 0.65, 100.0) ≈ 49.19 atol = 1e-9
    @test side_profit(Sell(), 249.84, q, 0.65, 100.0) ≈ -60.49 atol = 1e-9
    book = MioChain.option_book(Dict{String,Any}("name" => "option_book", "table" => "quotes", "fee_per_contract" => 0.65))
    values = DskitChain.ScenarioValues([1, 2], [97.4984 90.0; 97.4984 90.0])
    tick = DskitChain.Tick(7, 8, [], []; solve=true, tables=Dict{Symbol,Any}(:quotes => QUOTES))
    priced = DskitChain.profit_matrix(book, values, tick)
    @test length(priced.contracts) == 4 && size(priced.profit) == (4, 2)
    @test priced.upper == [4, 3, 6, 5]
    @test priced.contracts == ["1 call 95.0 buy", "1 call 95.0 sell", "2 put 95.0 buy", "2 put 95.0 sell"]
    @test priced.profit[1, 1] ≈ 49.19 atol = 1e-9
    @test priced.profit[2, 1] ≈ -60.49 atol = 1e-9
    @test priced.profit[1, 2] ≈ -200.65 && priced.profit[3, 2] ≈ 500 - 50 - 0.65 && priced.profit[4, 1] ≈ 40 - 0.65
    # a quote on a cell without scenario values gives no contract
    only_one = DskitChain.profit_matrix(book, DskitChain.ScenarioValues([2], [97.4984 90.0]), tick)
    @test only_one.contracts == ["2 put 95.0 buy", "2 put 95.0 sell"]
    @test DskitChain.check_book(book) === book
    bad = DskitChain.Tick(7, 8, [], []; solve=true, tables=Dict{Symbol,Any}(:quotes => [merge(QUOTES[1], (kind="digital",))]))
    err = try DskitChain.profit_matrix(book, values, bad); nothing catch e; e end
    @test err isa DskitJuMP.Refusal && occursin("digital", err.message)
    err = try MioChain.option_book(Dict{String,Any}("name" => "option_book", "table" => "quotes", "fee_per_contract" => nothing)); nothing catch e; e end
    @test err isa DskitJuMP.Refusal && occursin("fee_per_contract", err.message)
    err = try MioChain.option_book(Dict{String,Any}("name" => "option_book", "table" => "quotes", "fee_per_contract" => 0.65, "x" => 1)); nothing catch e; e end
    @test err isa DskitJuMP.Refusal && occursin("settings.book.x", err.message)
end

@testset "ADR-0338: the option book's reference is each quote at its mid with no fee" begin
    book = MioChain.option_book(Dict{String,Any}("name" => "option_book", "table" => "quotes", "fee_per_contract" => 0.65))
    values = DskitChain.ScenarioValues([1, 2], [97.4984 90.0; 97.4984 90.0])
    tick = DskitChain.Tick(7, 8, [], []; solve=true, tables=Dict{Symbol,Any}(:quotes => QUOTES))
    @test hasmethod(DskitChain.reference_profit_matrix, Tuple{OptionBook,DskitChain.ScenarioValues,DskitChain.Tick})
    priced, reference = DskitChain.profit_matrix(book, values, tick), DskitChain.reference_profit_matrix(book, values, tick)
    @test reference.contracts == priced.contracts && reference.upper == priced.upper
    # the call's mid is 1.95: 249.84 - 195 = 54.84 to buy, its negative to sell; the put's mid .45: 500 - 45 at 90
    @test reference.profit[1, 1] ≈ 54.84 atol = 1e-9
    @test reference.profit[2, 1] ≈ -54.84 atol = 1e-9
    @test reference.profit[3, 2] ≈ 455.0 && reference.profit[4, 2] ≈ -455.0
    # both quotes are 0.10 wide: execution is the reference less a half spread of 5 per contract and the fee .65
    @test all(isapprox.(priced.profit, reference.profit .- 5.65; atol=1e-9))
end

@testset "the option book's rows equal each quote's side_profit, scenario by scenario, bit for bit" begin
    book = MioChain.option_book(Dict{String,Any}("name" => "option_book", "table" => "quotes", "fee_per_contract" => 0.65))
    # three scenarios per cell, the cells listed in the other order from the quotes
    values = DskitChain.ScenarioValues([2, 1], [90.0 96.3 101.7; 97.4984 93.1 88.25])
    tick = DskitChain.Tick(7, 8, [], []; solve=true, tables=Dict{Symbol,Any}(:quotes => QUOTES))
    for (matrix, quoted, fee) in ((DskitChain.profit_matrix(book, values, tick), identity, 0.65),
                                  (DskitChain.reference_profit_matrix(book, values, tick), MioChain.at_mid, 0.0))
        @test size(matrix.profit) == (4, 3)
        for (i, q) in enumerate(QUOTES), (j, side) in enumerate(MioChain.SIDES), s in 1:3
            row = findfirst(==(q.cell), values.cells)
            want = side_profit(side, payoff(MioChain.payoff_of(q.kind), values.values[row, s], q.strike, q.multiplier),
                               quoted(q), fee, q.multiplier)
            @test matrix.profit[2 * (i - 1) + j, s] === want
        end
    end
end

"""The settings of the committed run config `name`, parsed by the chain task's own `solve_settings`."""
committed_settings(name) = merge((zeta=ZETA, thresholds=THRESHOLDS, names=NAMES),
                                 DC.solve_settings(DC.RunConfig(joinpath(CHILD, "configs", name)), ROSTER))

"""
The expected payoff per share of `kind` at `strike` under the law of the solve origin's pending
forecasts (level 100, scale .1, one standard normal component), by the midpoint rule on 10^5
uniforms through the same inverse CDF the scenarios use.
"""
function law_price(kind, strike; n=100_000)
    law = DC.MixtureForecast([1.0], [0.0], [1.0])
    return sum(payoff(MioChain.payoff_of(kind), DC.forecast_quantile(law, 100.0, 0.1, (i - 0.5) / n), strike, 1.0) for i in 1:n) / n
end

"""
A quote of `kind` at `strike` on `cell` priced by the law: mid `law_price + shift`, `width` wide
(0.60 by default: a contract's cost, a half spread of 30 and the fee .65, is above three standard
errors of its mean gain over 4000 scenarios, about 8 per contract at the money).
"""
function law_quote(cell, kind, strike; shift=0.0, width=0.60)
    mid = law_price(kind, strike) + shift
    return (cell=cell, kind=kind, strike=strike, bid=mid - width / 2, ask=mid + width / 2, bid_size=3, ask_size=4,
            multiplier=100.0)
end

"""
The solve step at the solve session under `settings` on the configured count of scenario values of
cells 1 and 2, drawn with `source` (the map `map_row` for both cells), and the quotes `quotes`;
returns the environment.
"""
function placebo_solve(settings, quotes; source=DC.PricingLawSource(), map_row=THRESHOLDS)
    pending = Dict((SOLVE_AT, g) => (weights=[1.0], centres=[0.0], widths=[1.0], level=100.0, scale=0.1) for g in 1:2)
    uniforms = rand(DC.cutoff_rng(settings.scenarios.seed, SOLVE_AT), 2, settings.scenarios.count)
    values = DC.scenario_values(uniforms, [1, 2], permutedims(hcat(map_row, map_row)), THRESHOLDS, pending, SOLVE_AT; source)
    env = DC.ChainEnv(settings, Dict{String,DC.Disposition}(), DC.Tallies(), DC.Scratch())
    DC.put_work!(env.scratch, :values, DC.ScenarioValues([1, 2], values))
    state = MioChain.initial_state(merge(MioChain.CHAIN.sizes, Dict(:C => 2, :Q => length(THRESHOLDS), :components => 1)))
    tick = DC.Tick(SOLVE_AT - 1, SOLVE_AT, [], []; solve=true, tables=Dict{Symbol,Any}(:quotes => quotes))
    DC.solve!(DC.StateView(state, only(s for s in MioChain.STEPS if s.id === :solve)), tick, env)
    return env
end

@testset "ADR-0338: the ablation and placebo configs, and the placebo on the option book" begin
    ablation = committed_settings("mio-chain-run-ablation-synthetic.json")
    @test [a.name for a in ablation.arms] == ["envelope", "e_cvar", "e_cvar_scaled", "cash", "equal_risk", "greedy"]
    @test ablation.placebo isa DC.NoPlacebo && ablation.scenarios.source isa DC.CorrectedSource
    settings = committed_settings("mio-chain-run-placebo-synthetic.json")
    @test settings.placebo == DC.PricingLawPlacebo(3.0) && settings.scenarios.source isa DC.PricingLawSource
    @test only(settings.arms).name == "mio_chain_envelope"
    # quotes priced by the law the scenarios follow: the placebo passes and no contract is bought or sold
    quotes = [law_quote(1, "call", 100.0), law_quote(2, "put", 100.0)]
    notes = [n for n in placebo_solve(settings, quotes).notes if n.step === :solve]
    @test length(notes) == 2 && startswith(notes[1].text, "placebo: passed over 4 contracts")
    f = notes[1].fields
    @test all(abs(f["reference_gain"][c]) <= 3 * f["standard_error"][c] for c in 1:4)
    @test all(isapprox.(f["gain"], f["reference_gain"] .- 30.65; atol=1e-6))
    @test notes[2].fields["units"] == [0, 0, 0, 0]
    # a deliberately biased simulator: the corrected source through a map that is not the identity
    r = try placebo_solve(settings, quotes; source=DC.CorrectedSource(), map_row=THRESHOLDS .^ 1.5); nothing catch e; e end
    @test r isa DskitJuMP.Refusal && r.kind == "placebo_failed" && occursin("reference price", r.message)
    # the corrected source through the identity map draws the law's values and passes
    same = placebo_solve(settings, quotes; source=DC.CorrectedSource())
    @test startswith(first(n for n in same.notes if n.step === :solve).text, "placebo: passed")
    # quotes not priced by the law (the call's mid 0.5 per share high) are caught, naming the contract
    r = try placebo_solve(settings, [law_quote(1, "call", 100.0; shift=0.5), law_quote(2, "put", 100.0)]); nothing catch e; e end
    @test r isa DskitJuMP.Refusal && r.kind == "placebo_failed" && occursin("1 call 100.0", r.message)
    # Amendment 1: narrow quotes (0.10 wide, a cost of 5.65 per contract, below one standard error of
    # about 8) on the unbiased law pass, since sampling noise alone no longer trips the bid/ask clause
    narrow = [law_quote(1, "call", 100.0; width=0.10), law_quote(2, "put", 100.0; width=0.10)]
    f = first(n for n in placebo_solve(settings, narrow).notes if n.step === :solve).fields
    @test all(isapprox.(f["gain"], f["reference_gain"] .- 5.65; atol=1e-6))
    @test any(g > 0 for g in f["gain"])   # a positive mean gain at bid/ask, within three standard errors
    @test all(f["gain"][c] <= 3 * f["standard_error"][c] for c in 1:4)
    # the biased simulator still refuses on the same narrow quotes
    r = try placebo_solve(settings, narrow; source=DC.CorrectedSource(), map_row=THRESHOLDS .^ 1.5); nothing catch e; e end
    @test r isa DskitJuMP.Refusal && r.kind == "placebo_failed"
    # the ablation's six arms size the option book on one profit matrix, each scored by the one recompute
    arms = [n for n in placebo_solve(ablation, quotes; source=DC.CorrectedSource()).notes if n.step === :solve]
    @test [split(n.text, ":")[1] for n in arms] == ["envelope", "e_cvar", "e_cvar_scaled", "cash", "equal_risk", "greedy"]
    @test all(haskey(n.fields, "cvar") && haskey(n.fields, "expected_gain") for n in arms)
    @test arms[4].fields["units"] == [0, 0, 0, 0] && arms[4].fields["expected_gain"] == 0.0
    @test all(n.fields["cvar"] <= 0.08 * 100000 + 1e-6 for n in arms)
end

@testset "the package registers its task, programs and book" begin
    @test DskitChain.registered_task("chain").chain === MioChain.CHAIN
    @test DskitJuMP.lookup_program("mio_chain_envelope") isa MioChain.DeclaredMioChainEnvelope
    @test DskitJuMP.lookup_program("mio_chain_mean") isa MioChain.DeclaredMioChainMean
    @test DskitChain.book_from(Dict{String,Any}("name" => "option_book", "table" => "quotes", "fee_per_contract" => 0)) isa OptionBook
end

# --- conformance testset (begin)
@testset "generated conformance on the synthetic fixture (acceptance 6)" begin
    traced = fixture_run()
    @test length(traced.trace.entries) == 8
    result = conformance_of(traced)
    @test result.failures == String[]
    @test result.comparisons == Dict(:M => 8, :A => 88, :Gamma => 176)
    Conformance.declared_conformance((ticks=traced.ticks, log=traced.receipt.log, kernels=MioChain, trace=traced.trace,
                                      settings=CONFORMANCE_SETTINGS))
end
# --- conformance testset (end)

@testset "the conformance testset passes no value of its own" begin
    source = read(@__FILE__, String)
    block = source[findfirst("# --- conformance testset (begin)", source).start:findfirst("# --- conformance testset (end)", source).stop]
    @test occursin("conformance_of(traced)", block)
    @test !occursin("actual", block) && !occursin("env=", block) && !occursin("cases", block)
end

@testset "the fixture's state, checked directly (acceptance 6)" begin
    traced = fixture_run()
    rows, state = traced.state.H.rows, traced.state
    @test length(rows) == 4 && [r.a for r in rows] == [1, 2, 3, 4] && all(r.g == 1 for r in rows)
    u = [r.u for r in rows]
    @test round.(u; digits=4) == [0.2, 0.4, 0.45, 0.7]
    # origins 1 to 3: their maps were stamped with no settled row, so (0 + zeta beta) / (0 + zeta) = beta
    @test all(abs(rows[i].w - rows[i].u) <= 1e-12 for i in 1:3)
    # origin 4: the map of cutoff 4 holds origin 1's u (about .2) under every threshold from .2 up, so between
    # neighbouring thresholds at or above .2 its values are (1 + 2 beta) / 3, and w = (1 + 2 u) / 3 (about 0.8)
    @test u[1] <= 0.2 && 0.2 <= u[4]
    @test rows[4].w ≈ (1 + 2 * u[4]) / 3 atol = 1e-12
    @test round(rows[4].w; digits=4) == 0.8
    @test state.M.values == [4, 0]
    @test state.A.values[1, :] == [count(x -> x <= beta, u) for beta in THRESHOLDS]
    @test state.A.values[2, :] == zeros(Int, length(THRESHOLDS))
    @test traced.receipt.tallies.settled == 4 && traced.receipt.tallies.skipped_unissued == Dict("no_inputs" => 1)
    @test traced.receipt.pending_at_end == 2
end

@testset "mutation through the kernel seam fails the conformance (acceptance 6)" begin
    n0 = length(methods(DskitChain.step!))
    d0 = state_digest(fixture_run().state, NAMES)
    twice = fixture_run(stepper=CountTwice.kernel, solve=false)
    @test twice.state.M.values[1] == 8
    lines = conformance_of(twice).failures
    @test !isempty(lines)
    @test all(occursin(part, lines[1]) for part in ("M at cutoff 4", "expected 1", "got 2"))
    @test length(methods(DskitChain.step!)) == n0
    after = fixture_run()
    @test state_digest(after.state, NAMES) == d0
    @test conformance_of(after).failures == String[]
    source = read(joinpath(@__DIR__, "support.jl"), String)
    mutants = source[findfirst("# --- mutants (begin)", source).start:findfirst("# --- mutants (end)", source).stop]
    @test occursin("module CountTwice", mutants) && !occursin("step!(::Val", mutants)
end

@testset "check_chain holds the roster and the thresholds to the declaration" begin
    tables = (forecasts=:forecasts, settlements=:settlements, sessions=:sessions, books=(:quotes,))
    @test DskitChain.check_chain(MioChain.CHAIN, tables, NAMES, Dict(:C => 2, :Q => 11, :components => 1)) === nothing
    @test MioChain.CHAIN.limits[:C] == 256 && MioChain.CHAIN.sizes[:Q] == 11 && MioChain.CHAIN.limits[:components] == 15
    err = try DskitChain.check_chain(MioChain.CHAIN, tables, NAMES, Dict(:C => 2, :Q => 10)); nothing catch e; e end
    @test err isa DskitJuMP.Refusal && occursin("fixes 11", err.message)
    err = try DskitChain.check_chain(MioChain.CHAIN, tables, NAMES, Dict(:C => 257, :Q => 11)); nothing catch e; e end
    @test err isa DskitJuMP.Refusal && occursin("at most 256", err.message)
end

@testset "the generated envelope program: its params and its floor guard" begin
    p = MioChain.DeclaredMioChainEnvelope()
    @test length(DskitJuMP.param_names(p)) == 4
    @test DskitJuMP.param_names(MioChain.DeclaredMioChainMean()) == ("alpha", "beta")
    err = try DskitJuMP.check_outcome(p, (min_wealth=99.9999,), (wealth_floor=100.0,)); nothing catch e; e end
    @test err isa DskitJuMP.Refusal && err.kind == "solve_failed" && occursin("floor_held", err.message)
    @test DskitJuMP.check_outcome(p, (min_wealth=100.0 - 5e-8,), (wealth_floor=100.0,)) === nothing
end

@testset "the solve session runs with only the declared reads (acceptance 7)" begin
    traced = fixture_run()
    at = [s for (t, s) in traced.receipt.log if t == SOLVE_AT]
    @test at[end-3:end] == [:centre, :copula, :scenarios, :solve]
    notes = [n for n in traced.receipt.notes if n.cutoff == SOLVE_AT]
    @test [n.step for n in notes] == [:centre, :copula, :scenarios, :solve]
    @test notes[1].text == "centred cells [1, 2]"
    # both cells hold an issued forecast of origin 8, but cell B has no settled row: the fit stops with its reason
    reason = "no solve: the copula fit refused: coordinate B:1 has 0 origins, need 2"
    @test [n.text for n in notes[2:4]] == [reason, reason, reason]
    # the chain task on the same fixture: no step is refused for an undeclared access
    dir = mktempdir()
    path = fixture_config(dir)
    config = DskitChain.RunConfig(path)
    result = DskitChain.run_task(DskitChain.registered_task("chain"), config, DskitChain.check_launch(config, "a"^64))
    @test result["settled"] == 4 && result["skipped_unissued"] == Dict("no_inputs" => 1)
    @test any(startswith(line, "$(SOLVE_AT) copula: ") for line in result["notes"])
    @test result["digest"] == state_digest(traced.state, NAMES)
end

@testset "main: the template refuses at its first null setting, and without a receipt (acceptance 8)" begin
    dir = mktempdir()
    doc = DskitJuMP.parse_json(read(TEMPLATE_CONFIG, String))
    doc["outputs"]["root"] = joinpath(dir, "out")
    doc["declaration"]["path"] = DECLARATION
    path = joinpath(dir, "template.json")
    write(path, DskitJuMP.JSON.json(doc))
    code, text = run_main(path)
    @test code == 3 && occursin("launch receipt", text)
    mkpath(joinpath(dir, "out"))
    write(joinpath(dir, "out", DskitChain.LAUNCH_RECEIPT), DskitJuMP.JSON.json(Dict("hash" => "a"^64, "read_bound" => nothing)))
    code, text = run_main(path)
    @test code == 3 && occursin("boundary.read_bound is null", text)
end
