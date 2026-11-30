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
