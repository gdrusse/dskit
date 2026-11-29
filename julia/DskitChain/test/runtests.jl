# Tests of DskitChain on tiny instances with hand-checkable numbers (ADR-0334 U3). The
# declaration under test is the neutral example; its generated files are in generated/.
# Run: julia --project=julia/DskitChain julia/DskitChain/test/runtests.jl

using Test
using Dates
using DskitChain
using DskitJuMP

include("support.jl")

const DC = DskitChain

@testset "mixture" begin
    one = MixtureForecast([1.0], [0.0], [1.0])
    @test mixture_cdf(one, 0.0) ≈ 0.5
    two = MixtureForecast([0.5, 0.5], [-1.0, 1.0], [1.0, 1.0])
    @test mixture_cdf(two, 1.0) ≈ 0.7386249340 atol = 1e-9
    @test forecast_cdf(two, 100.0, 0.1, 110.5170918) ≈ 0.7386249340 atol = 1e-8
    @test forecast_quantile(two, 100.0, 0.1, 0.5) ≈ 100.0 atol = 1e-9
    @test_throws DskitJuMP.Refusal MixtureForecast([0.2, 0.2], [0.0, 0.0], [1.0, 1.0])
    @test sum(MixtureForecast([0.5, 0.5 + 5e-8], [0.0, 1.0], [1.0, 1.0]).weights) ≈ 1.0 atol = 1e-15
    @test_throws DskitJuMP.Refusal MixtureForecast([1.0], [0.0], [0.0])
    @test_throws DskitJuMP.Refusal mixture_quantile(one, 0.0)
    fixture = DskitJuMP.JSON.parsefile(joinpath(@__DIR__, "fixtures", "mixture_parity.json"))
    m = MixtureForecast(fixture["weights"], fixture["centres"], fixture["widths"])
    for (z, expected) in zip(fixture["z"], fixture["cdf"])
        @test abs(mixture_cdf(m, z) - expected) <= 1e-12
    end
    for (q, expected) in zip(fixture["q"], fixture["quantile"])
        z = mixture_quantile(m, q)
        @test abs(mixture_cdf(m, z) - q) <= 1e-12
        @test abs(z - expected) <= 1e-10
    end
end

@testset "threshold map" begin
    m = ThresholdMap([0.25, 0.5, 0.75], [0.25, 2 / 3, 11 / 12])
    @test map_apply(m, 0.375) ≈ 0.4583333 atol = 1e-7
    @test map_invert(m, 0.4583333) ≈ 0.375 atol = 1e-6
    @test map_apply(m, 0.0) == 0.0 && map_apply(m, 1.0) == 1.0
    n = ThresholdMap([0.3, 0.7], [0.2, 0.8])
    @test map_apply(n, 0.4) ≈ 0.35 && map_invert(n, 0.35) ≈ 0.4
    @test_throws DskitJuMP.Refusal ThresholdMap([0.5, 0.4], [0.2, 0.3])
end

"""Run the tiny chain on `ticks`; returns the receipt, the per-cutoff snapshots and the final state."""
function run_tiny(ticks; state=Tiny.initial_state(Dict(:G => 2, :Q => 3)), settings=TINY_SETTINGS)
    snapshots = Dict{Int,NamedTuple}()
    receipt = run_chain(Tiny.CHAIN, state, ticks; settings, dispositions=TINY_DISPOSITIONS,
                        on_cutoff=(tick, st, tallies) -> snapshots[tick.next] = (
                            pending=length(st.pending.rows), versions=sort!(collect(keys(st.Gamma.versions))),
                            records=length(st.H.rows), digest=state_digest(st, TINY_NAMES)))
    return receipt, snapshots, state
end

@testset "case 7: eight sessions, four forecasts settling across two files" begin
    forecasts = [CASE7_FORECASTS; normal_row(5, 1, 100, 0.1, 0, 1)]
    receipt, snapshots, state = run_tiny(ticks_of(forecasts, case7_settlements(), 8))
    rows = state.H.rows
    @test [r.a for r in rows] == [1, 2, 3, 4]
    @test [round(r.u; digits=4) for r in rows] == [0.2, 0.4, 0.45, 0.7]
    @test [round(r.w; digits=4) for r in rows] == [0.2, 0.4, 0.45, 0.8]
    @test state.M.values[1] == 4 && state.A.values[1, :] == [1, 3, 4]
    @test sort!(collect(keys(state.Gamma.versions))) == [5]
    @test (state.A.values[1, :] .+ 2.0 .* [0.25, 0.5, 0.75]) ./ (state.M.values[1] + 2.0) ≈ [0.25, 4 / 6, 11 / 12]
    @test snapshots[4].pending == 3 && snapshots[4].versions == [2, 3, 4]
    @test snapshots[7].pending == 1 && receipt.pending_at_end == 1
    @test [snapshots[t].records for t in 1:8] == [0, 0, 0, 1, 2, 3, 4, 4]
    @test receipt.tallies.settled == 4 && isempty(receipt.tallies.skipped_unissued)
    # wrong-lookup guard: origin 2's raw PIT is 0.4, not the 0.8263 origin 1's parameters give
    wrong = forecast_cdf(MixtureForecast([1.0], [0.0], [1.0]), 100.0, 0.1, 109.8528)
    @test round(wrong; digits=4) == 0.8263
    @test rows[2].u < 0.41
    wrong4 = forecast_cdf(MixtureForecast([1.0], [0.0], [1.0]), 100.0, 0.1, 131.7155)
    @test round(wrong4; digits=4) == 0.9971 && rows[4].u < 0.71
end

@testset "case 7b: a forecast issued without inputs whose outcome arrives" begin
    held = normal_row(2, 2, 0, 0, 0, 0; reason="no_inputs")
    settlements = [case7_settlements(); DskitChain.SettlementRow(2, 2, 50.0, 5)]
    receipt, snapshots, state = run_tiny(ticks_of([CASE7_FORECASTS; held], settlements, 8))
    @test length(state.H.rows) == 4 && all(r.g == 1 for r in state.H.rows)
    @test state.M.values == [4, 0] && state.A.values[2, :] == [0, 0, 0] && state.hmax.values[2] == 0
    @test snapshots[4].pending == 4 && snapshots[5].pending == 2
    @test receipt.tallies.settled == 4 && receipt.tallies.skipped_unissued == Dict("no_inputs" => 1)
    plain_receipt, plain, plain_state = run_tiny(ticks_of(CASE7_FORECASTS, case7_settlements(), 8))
    @test state_digest(state, TINY_NAMES) != "" && snapshots[8].records == plain[8].records
    @test [(r.a, r.u, r.w) for r in state.H.rows] == [(r.a, r.u, r.w) for r in plain_state.H.rows]
    # a settlement with no forecast row at all refuses and names (3, B)
    orphan = [case7_settlements(); DskitChain.SettlementRow(3, 2, 50.0, 6)]
    err = try run_tiny(ticks_of(CASE7_FORECASTS, orphan, 8)); nothing catch e; e end
    @test err isa DskitJuMP.Refusal && occursin("(3, 2)", err.message)
    # a reason the file never declared refuses
    err = try run_tiny(ticks_of([normal_row(1, 1, 100, 0.1, 0, 1; reason="other")], SettlementRow[], 2)); nothing catch e; e end
    @test err isa DskitJuMP.Refusal && occursin("other", err.message)
end

@testset "dropped rows are tallied, never admitted, never pending" begin
    dropped = normal_row(1, 1, 0, 0, 0, 0; reason="settles_past_seal")
    receipt, _, state = run_tiny(ticks_of([dropped], SettlementRow[], 3))
    @test receipt.tallies.dropped == Dict("settles_past_seal" => 1) && receipt.pending_at_end == 0
end

@testset "the run follows the declared order and its triggers" begin
    empty!(Tiny.STUB_LOG)
    ticks = ticks_of(CASE7_FORECASTS, case7_settlements(), 10; solves=(5, 10), period_starts=Dict(7 => [:quarter]))
    receipt, _, _ = run_tiny(ticks)
    local_steps = [s for s in Tiny.STEPS if s.owner isa Local]
    expected = [(t, s.id) for (t, tick) in enumerate(ticks) for s in local_steps if fires(s.trigger, tick)]
    @test receipt.log == expected
    @test count(==(:refit), (s for (_, s) in receipt.log)) == 0          # Python owns the refit
    @test Tiny.STUB_LOG == [(5, :centre), (5, :copula), (5, :scenarios), (5, :solve),
                            (10, :centre), (10, :copula), (10, :scenarios), (10, :solve)]
    @test [s for (t, s) in receipt.log if t == 1] == [:map, :admit]
    @test [s for (t, s) in receipt.log if t == 4] == [:settle, :count, :map, :admit]
end

module Conformance
using DskitChain
using DskitJuMP
using JuMP
using Test
import Main.Tiny: STEPS
include(joinpath(@__DIR__, "generated", "program.jl"))
include(joinpath(@__DIR__, "generated", "conformance.jl"))
end

@testset "generated conformance on the tiny example" begin
    ticks = ticks_of(CASE7_FORECASTS, case7_settlements(), 8; solves=(5,))
    receipt, _, state = run_tiny(ticks)
    env = (M_cut=[3, 0], A_cut=[1 2 3; 0 0 0], settled_cell=[1], settled_u=[0.7], size_J=1,
           M_next=[4, 0], A_next=[0.0 3.0 0.0; 0.0 0.0 0.0], zeta=2.0, theta=[0.25, 0.5, 0.75])
    cases = Dict(:M => [(env=env, at=(1,), actual=4)], :A => [(env=env, at=(1, 3), actual=4)],
                 :Gamma => [(env=env, at=(1, 2), actual=4 / 6)])
    Conformance.declared_conformance((ticks=ticks, log=receipt.log, kernels=Tiny, cases=cases))
end

@testset "a kernel that touches an undeclared symbol is refused" begin
    state = Tiny.initial_state(Dict(:G => 2, :Q => 3))
    count_step = Tiny.STEPS[6]
    @test count_step.id === :count
    view = StateView(state, count_step)
    @test DC.writable(view, :M) === state.M
    @test_throws DskitJuMP.Refusal DC.writable(view, :Gamma)
    @test_throws DskitJuMP.Refusal DC.readable(view, :pending)
end

@testset "a later outcome leaves the earlier state unchanged" begin
    base, snaps, _ = run_tiny(ticks_of(CASE7_FORECASTS, case7_settlements(), 8))
    changed = case7_settlements()
    changed[4] = DskitChain.SettlementRow(4, 1, 50.0, 7)
    _, other, _ = run_tiny(ticks_of(CASE7_FORECASTS, changed, 8))
    @test all(snaps[t].digest == other[t].digest for t in 1:6)
    @test snaps[7].digest != other[7].digest
end

@testset "generated programs agree with the hand-written scenario programs" begin
    Conformance.register_declared_programs!()
    data = Dict{String,Any}("contracts" => ["c1", "c2"],
                            "profit" => [20.0 20.0 20.0 -40.0; -5.0 -5.0 -5.0 30.0],
                            "base_wealth" => fill(1000.0, 4), "upper" => [10, 10])
    options = Dict{String,Any}("threads" => 1)
    params = Dict{String,Any}("alpha" => 0.75, "beta" => 0.08)
    generated = DskitJuMP.solve_program("tiny_mean", data, params; options)
    written = DskitJuMP.solve_program("scenario_mean_wealth", data, params; options)
    @test generated.solution["units"] == written.solution["units"] == [9, 10]
    @test generated.record["objective"] ≈ written.record["objective"] atol = 1e-9
    @test generated.record["objective"] ≈ 82.5
    cvar(r) = first(b for b in r.record["binding"] if b["name"] == "cvar")["min_slack"]
    @test isapprox(cvar(generated), cvar(written); atol=1e-9)
    @test isapprox(cvar(generated), 20.0; atol=1e-6)
    e = DskitJuMP.log_envelope([0.5, 1.0, 1.5, 2.0], 1000.0)
    edata = merge(data, Dict("tangent_intercept" => e.intercept, "tangent_slope" => e.slope))
    eparams = merge(params, Dict("beta" => 1.0, "wealth_floor" => e.wealth_floor, "utility_cap" => e.utility_cap))
    g = DskitJuMP.solve_program("tiny_envelope", edata, eparams; options)
    w = DskitJuMP.solve_program("scenario_envelope_wealth", edata, eparams; options)
    @test g.solution["units"] == w.solution["units"]
    @test g.record["objective"] ≈ w.record["objective"] atol = 1e-9
    gp, wp = Conformance.DeclaredTinyEnvelope(), DskitJuMP.ScenarioEnvelopeWealth()
    @test DskitJuMP.param_names(gp) == DskitJuMP.param_names(wp)
    typed = DskitJuMP.typed_params(gp, Dict{String,Any}(eparams), String[])
    written_typed = DskitJuMP.typed_params(wp, Dict{String,Any}(eparams), String[])
    for outcome in ((; min_wealth=50.0), (; min_wealth=e.wealth_floor + 1.0))
        refused(f) = try f(); false catch err; err isa DskitJuMP.Refusal end
        @test refused(() -> DskitJuMP.check_outcome(gp, outcome, typed)) ==
              refused(() -> DskitJuMP.check_outcome(wp, outcome, written_typed))
    end
end
