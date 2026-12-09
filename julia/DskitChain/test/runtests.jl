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
    @test DskitChain.WEIGHT_SUM_TOLERANCE == 1e-7
    @test_throws DskitJuMP.Refusal MixtureForecast([0.5, 0.5 + 2e-7], [0.0, 1.0], [1.0, 1.0])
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
    # The bisection starts from the least and largest component quantile c + w z, bit for bit:
    # one component returns it, and equal components leave nothing to halve.
    for q in (0.03, 0.5, 0.91)
        z = DskitChain.normal_quantile(q)
        @test mixture_quantile(MixtureForecast([1.0], [0.3], [2.0]), q) === 0.3 + 2.0 * z
        @test mixture_quantile(MixtureForecast([0.25, 0.75], [0.3, 0.3], [2.0, 2.0]), q) === 0.3 + 2.0 * z
    end
    # Distinct components: the old algorithm (a vector of component quantiles, then the halving loop), bit for bit.
    let weights = [0.2, 0.3, 0.5], centres = [-1.0, 0.4, 2.5], widths = [0.5, 1.3, 0.8]
        d = MixtureForecast(weights, centres, widths)
        for q in (0.03, 0.5, 0.91)
            z = DskitChain.normal_quantile(q)
            components = centres .+ widths .* z
            lo, hi = minimum(components), maximum(components)
            for _ in 1:DskitChain.QUANTILE_HALVINGS
                mid = (lo + hi) / 2
                if mixture_cdf(d, mid) < q
                    lo = mid
                else
                    hi = mid
                end
            end
            @test mixture_quantile(d, q) === (lo + hi) / 2
        end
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
    @test [snapshots[t].pending for t in 4:7] == [3, 3, 2, 1]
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
    ticks = ticks_of(CASE7_FORECASTS, case7_settlements(), 10; solves=(5, 10), period_starts=Dict(7 => [:quarter]))
    receipt, _, _ = run_tiny(ticks)
    local_steps = [s for s in Tiny.STEPS if s.owner isa Local]
    expected = [(t, s.id) for (t, tick) in enumerate(ticks) for s in local_steps if fires(s.trigger, tick)]
    @test receipt.log == expected
    @test count(==(:refit), (s for (_, s) in receipt.log)) == 0          # Python owns the refit
    # the real solve-time kernels run at 5 and 10; no forecast of either origin is pending, so the copula stops
    @test [(n.cutoff, n.step) for n in receipt.notes if n.step !== :centre] ==
          [(5, :copula), (5, :scenarios), (5, :solve), (10, :copula), (10, :scenarios), (10, :solve)]
    @test all(startswith(n.text, "no solve: ") for n in receipt.notes if n.step !== :centre)
    @test [s for (t, s) in receipt.log if t == 1] == [:map, :admit]
    @test [s for (t, s) in receipt.log if t == 4] == [:settle, :count, :map, :admit]
end

module Conformance
using DskitChain
using DskitJuMP
using JuMP
using Test
import Main.Tiny: STEPS, STATE
include(joinpath(@__DIR__, "generated", "program.jl"))
include(joinpath(@__DIR__, "generated", "conformance.jl"))
end

"""The generated conformance of one traced run: its failure lines and comparison counts."""
conformance_of(traced) = Conformance.conformance_failures((trace=traced.trace, settings=CONFORMANCE_SETTINGS))

"""The run the generated `declared_conformance` checks: its ticks, log, kernel home, trace, settings."""
declared_run(traced) = (ticks=traced.ticks, log=traced.receipt.log, kernels=Tiny, trace=traced.trace,
                        settings=CONFORMANCE_SETTINGS)

# --- conformance testset (begin)
@testset "generated conformance on the tiny example" begin
    traced = run_case7()
    @test length(traced.trace.entries) == 8
    entry = traced.trace.entries[4]
    @test entry.tick.next == 4 && entry.cut.M.values == [0, 0] && entry.next.M.values == [1, 0]
    @test entry.next.A.values[1, :] == [1, 1, 1]
    @test DskitChain.version(entry.next.Gamma, 4)[1, :] ≈ [0.5, 0.666667, 0.833333] atol = 1e-6
    result = conformance_of(traced)
    @test result.failures == String[]
    @test result.comparisons == Dict(:M => 8, :A => 24, :Gamma => 48)
    Conformance.declared_conformance(declared_run(traced))
end
# --- conformance testset (end)

@testset "the conformance testset passes no value of its own" begin
    source = read(@__FILE__, String)
    first_line = findfirst("# --- conformance testset (begin)", source).start
    last_line = findfirst("# --- conformance testset (end)", source).stop
    block = source[first_line:last_line]
    @test occursin("conformance_of(traced)", block)
    @test !occursin("actual=", block) && !occursin("actual =", block)
    @test !occursin("env=", block) && !occursin("env =", block)
end

@testset "mutation: a changed kernel fails the generated conformance" begin
    n0 = length(methods(DskitChain.step!))
    d0 = state_digest(run_case7().state, TINY_NAMES)
    # with the solve at 5 the real centring step refuses the doubled counter against the record (U5a)
    r = try run_case7(stepper=CountTwice.kernel); nothing catch e; e end
    @test r isa DskitJuMP.Refusal && r.kind == "bad_data" && occursin("not its settled count", r.message)
    twice = run_case7(stepper=CountTwice.kernel, solves=())
    @test twice.state.M.values[1] == 8
    lines = conformance_of(twice).failures
    @test !isempty(lines)
    @test all(occursin(part, lines[1]) for part in ("M at cutoff 4", "index (1,)", "expected 1", "got 2"))
    shifted = conformance_of(run_case7(stepper=ShiftedMap.kernel)).failures
    @test !isempty(shifted) && startswith(shifted[1], "Gamma at cutoff 1,")
    nohits = conformance_of(run_case7(stepper=CountWithoutHits.kernel)).failures
    @test !isempty(nohits) && all(startswith(line, "A at cutoff") for line in nohits)
    # the seam's default is the step function itself
    @test state_digest(run_case7(stepper=DskitChain.step!).state, TINY_NAMES) == d0
    # isolation: no mutant added a method to the step function; a normal run afterwards is unchanged
    @test length(methods(DskitChain.step!)) == n0
    after = run_case7()
    @test state_digest(after.state, TINY_NAMES) == d0
    @test after.state.M.values[1] == 4 && after.state.A.values[1, :] == [1, 3, 4]
    @test conformance_of(after).failures == String[]
    source = read(joinpath(@__DIR__, "support.jl"), String)
    mutants = source[findfirst("# --- mutants (begin)", source).start:findfirst("# --- mutants (end)", source).stop]
    @test all(occursin("module $name", mutants) for name in ("CountTwice", "ShiftedMap", "CountWithoutHits"))
    @test !occursin("step!(::Val", mutants)
end

@testset "conformance compares each tick's own cutoff (cutoffs 11 to 18)" begin
    shift(r::DskitChain.ForecastRow) = DskitChain.ForecastRow(r.origin + 10, r.cell, r.reason, r.weights,
                                                              r.centres, r.widths, r.level, r.scale)
    shift(r::DskitChain.SettlementRow) = DskitChain.SettlementRow(r.origin + 10, r.cell, r.outcome, r.dstar + 10)
    late = run_case7(forecasts=shift.(CASE7_FORECASTS), settlements=shift.(case7_settlements()), start=11)
    @test first(late.ticks).cut == 10 && last(late.ticks).next == 18 && first(late.receipt.log)[1] == 11
    @test conformance_of(late).failures == String[]
    Conformance.declared_conformance(declared_run(late))
    by_position = [(t, s.id) for (t, tick) in enumerate(late.ticks) for s in Tiny.STEPS
                   if s.owner isa Local && fires(s.trigger, tick)]
    @test by_position != late.receipt.log
end

@testset "one forecast row and one settlement per key and cutoff" begin
    refusal(f) = try f(); nothing catch e; e end
    err = refusal(() -> DskitChain.Tick(3, 4, [], [SettlementRow(1, 1, 91.9282, 4), SettlementRow(1, 1, 91.9282, 4)]))
    @test err isa DskitJuMP.Refusal && err.kind == "bad_data" && occursin("(1, 1)", err.message)
    two = [normal_row(2, 1, 100, 0.1, 0, 1), normal_row(2, 1, 110, 0.1, 0, 1)]
    err = refusal(() -> DskitChain.Tick(1, 2, two, SettlementRow[]))
    @test err isa DskitJuMP.Refusal && err.kind == "bad_data" && occursin("(2, 1)", err.message)
    scratch = DC.Scratch()
    mark_settled!(scratch, (1, 1))
    err = refusal(() -> mark_settled!(scratch, (1, 1)))
    @test err isa DskitJuMP.Refusal && err.kind == "bad_data" && occursin("(1, 1)", err.message)
    plain = run_case7()
    @test plain.state.M.values[1] == 4 && plain.state.A.values[1, :] == [1, 3, 4]
    @test length(plain.state.H.rows) == 4 && plain.receipt.tallies.settled == 4
end

"""A copy of the tiny chain whose state `id` retires by `rule`."""
function chain_with_rule(id, rule)
    c = Tiny.CHAIN
    state = Tuple(s.id === id ? StateSpec(s.id, s.retention, s.axes, s.eltype, rule) : s for s in c.state)
    return ChainSpec(c.name, c.hash, state, c.steps, c.boundary, c.sizes, c.limits)
end

@testset "retirement comes from the state specs" begin
    function snapshots_of(chain)
        snaps = Dict{Int,NamedTuple}()
        state = Tiny.initial_state(Dict(:G => 2, :Q => 3))
        run_chain(chain, state, ticks_of(CASE7_FORECASTS, case7_settlements(), 8); settings=TINY_SETTINGS,
                  dispositions=TINY_DISPOSITIONS, on_cutoff=(tick, st, _) -> snaps[tick.next] = (
                      pending=length(st.pending.rows), versions=sort!(collect(keys(st.Gamma.versions)))))
        return snaps
    end
    snaps = snapshots_of(Tiny.CHAIN)
    @test snaps[4].pending == 3 && snaps[4].versions == [2, 3, 4]
    @test snaps[8].pending == 0 && isempty(snaps[8].versions)
    @test snapshots_of(chain_with_rule(:Gamma, Never()))[8].versions == collect(1:8)
    kept = snapshots_of(chain_with_rule(:pending, Never()))[8]
    @test kept.pending == 4 && kept.versions == [1, 2, 3, 4]
    @test [s.retire for s in Tiny.STATE] == [Never(), Never(), WhenSettled(), WhenNoKey(:pending, 1), Never(), Never()]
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
    # the declared slack 1e-9 of floor_held gives the hand-written guard's two answers at floor 100
    refusal(f) = try f(); nothing catch err; err end
    floor100 = Dict{String,Any}("alpha" => 0.75, "beta" => 1.0, "wealth_floor" => 100.0, "utility_cap" => 0.5)
    gfloor = DskitJuMP.typed_params(gp, floor100, String[])
    wfloor = DskitJuMP.typed_params(wp, floor100, String[])
    for (min_wealth, accepted) in ((100.0 - 5e-8, true), (99.9999, false))
        g = refusal(() -> DskitJuMP.check_outcome(gp, (; min_wealth), gfloor))
        w = refusal(() -> DskitJuMP.check_outcome(wp, (; min_wealth), wfloor))
        @test (g === nothing) == accepted && (w === nothing) == accepted
        accepted || @test g isa DskitJuMP.Refusal && occursin("floor_held", g.message)
    end
    # the declared range of w0 refuses a mean base wealth of zero, as the hand-written program does
    broke = merge(data, Dict{String,Any}("base_wealth" => zeros(4)))
    g = refusal(() -> DskitJuMP.solve_program("tiny_mean", broke, params; options))
    w = refusal(() -> DskitJuMP.solve_program("scenario_mean_wealth", broke, params; options))
    @test g isa DskitJuMP.Refusal && g.kind == "bad_data" && occursin("w0", g.message)
    @test w isa DskitJuMP.Refusal && w.kind == "bad_data"
end

# --- the run config, the launch receipt and the task registry (ADR-0328 amendment 2) ---------

"""Write a run config under a fresh directory; returns (path, output root)."""
function write_run_config(; task="describe", settings=Dict{String,Any}("zeta" => 2), extra=Dict{String,Any}())
    dir = mktempdir()
    out = joinpath(dir, "out")
    mkpath(out)
    doc = Dict{String,Any}("julia" => Dict("project" => "julia/DskitChain", "module" => "DskitChain"),
                           "task" => task, "boundary" => Dict("read_bound" => "2020-01-01"),
                           "outputs" => Dict("root" => "out"), "settings" => settings)
    merge!(doc, extra)
    path = joinpath(dir, "run.json")
    write(path, DskitJuMP.JSON.json(doc))
    return path, out
end

write_launch(out; hash="a"^64, read_bound="2020-01-01") =
    write(joinpath(out, DskitChain.LAUNCH_RECEIPT),
          DskitJuMP.JSON.json(Dict("hash" => hash, "read_bound" => read_bound, "seal" => "2024-01-01")))

"""The Refusal `f()` throws, or `nothing`."""
refusal_of(f) = try f(); nothing catch err; err isa DskitJuMP.Refusal ? err : rethrow() end

quiet_main(args) = redirect_stderr(() -> DskitChain.main(args), devnull)

@testset "launch receipt: a run that did not come through the launcher refuses" begin
    path, out = write_run_config()
    config = RunConfig(path)
    @test DskitChain.output_root(config) == out
    r = refusal_of(() -> check_launch(config, "a"^64))
    @test r !== nothing && occursin("launch receipt", r.message)
    @test quiet_main([path, "a"^64]) == 3
    write_launch(out; hash="b"^64)
    r = refusal_of(() -> check_launch(config, "a"^64))
    @test r !== nothing && occursin("hash", r.message)
    @test quiet_main([path, "a"^64]) == 3
    write_launch(out; read_bound="2020-04-01")
    r = refusal_of(() -> check_launch(config, "a"^64))
    @test r !== nothing && occursin("read_bound", r.message)
    @test quiet_main([path, "a"^64]) == 3
    write_launch(out)
    @test check_launch(config, "a"^64)["seal"] == "2024-01-01"
    @test !isfile(joinpath(out, DskitChain.RUN_RECEIPT))
    @test quiet_main([path]) == 3
end

@testset "settings: a null value and an unknown owned key refuse" begin
    path, _ = write_run_config(settings=Dict{String,Any}("zeta" => nothing, "kappa" => 1, "notes" => "why"))
    config = RunConfig(path)
    r = refusal_of(() -> setting(config, "settings", "zeta"))
    @test r !== nothing && occursin("settings.zeta", r.message)
    r = refusal_of(() -> setting(config, "settings", "absent"))
    @test r !== nothing && occursin("settings.absent", r.message)
    @test setting(config, "settings", "kappa") == 1
    r = refusal_of(() -> owned_section(config, "settings", ("zeta",)))
    @test r !== nothing && occursin("settings.kappa", r.message)
    @test owned_section(config, "settings", ("zeta", "kappa")) isa Dict{String,Any}
end

@testset "references: a sha256 is verified when Julia reads the file" begin
    path, _ = write_run_config()
    config = RunConfig(path)
    file = joinpath(config.dir, "data.bin")
    write(file, "one")
    good = Dict{String,Any}("path" => "data.bin", "sha256" => bytes2hex(DskitChain.SHA.sha256("one")))
    @test DskitChain.verified_path(config, good) == file
    write(file, "two")
    r = refusal_of(() -> DskitChain.verified_path(config, good))
    @test r !== nothing && occursin("sha256", r.message)
end

@testset "tasks: an unregistered name refuses and names it; describe is registered" begin
    path, out = write_run_config(task="no_such_task")
    write_launch(out)
    r = refusal_of(() -> DskitChain.registered_task("no_such_task"))
    @test r !== nothing && occursin("no_such_task", r.message)
    @test quiet_main([path, "a"^64]) == 3
    @test DskitChain.registered_task("describe") isa DskitChain.Describe
    r = refusal_of(() -> register_task!("describe", OtherTask()))
    @test r !== nothing && occursin("describe", r.message)
    @test register_task!("describe", DskitChain.Describe()) isa DskitChain.Describe
    path, out = write_run_config()
    write_launch(out)
    @test quiet_main([path, "a"^64]) == 0
    receipt = DskitJuMP.parse_json(read(joinpath(out, DskitChain.RUN_RECEIPT), String))
    @test receipt["hash"] == "a"^64 && receipt["task"] == "describe"
    @test receipt["julia"] == string(VERSION)
    @test receipt["packages"]["DskitChain"] == string(pkgversion(DskitChain))
    @test receipt["result"]["packages"] == receipt["packages"]
    @test receipt["declaration_sha256"] === nothing
    @test receipt["read_bound"] == "2020-01-01" && receipt["seal"] == "2024-01-01"
end

# --- the file layer (U3c): bounded readers, check_chain, ticks, checkpoints, segments, the task ---

"""The message of the Refusal `f()` throws (fails the test when it does not refuse)."""
function refused_with(f)
    r = refusal_of(f)
    @test r !== nothing
    return r === nothing ? "" : r.message
end

const Q4 = "2020-01-01"

@testset "files 1 and 11: case 7 from two quarter files" begin
    dir = mktempdir()
    path, out = chain_config(dir, case7_files(dir))
    @test quiet_main([path, "a"^64]) == 0
    receipt = DskitJuMP.parse_json(read(joinpath(out, DskitChain.RUN_RECEIPT), String))
    result = receipt["result"]
    @test result["settled"] == 4 && isempty(result["skipped_unissued"]) && isempty(result["dropped"])
    @test result["pending_at_end"] == 1 && result["last_cutoff"] == 8
    record = joinpath(out, DskitChain.RECORD_DIR)
    @test result["record_index_sha256"] == DskitChain.file_sha256(joinpath(record, DskitChain.RECORD_INDEX))
    rows = read_record(record; sha256=result["record_index_sha256"], read_bound="2020-04-01", through=8)
    @test [r.a for r in rows] == [1, 2, 3, 4] && [r.appended_at for r in rows] == [4, 5, 6, 7]
    @test [round(r.u; digits=4) for r in rows] == [0.2, 0.4, 0.45, 0.7]
    @test [round(r.w; digits=4) for r in rows] == [0.2, 0.4, 0.45, 0.8]
    final = DskitChain.load_state(DskitChain.checkpoint_dir(out, 8), Tiny.CHAIN,
                                  (config_hash="a"^64, declaration_hash=Tiny.CHAIN.hash,
                                   state_type=typeof(Tiny.initial_state(Dict(:G => 2, :Q => 3))))).state
    @test final.M.values[1] == 4 && final.A.values[1, :] == [1, 3, 4]
    @test result["digest"] == state_digest(final, TINY_NAMES)
    # the in-memory run of the same rows reaches the same state
    memory, _, mstate = run_tiny(ticks_of([CASE7_FORECASTS; normal_row(5, 1, 100, 0.1, 0, 1)], case7_settlements(), 8))
    @test state_digest(mstate, TINY_NAMES) == result["digest"]
end

@testset "files 1b: the writer's boundary keys are allowed, any other refuses" begin
    dir = mktempdir()
    path, out = chain_config(dir, case7_files(dir))
    doc = DskitJuMP.parse_json(read(path, String))
    doc["boundary"]["source"] = "synthetic"
    doc["boundary"]["real_data_authorisation"] = nothing
    doc["boundary"]["calendar_start"] = "2019-12-26"
    doc["boundary"]["availability_lag"] = 1
    doc["boundary"]["fold_forecasts"] = Dict{String,Any}("forecasts" => nothing)  # stage S's source block (ADR-0332)
    write(path, DskitJuMP.JSON.json(doc))
    @test quiet_main([path, "a"^64]) == 0
    doc["boundary"]["reader"] = "x"
    write(path, DskitJuMP.JSON.json(doc))
    r = refusal_of(() -> run_chain_task(path))
    @test r !== nothing && occursin("boundary.reader", r.message)
end

@testset "files 2: bounds under read_bound 2020-01-01" begin
    dir = mktempdir()
    bound = Date(Q4)
    settle = settlement_columns([(1, 1, 91.9282, 4)])
    # a manifest reaching the bound refuses before parsing: invalid bytes give the bound refusal
    late = write_boundary(dir, "late", :settlements, settle; read_bound=Q4, date_max="2020-01-02", bytes=UInt8[1, 2, 3])
    msg = refused_with(() -> read_boundary(tiny_spec(:settlements), late; read_bound=bound, cells=ROSTER))
    @test occursin("2020-01-02", msg) && occursin("read_bound", msg)
    # a manifest under the bound whose rows reach it refuses on the row check
    rows = settlement_columns([(1, 1, 91.9282, 5)])
    liar = write_boundary(dir, "liar", :settlements, rows; read_bound=Q4, date_max="2019-12-31")
    msg = refused_with(() -> read_boundary(tiny_spec(:settlements), liar; read_bound=bound, cells=ROSTER))
    @test occursin("known_date of row 1 is 2020-01-02", msg)
    sealed = write_boundary(dir, "sealed", :settlements, settle; read_bound=Q4, seal="2019-12-31")
    @test occursin("seal 2019-12-31", refused_with(() -> read_boundary(tiny_spec(:settlements), sealed;
                                                                        read_bound=bound, cells=ROSTER)))
    later = write_boundary(dir, "later", :settlements, settle; read_bound="2020-04-01")
    msg = refused_with(() -> read_boundary(tiny_spec(:settlements), later; read_bound=bound, cells=ROSTER))
    @test occursin("2020-04-01", msg) && occursin("2020-01-01", msg)
    ok = write_boundary(dir, "ok", :settlements, settle; read_bound=Q4)
    @test read_boundary(tiny_spec(:settlements), ok; read_bound=bound, cells=ROSTER).rows == 1
    # a planned settlement past the bound is accepted and stays pending (a run over 2019Q4 only)
    files = filter(kv -> endswith(kv.first, "q4"), case7_files(dir; read_bound=Q4))
    @test DskitChain.read_manifest(files["forecasts_q4"]).date_max == Date("2019-12-31")
    path, _ = chain_config(dir, files; read_bound=Q4)
    result = run_chain_task(path)
    @test result["settled"] == 1 && result["pending_at_end"] == 3 && result["last_cutoff"] == 4
    planned = DskitChain.read_boundary(tiny_spec(:forecasts), files["forecasts_q4"]; read_bound=bound, cells=ROSTER)
    @test planned.columns[:settle_date][3] == Date("2020-01-02") && planned.columns[:origin_date][3] == Date("2019-12-30")
end

@testset "files 3: schema" begin
    dir = mktempdir()
    good = forecast_columns(CASE7_FORECASTS[1:2])
    spec, bound = tiny_spec(:forecasts), Date("2020-04-01")
    readit(p) = read_boundary(spec, p; read_bound=bound, cells=ROSTER)
    @test readit(write_boundary(dir, "good", :forecasts, good)).rows == 2
    @test occursin("undeclared", refused_with(() -> readit(write_boundary(dir, "extra", :forecasts, merge(good, (note=["x", "y"],))))))
    nolevel = Base.structdiff(good, NamedTuple{(:level,)})
    @test occursin("level", refused_with(() -> readit(write_boundary(dir, "nolevel", :forecasts, nolevel))))
    text = merge(good, (scale=["0.1", "0.2"],))
    @test occursin("scale", refused_with(() -> readit(write_boundary(dir, "text", :forecasts, text))))
    other = merge(good, (reason=["issued", "other"],))
    @test occursin("other", refused_with(() -> readit(write_boundary(dir, "other", :forecasts, other))))
    roster = write_boundary(dir, "roster", :forecasts, good; cells=["A", "C"])
    @test occursin("[\"A\", \"C\"]", refused_with(() -> readit(roster)))
end

@testset "files 4: check_chain names the id" begin
    c = Tiny.CHAIN
    tables = (forecasts=:forecasts, settlements=:settlements, sessions=:sessions, books=(:offers,))
    sizes = Dict(:G => 2, :Q => 3, :K => 1)
    @test check_chain(c, tables, TINY_NAMES, sizes) === nothing
    function with_settlements(f)
        boundary = Tuple(b.id === :settlements ? f(b) : b for b in c.boundary)
        return ChainSpec(c.name, c.hash, c.state, c.steps, boundary, c.sizes, c.limits)
    end
    respec(b, fields) = BoundarySpec(b.id, b.keys, b.date_fields, b.bounded_date_fields, fields, b.dispositions)
    noknown = with_settlements(b -> respec(b, Tuple(f for f in b.fields if first(f) !== :known_session)))
    @test occursin("known_session", refused_with(() -> check_chain(noknown, tables, TINY_NAMES, sizes)))
    floaty = with_settlements(b -> respec(b, Tuple(first(f) === :origin ? (:origin => Float64) : f for f in b.fields)))
    @test occursin("origin", refused_with(() -> check_chain(floaty, tables, TINY_NAMES, sizes)))
    wrong = merge(TINY_NAMES, (counters=:pending,))
    @test occursin("names.counters", refused_with(() -> check_chain(c, tables, wrong, sizes)))
    @test occursin("Q", refused_with(() -> check_chain(c, tables, TINY_NAMES, merge(sizes, Dict(:Q => 4)))))
    msg = refused_with(() -> check_chain(c, tables, TINY_NAMES, merge(sizes, Dict(:K => 5))))
    @test occursin("K", msg) && occursin("at most 4", msg)
end

"""The tables of the case 7 files, read under 2020-04-01, as `Ticks` takes them."""
function case7_tables(dir; files=case7_files(dir), sessions=nothing)
    bound = Date("2020-04-01")
    group(prefix) = DskitChain.concat_tables(tiny_spec(Symbol(prefix)),
        [read_boundary(tiny_spec(Symbol(prefix)), p; read_bound=bound, cells=ROSTER)
         for (k, p) in sort!(collect(files)) if startswith(k, prefix)])
    st = sessions === nothing ? group("sessions") : sessions
    return (forecasts=group("forecasts"), settlements=group("settlements"), sessions=st,
            books=Dict(:offers => group("offers")))
end

case7_ticks(tables) = Ticks(tables; periods=[:quarter], cells=2, solve_every=5, solve_offset=5)

@testset "files 5, 6 and 10: ticks, sessions and book tables" begin
    dir = mktempdir()
    ticks = collect(case7_ticks(case7_tables(dir)))
    @test [t.next for t in ticks] == 1:8 && [t.date for t in ticks] == CAL
    @test [t.solve for t in ticks] == [s == 5 for s in 1:8]
    @test [:quarter in t.period_starts for t in ticks] == [s in (1, 5) for s in 1:8]
    @test [length(t.settlements) for t in ticks] == [0, 0, 0, 1, 1, 1, 1, 0]
    @test ticks[5].settlements[1].dstar == 5 && ticks[5].settlements[1].origin == 2
    @test length(ticks[5].tables[:offers]) == 2 && all(r.session == 5 for r in ticks[5].tables[:offers])
    @test all(isempty(t.tables) for t in ticks if t.next != 5)
    # session checks: a gap, and a date that does not increase
    spec = tiny_spec(:sessions)
    gap = read_boundary(spec, write_boundary(dir, "gap", :sessions, session_columns([1, 2, 4]));
                        read_bound=Date("2020-04-01"), cells=ROSTER)
    @test occursin("jump from 2 to 4", refused_with(() -> case7_ticks(case7_tables(dir; sessions=gap))))
    same = read_boundary(spec, write_boundary(dir, "same", :sessions, session_columns(1:2; dates=[CAL[1], CAL[1]]));
                         read_bound=Date("2020-04-01"), cells=ROSTER)
    @test occursin("not after", refused_with(() -> case7_ticks(case7_tables(dir; sessions=same))))
    # a repeated settlement row in a file refuses naming (1, 1), before any step runs
    doubled = [(1, 1, 91.9282, 4); [(a, 1, CASE7_OUTCOMES[a], a + 3) for a in 1:4]]
    twice = case7_files(mktempdir(); settlements=doubled)
    msg = refused_with(() -> case7_ticks(case7_tables(dir; files=twice)))
    @test occursin("(1, 1)", msg)
    d2 = mktempdir()
    path, out = chain_config(d2, case7_files(d2; settlements=doubled))
    @test occursin("(1, 1)", refused_with(() -> run_chain_task(path)))
    @test !isdir(joinpath(out, "checkpoints")) && !isdir(joinpath(out, DskitChain.RECORD_DIR))
end

@testset "files 5b: a row within read_bound but ahead of its session refuses" begin
    dir = mktempdir()
    bound = Date("2020-04-01")
    load(id, stem, columns) = read_boundary(tiny_spec(id), write_boundary(dir, stem, id, columns);
                                            read_bound=bound, cells=ROSTER)
    base = case7_tables(dir)
    ahead(stem, settle) = merge(base, (settlements=load(:settlements, stem, settle),))
    cols = settlement_columns([(a, 1, CASE7_OUTCOMES[a], a + 3) for a in 1:4])
    # a settle_date after known_date, both before read_bound
    late_date = merge(cols, (settle_date=Date[CAL[8], cols.settle_date[2:end]...],))
    msg = refused_with(() -> case7_ticks(ahead("late_date", late_date)))
    @test occursin("settle_date", msg) && occursin("known_date", msg) && occursin("(1, 1)", msg)
    # a settle_session after known_session
    late_session = merge(cols, (settle_session=Int64[7, cols.settle_session[2:end]...],))
    msg = refused_with(() -> case7_ticks(ahead("late_session", late_session)))
    @test occursin("settle_session", msg) && occursin("known_session", msg)
    # a settlement equal to its known date is accepted
    same_day = merge(cols, (settle_session=copy(cols.known_session), settle_date=copy(cols.known_date)))
    @test length(collect(case7_ticks(ahead("same_day", same_day)))) == 8
    # a book row dated after its session's date
    offers = offer_columns([3, 5, 7])
    later = merge(offers, (session_date=Date[CAL[5], offers.session_date[2:end]...],))
    msg = refused_with(() -> case7_ticks(merge(base, (books=Dict(:offers => load(:offers, "off_late", later)),))))
    @test occursin("offers", msg) && occursin("session_date", msg) && occursin("session 3", msg)
    # a book row dated before its session's date is accepted
    earlier = merge(offers, (session_date=Date[CAL[1], offers.session_date[2:end]...],))
    @test length(collect(case7_ticks(merge(base, (books=Dict(:offers => load(:offers, "off_early", earlier)),))))) == 8
    # a book row whose session the sessions table lacks refuses, even at a non-solve session
    orphan = merge(offers, (session=Int64[9, offers.session[2:end]...],))
    msg = refused_with(() -> case7_ticks(merge(base, (books=Dict(:offers => load(:offers, "off_orphan", orphan)),))))
    @test occursin("offers", msg) && occursin("session 9", msg) && occursin("lacks", msg)
end

@testset "files 10b: a solve session's book rows keep table order when sessions interleave" begin
    dir = mktempdir()
    offers = offer_columns([5, 3, 7])  # rows (5, 1), (5, 2), (3, 1), (3, 2), (7, 1), (7, 2)
    perm = [1, 3, 2, 4, 5, 6]          # session 5's rows split by a session 3 row
    mixed = NamedTuple{keys(offers)}(Tuple(v[perm] for v in values(offers)))
    table = read_boundary(tiny_spec(:offers), write_boundary(dir, "off_mixed", :offers, mixed);
                          read_bound=Date("2020-04-01"), cells=ROSTER)
    ticks = collect(case7_ticks(merge(case7_tables(dir), (books=Dict(:offers => table),))))
    rows = ticks[5].tables[:offers]
    @test [r.cell for r in rows] == [1, 2] && [r.cost for r in rows] ≈ [5.1, 5.2]
    @test rows == [DskitChain.table_row(table, j) for j in 1:table.rows if table.columns[:session][j] == 5]
    @test all(isempty(t.tables) for t in ticks if t.next != 5)
end

@testset "files 7: resume" begin
    whole_dir = mktempdir()
    path, _ = chain_config(whole_dir, case7_files(whole_dir))
    whole = run_chain_task(path)
    dir = mktempdir()
    files = case7_files(dir)
    path, out = chain_config(dir, files)
    stopped = run_chain_task(path; stop_after=5)
    @test stopped["last_cutoff"] == 5 && stopped["pending_at_end"] == 3
    path, _ = chain_config(dir, files; resume=true)
    resumed = run_chain_task(path)
    @test resumed["resumed_from"] == 5 && resumed["digest"] == whole["digest"]
    @test resumed["record_index_sha256"] == whole["record_index_sha256"]
    rows = read_record(joinpath(out, DskitChain.RECORD_DIR); sha256=resumed["record_index_sha256"],
                       read_bound="2020-04-01", through=8)
    @test [round(r.w; digits=4) for r in rows] == [0.2, 0.4, 0.45, 0.8]
    @test resumed["settled"] == 4
    # case 7b stopped after cutoff 4: the held (2, B) row is restored
    held = [CASE7_FORECASTS; normal_row(2, 2, 0, 0, 0, 0; reason="no_inputs"); normal_row(5, 1, 100, 0.1, 0, 1)]
    sett = [[(a, 1, CASE7_OUTCOMES[a], a + 3) for a in 1:4]; (2, 2, 50.0, 5)]
    d7b = mktempdir()
    f7b = case7_files(d7b; forecasts=held, settlements=sett)
    path, out7b = chain_config(d7b, f7b)
    run_chain_task(path; stop_after=4)
    meta = (config_hash="a"^64, declaration_hash=Tiny.CHAIN.hash,
            state_type=typeof(Tiny.initial_state(Dict(:G => 2, :Q => 3))))
    at4 = DskitChain.load_state(DskitChain.checkpoint_dir(out7b, 4), Tiny.CHAIN, meta)
    @test at4.state.pending.rows[(2, 2)].reason == "no_inputs" && isempty(at4.state.pending.rows[(2, 2)].weights)
    @test isnan(at4.state.pending.rows[(2, 2)].level)
    path, _ = chain_config(d7b, f7b; resume=true)
    r7b = run_chain_task(path)
    @test r7b["settled"] == 4 && r7b["skipped_unissued"] == Dict("no_inputs" => 1)
    # a checkpoint without its pending file refuses
    rm(joinpath(DskitChain.checkpoint_dir(out7b, 8), "pending.arrow"))
    @test occursin("pending", refused_with(() -> run_chain_task(path)))
    # resume with zeta 3 (a different config, so a different hash) refuses
    path, _ = chain_config(dir, files; resume=true, zeta=3, hash="c"^64)
    @test occursin("config hash", refused_with(() -> run_chain_task(path; hash="c"^64)))
end

@testset "files 8 and 9: segments and the dated index" begin
    dir = mktempdir()
    path, out = chain_config(dir, case7_files(dir))
    result = run_chain_task(path)
    record = joinpath(out, DskitChain.RECORD_DIR)
    sha = result["record_index_sha256"]
    map4 = DskitJuMP.arrow_table("map-4", read(joinpath(record, "map-4.arrow")))
    @test map4.stamped_at == [4, 4] && map4.cell == [1, 2]
    @test collect(map4.values[1]) ≈ [0.5, 0.666667, 0.833333] atol = 1e-6
    write(joinpath(record, "record-7.arrow"), UInt8[0, 1, 2])
    @test length(read_record(record; sha256=sha, read_bound="2020-04-01", through=5)) == 2
    index = read_index(record; sha256=sha)
    doc = DskitChain.index_doc(index)
    @test doc["read_bound"] == "2020-04-01" && doc["seal"] == SEAL && doc["table"] == "joint_record"
    @test doc["date_range"] == Dict("min" => "2019-12-26", "max" => "2020-01-07")
    @test length(index.sessions) == 8 && Dict(index.sessions)[4] == Date("2019-12-31")
    @test [s.session for s in index.segments] == [4, 5, 6, 7] && length(index.map_segments) == 8
    @test doc["config_hash"] == "a"^64 && doc["declaration_hash"] == Tiny.CHAIN.hash && doc["cells"] == ROSTER
    msg = refused_with(() -> read_record(record; sha256=sha, read_bound=Q4, through=4))
    @test occursin("2020-04-01", msg) && occursin("2020-01-01", msg)
    # a hand-edited copy written under 2020-01-01
    copydir = mktempdir()
    cp(record, copydir; force=true)
    early = merge(doc, Dict{String,Any}("read_bound" => Q4))
    esha = DskitChain.write_json_atomic(joinpath(copydir, DskitChain.RECORD_INDEX), early)
    msg = refused_with(() -> read_record(copydir; sha256=esha, read_bound=Q4, through=5))
    @test occursin("session 5", msg) && occursin("2020-01-02", msg)
    @test length(read_record(copydir; sha256=esha, read_bound=Q4, through=4)) == 1
    # a copy without the entry for session 4
    gap = merge(doc, Dict{String,Any}("sessions" => [e for e in doc["sessions"] if e["session"] != 4]))
    gsha = DskitChain.write_json_atomic(joinpath(copydir, DskitChain.RECORD_INDEX), gap)
    @test occursin("session 4", refused_with(() -> read_record(copydir; sha256=gsha, read_bound="2020-04-01", through=4)))
    # read_bound has no default
    err = try read_record(record; sha256=sha, through=4); nothing catch e; e end
    @test err isa UndefKeywordError || err isa MethodError
    # the record rows name sessions through the kernel's row field `a`
    @test :a in fieldnames(eltype(Tiny.initial_state(Dict(:G => 2, :Q => 3)).H.rows))
    # a segment is never written from an undated tick
    state = Tiny.initial_state(Dict(:G => 2, :Q => 3))
    idx = RecordIndex("a"^64, Tiny.CHAIN.hash, Date("2020-04-01"), Date(SEAL), ROSTER)
    undated = DskitChain.Tick(0, 1, [], [])
    @test occursin("no date", refused_with(() -> write_segments!(idx, mktempdir(), undated, state, TINY_NAMES)))
end

@testset "files 12: a later outcome leaves the digest at cutoff 6 unchanged" begin
    digests(outcome4) = begin
        dir = mktempdir()
        sett = [(a, 1, a == 4 ? outcome4 : CASE7_OUTCOMES[a], a + 3) for a in 1:4]
        path, out = chain_config(dir, case7_files(dir; settlements=sett))
        run_chain_task(path)
        [DskitJuMP.parse_json(read(joinpath(DskitChain.checkpoint_dir(out, t), DskitChain.CHECKPOINT_MANIFEST),
                                   String))["digest"] for t in (6, 7)]
    end
    base, changed = digests(CASE7_OUTCOMES[4]), digests(50.0)
    @test base[1] == changed[1] && base[2] != changed[2]
end

@testset "checkpoint containers round-trip" begin
    dir = mktempdir()
    state = run_case7().state
    for spec in Tiny.CHAIN.state
        c = getfield(state, spec.id)
        p = joinpath(dir, "$(spec.id).arrow")
        DskitChain.save(c, p)
        back = DskitChain.load(typeof(c), p)
        @test typeof(back) == typeof(c)
        for f in fieldnames(typeof(c))
            @test isequal(getfield(back, f), getfield(c, f))
        end
    end
    empty_state = Tiny.initial_state(Dict(:G => 2, :Q => 3))
    for spec in Tiny.CHAIN.state
        c = getfield(empty_state, spec.id)
        p = joinpath(dir, "empty-$(spec.id).arrow")
        DskitChain.save(c, p)
        @test isequal(getfield(DskitChain.load(typeof(c), p), 1), getfield(c, 1))
    end
end

# --- copula tasks (ADR-0331 amendment 1, U4) --------------------------------------------------

using DskitCopulas: DskitCopulas

"""The terms table and manifest under `out`."""
terms_of(out) = (DskitJuMP.arrow_table("copula_terms", read(joinpath(out, "copula_terms.arrow"))),
                 DskitJuMP.parse_json(read(joinpath(out, "copula_terms.json"), String)))

@testset "copula_terms 9: the session bound" begin
    dir = mktempdir()
    index = copula_record(joinpath(dir, "record"))
    # the segment of session 8 holds invalid bytes; known_through 7 never opens it
    write(joinpath(dir, "record", "record-8.arrow"), UInt8[0, 1, 2])
    folds = [Dict{String,Any}("id" => 1, "fit_cutoff" => 6, "score_cutoff" => 7),
             Dict{String,Any}("id" => 2, "fit_cutoff" => 5, "score_cutoff" => 7)]
    path, out = copula_terms_config(dir, index; folds)
    result = run_named_task("copula_terms", path)
    terms, manifest = terms_of(out)
    fits = DskitJuMP.parse_json(read(joinpath(out, "fits.json"), String))
    fold1 = only(f for f in fits["fits"] if f["fold"] == 1)
    # fit_cutoff 6 reads rows appended at or before 6: origin 5's B (appended at 7) is not used
    @test fold1["coverage"] == [4]
    @test fold1["side_counts"]["upper"] == [2, 3]
    @test haskey(fold1, "effective_shrinkage") && haskey(fold1, "prior_only_pairs") && haskey(fold1, "clipped_pits")
    @test !isempty(fold1["exceedance"]) && fold1["exceedance"][1]["level"] == 0.1
    # the same fit directly: known_at is the segment's cutoff
    records = [(origin=a, coordinate=ROSTER[g], known_at=at, pit=w) for (a, g, w, at) in COPULA_ROWS if at <= 7]
    direct = DskitCopulas.fit_copula(records, 6, ROSTER; score_pairs=[(1, 2)], min_overlap=2, shrinkage=0.2,
                                     eigen_floor=0.01, df_grid=[4, 8], epsilon=1e-6,
                                     family=DskitCopulas.SelectedDf(), overlap_pseudocount=0)
    scored = DskitCopulas.score_copula(direct.model, records, 7; origin_terms=true)
    rows1 = [i for i in eachindex(terms.fold) if terms.fold[i] == 1]
    @test terms.origin[rows1] == [6]
    @test terms.full[rows1] == [only(scored.origin_terms).full]
    @test terms.pair[rows1] == [only(scored.origin_terms).pair]
    @test fold1["df"] == direct.model.df
    # fold 2 scores origins 5 (B late, at 7) and 6
    rows2 = [i for i in eachindex(terms.fold) if terms.fold[i] == 2]
    @test terms.origin[rows2] == [5, 6] && terms.cells[rows2] == [2, 2]
    # every origin_date is the index's date of its origin
    dates = Dict(read_index(dirname(index); sha256=DskitChain.file_sha256(index)).sessions)
    @test all(terms.origin_date[i] == dates[terms.origin[i]] for i in eachindex(terms.origin))
    @test terms.origin_date[rows2] == Date.(["2020-01-02", "2020-01-03"])
    @test dates[1] == Date("2019-12-26")
    @test eltype(terms.candidate) == String && all(==("t"), terms.candidate)
    @test manifest["table"] == "copula_terms" && manifest["rows"] == length(terms.fold)
    @test manifest["sha256"] == DskitChain.file_sha256(joinpath(out, "copula_terms.arrow"))
    @test manifest["record_index_sha256"] == DskitChain.file_sha256(index)
    @test manifest["read_bound"] == "2020-04-01" && manifest["seal"] == SEAL
    @test manifest["date_range"] == Dict("min" => "2020-01-02", "max" => "2020-01-03")
    @test result["rows"] == length(terms.fold) && result["terms_sha256"] == manifest["sha256"]
    # an index sha256 mismatch refuses
    bad = DskitJuMP.parse_json(read(path, String))
    bad["settings"]["record"]["sha256"] = "0"^64
    bad["boundary"]["files"]["record"]["sha256"] = "0"^64
    write(path, DskitJuMP.JSON.json(bad))
    @test occursin("sha256", refused_with(() -> run_named_task("copula_terms", path)))
    # a fold scoring past known_through refuses
    path, _ = copula_terms_config(mktempdir(), index;
                                  folds=[Dict{String,Any}("id" => 1, "fit_cutoff" => 6, "score_cutoff" => 8)])
    @test occursin("known_through", refused_with(() -> run_named_task("copula_terms", path)))
end

@testset "copula_terms 10: the date bound" begin
    Q4 = "2020-01-01"
    dir = mktempdir()
    record_a = copula_record(joinpath(dir, "a"))
    record_b = copula_record(joinpath(dir, "b"); read_bound=Q4, sessions=1:4)
    early_fold = [Dict{String,Any}("id" => 1, "fit_cutoff" => 3, "score_cutoff" => 4)]
    # record A under read_bound 2020-01-01, called directly with a matching launch.json
    run_dir = mktempdir()
    path, out = copula_terms_config(run_dir, record_a; read_bound=Q4, known_through=7)
    msg = refused_with(() -> run_named_task("copula_terms", path))
    @test occursin("2020-04-01", msg) && occursin(Q4, msg)
    @test !isfile(joinpath(out, "copula_terms.arrow")) && !isfile(joinpath(out, "copula_terms.json"))
    # known_through 4: every row it would open is dated before 2020-01-01, and it still refuses
    path, out = copula_terms_config(mktempdir(), record_a; read_bound=Q4, known_through=4, folds=early_fold)
    msg = refused_with(() -> run_named_task("copula_terms", path))
    @test occursin("2020-04-01", msg) && occursin(Q4, msg)
    @test !isfile(joinpath(out, "copula_terms.arrow"))
    # a copy of record A's index edited to read_bound 2020-01-01, known_through 5: session 5 refuses
    edited = joinpath(dir, "edited")
    cp(dirname(record_a), edited)
    doc = DskitChain.index_doc(read_index(dirname(record_a); sha256=DskitChain.file_sha256(record_a)))
    DskitChain.write_json_atomic(joinpath(edited, DskitChain.RECORD_INDEX), merge(doc, Dict{String,Any}("read_bound" => Q4)))
    path, _ = copula_terms_config(mktempdir(), joinpath(edited, DskitChain.RECORD_INDEX); read_bound=Q4,
                                  known_through=5, folds=early_fold)
    msg = refused_with(() -> run_named_task("copula_terms", path))
    @test occursin("session 5", msg) && occursin("2020-01-02", msg)
    # a record not listed under boundary.files refuses
    path, _ = copula_terms_config(mktempdir(), record_b; read_bound=Q4, known_through=4, folds=early_fold, listed=false)
    @test refusal_of(() -> run_named_task("copula_terms", path)).kind == "record_not_listed"
    # listed under another sha256 also refuses
    path, _ = copula_terms_config(mktempdir(), record_b; read_bound=Q4, known_through=4, folds=early_fold)
    doc = DskitJuMP.parse_json(read(path, String))
    doc["boundary"]["files"]["record"]["sha256"] = "1"^64
    write(path, DskitJuMP.JSON.json(doc))
    @test refusal_of(() -> run_named_task("copula_terms", path)).kind == "record_not_listed"
    # record B under 2020-01-01 runs
    path, out = copula_terms_config(mktempdir(), record_b; read_bound=Q4, known_through=4, folds=early_fold)
    run_named_task("copula_terms", path)
    terms, manifest = terms_of(out)
    @test manifest["read_bound"] == Q4 && manifest["record_index_sha256"] == DskitChain.file_sha256(record_b)
    @test Date(manifest["date_range"]["max"]) <= Date("2019-12-31")
    @test terms.origin == [3]
    # record B under 2020-04-01 also runs: a record written under an earlier bound may be read later
    path, out = copula_terms_config(mktempdir(), record_b; read_bound="2020-04-01", known_through=4, folds=early_fold)
    run_named_task("copula_terms", path)
    @test terms_of(out)[2]["read_bound"] == "2020-04-01"
end

@testset "copula_terms: families, settings and refusals" begin
    dir = mktempdir()
    index = copula_record(joinpath(dir, "record"))
    candidates = [copula_candidate(id="t8", family=Dict{String,Any}("id" => "fixed", "df" => 8)),
                  copula_candidate(id="gauss", family=Dict{String,Any}("id" => "gaussian")),
                  copula_candidate(id="ind", family=Dict{String,Any}("id" => "independence")),
                  copula_candidate(id="k3", overlap_pseudocount=3)]
    path, out = copula_terms_config(dir, index; candidates)
    run_named_task("copula_terms", path)
    fits = Dict(f["candidate"] => f for f in DskitJuMP.parse_json(read(joinpath(out, "fits.json"), String))["fits"])
    @test fits["t8"]["df"] == 8 && fits["gauss"]["df"] === nothing && fits["ind"]["df"] === nothing
    @test fits["ind"]["effective_shrinkage"] == 1.0
    terms, _ = terms_of(out)
    ind = [i for i in eachindex(terms.candidate) if terms.candidate[i] == "ind"]
    @test all(abs(terms.full[i]) < 1e-12 for i in ind)
    @test DskitChain.family_from(Dict{String,Any}("id" => "fixed", "df" => 8)) == DskitCopulas.FixedDf(8)
    for bad in (Dict{String,Any}("id" => "student"), Dict{String,Any}("id" => "fixed"),
                Dict{String,Any}("id" => "selected", "df" => 4), "selected")
        @test refusal_of(() -> DskitChain.family_from(bad)).kind == "bad_config"
    end
    # the optional repair (ADR-0331 amendment 3): absent is the uniform shrink, named it is the projection
    @test DskitChain.repair_from(Dict{String,Any}("id" => "nearest_correlation")) isa DskitCopulas.NearestCorrelation
    @test DskitChain.repair_from(Dict{String,Any}("id" => "uniform_shrink")) isa DskitCopulas.UniformShrink
    for bad in (Dict{String,Any}("id" => "higham"), Dict{String,Any}("id" => "nearest_correlation", "tolerance" => 1),
                "nearest_correlation")
        @test refusal_of(() -> DskitChain.repair_from(bad)).kind == "bad_config"
    end
    cells = ["A", "B"]
    @test DskitChain.candidate_from(DskitJuMP.parse_json(DskitJuMP.JSON.json(copula_candidate())), cells, "c").options.repair isa DskitCopulas.UniformShrink
    named = DskitJuMP.parse_json(DskitJuMP.JSON.json(copula_candidate(repair=Dict{String,Any}("id" => "nearest_correlation"))))
    @test DskitChain.candidate_from(named, cells, "c").options.repair isa DskitCopulas.NearestCorrelation
    p, out = copula_terms_config(mktempdir(), index;
                                 candidates=[copula_candidate(repair=Dict{String,Any}("id" => "nearest_correlation"))])
    run_named_task("copula_terms", p)
    fitted = DskitJuMP.parse_json(read(joinpath(out, "fits.json"), String))["fits"][1]
    @test fitted["repair_method"] == "nearest_correlation" && fitted["effective_shrinkage"] == 0.2
    @test haskey(fitted, "projection_iterations") && haskey(fitted, "projection_change")
    # an unknown settings key and a cell outside the record's roster refuse
    for edit in (doc -> doc["settings"]["extra"] = 1, doc -> doc["settings"]["cells"] = ["A", "Z"],
                 doc -> doc["settings"]["candidates"][1]["score_pairs"] = [["A", "Z"]],
                 doc -> doc["settings"]["folds"][1]["fit_cutoff"] = 7)
        p, _ = copula_terms_config(mktempdir(), index)
        doc = DskitJuMP.parse_json(read(p, String))
        edit(doc)
        write(p, DskitJuMP.JSON.json(doc))
        @test refusal_of(() -> run_named_task("copula_terms", p)).kind == "bad_config"
    end
    # a fit the data cannot support refuses as a result, naming the fold and candidate
    p, _ = copula_terms_config(mktempdir(), index; candidates=[copula_candidate(min_overlap=6)])
    r = refusal_of(() -> run_named_task("copula_terms", p))
    @test r.kind == "copula" && occursin("fold 1", r.message) && occursin("candidate t", r.message)
end

# --- the rank record fixture and copula_scenarios (ADR-0331 amendment 2) -----------------------

"""The table `table` and its manifest under `out`."""
table_of(out, table) = (DskitJuMP.arrow_table(table, read(joinpath(out, "$(table).arrow"))),
                        DskitJuMP.parse_json(read(joinpath(out, "$(table).json"), String)))

"""The fixture's rows as copula records and its index."""
function rank_fixture()
    sha = DskitChain.file_sha256(RANK_FIXTURE)
    rows = read_record(dirname(RANK_FIXTURE); sha256=sha, read_bound=RANK_BOUND, through=typemax(Int))
    return rows, read_index(dirname(RANK_FIXTURE); sha256=sha)
end

"""`doc` as the run config reads it (JSON lists as `Vector{Any}`)."""
as_read(doc) = DskitJuMP.parse_json(DskitJuMP.JSON.json(doc))

"""The fit `copula_scenarios` makes from `candidate` at `cutoff` over `cells` on the fixture, made directly."""
function direct_fit(candidate, cutoff; cells=RANK_CELLS)
    rows, index = rank_fixture()
    c = DskitChain.candidate_from(as_read(candidate), cells, "direct")
    return DskitCopulas.fit_copula(DskitChain.records_from(rows, index.cells), cutoff, cells;
                                   family=c.family, c.options...)
end

"""Every pair of `cells`, in order, as score_pairs."""
all_pairs(cells) = [[cells[i], cells[j]] for i in eachindex(cells) for j in (i + 1):lastindex(cells)]

"""The rows of a table's list column as a matrix."""
rows_matrix(column) = reduce(vcat, permutedims.(collect.(column)))

@testset "rank record fixture: index_doc and read_record round-trip a RankRecord record" begin
    rows, index = rank_fixture()
    @test DskitChain.index_doc(index) == DskitJuMP.parse_json(read(RANK_FIXTURE, String))
    @test index.cells == RANK_CELLS && isempty(index.map_segments)
    @test length(rows) == sum(s.rows for s in index.segments)
    @test all(r.a == r.appended_at && r.u == r.w && 0 < r.w < 1 for r in rows)
    @test Set(keys(Dict(index.sessions))) == Set(1:33) && first(index.sessions) == (1 => Date("2019-01-02"))
    # copula_terms runs end to end on it: fit at the first held-out session, score the held-out days
    folds = [Dict{String,Any}("id" => 1, "fit_cutoff" => 23, "score_cutoff" => 34)]
    candidates = [copula_candidate(min_overlap=5, score_pairs=[["A", "B"], ["A", "C"], ["B", "C"]])]
    path, out = copula_terms_config(mktempdir(), RANK_FIXTURE; read_bound=RANK_BOUND, known_through=34, folds,
                                    candidates, cells=RANK_CELLS, origin_before=34)
    run_named_task("copula_terms", path)
    terms, manifest = terms_of(out)
    @test terms.origin == collect(23:33) && manifest["seal"] == SEAL && manifest["read_bound"] == RANK_BOUND
end

@testset "copula_scenarios: the fit and its draws" begin
    candidate = copula_candidate(id="t5", min_overlap=5, family=Dict{String,Any}("id" => "fixed", "df" => 5),
                                 score_pairs=[["A", "B"], ["A", "C"], ["B", "C"]])
    path, out = copula_scenarios_config(mktempdir(); candidate, count=300, seed=7)
    result = run_named_task("copula_scenarios", path)
    draws, manifest = table_of(out, "copula_draws")
    dispersion, dmanifest = table_of(out, "copula_dispersion")
    fitted = direct_fit(candidate, 23)
    # the dispersion is fit_copula's, row by row in cells order
    @test dispersion.coordinate == RANK_CELLS
    @test reduce(vcat, permutedims.(collect.(dispersion.values))) == fitted.model.dispersion
    # the draws are sample_copula's on the stream of (seed, cutoff), one row per cell
    expected = DskitCopulas.sample_copula(DskitChain.cutoff_rng(7, 23), fitted.model, 300)
    @test draws.coordinate == RANK_CELLS && all(length(u) == 300 for u in draws.uniforms)
    @test reduce(vcat, permutedims.(collect.(draws.uniforms))) == expected
    @test all(0 < x < 1 && isfinite(x) for u in draws.uniforms for x in u)
    # both manifests carry the record, the bound, the draw settings, the fit fields and the versions
    sha = DskitChain.file_sha256(RANK_FIXTURE)
    for (m, table) in ((manifest, "copula_draws"), (dmanifest, "copula_dispersion"))
        @test m["table"] == table && m["rows"] == 3
        @test m["sha256"] == DskitChain.file_sha256(joinpath(out, "$(table).arrow"))
        @test m["record_index_sha256"] == sha && m["read_bound"] == RANK_BOUND && m["seal"] == SEAL
        @test m["cells"] == RANK_CELLS && m["cutoff"] == 23 && m["seed"] == 7 && m["count"] == 300
        @test m["candidate"] == "t5" && m["family"] == Dict("id" => "fixed", "df" => 5) && m["df"] == 5
        @test m["effective_shrinkage"] == fitted.diagnostics.effective_shrinkage
        @test m["raw_eigenmin"] == fitted.diagnostics.raw_eigenmin
        @test m["repair_method"] == "uniform_shrink"
        # the candidate's requested inputs (score_pairs are named by the config hash in the receipt)
        @test m["options"] == Dict("min_overlap" => 5, "shrinkage" => 0.2, "eigen_floor" => 0.01,
                                   "overlap_pseudocount" => 0, "df_grid" => [4, 8], "epsilon" => 1e-6)
        @test m["versions"]["julia"] == string(VERSION)
        @test m["versions"]["packages"]["DskitCopulas"] == string(pkgversion(DskitCopulas))
        @test haskey(m["versions"]["packages"], "Distributions")
    end
    @test result["draws_sha256"] == manifest["sha256"] && result["dispersion_sha256"] == dmanifest["sha256"]
    @test result["record_index_sha256"] == sha
    # the same seed repeats byte for byte; another seed or cutoff draws otherwise
    bytes = read(joinpath(out, "copula_draws.arrow"))
    again, out2 = copula_scenarios_config(mktempdir(); candidate, count=300, seed=7)
    run_named_task("copula_scenarios", again)
    @test read(joinpath(out2, "copula_draws.arrow")) == bytes
    for (seed, cutoff) in ((8, 23), (7, 24))
        p, o = copula_scenarios_config(mktempdir(); candidate, count=300, seed, cutoff)
        run_named_task("copula_scenarios", p)
        @test read(joinpath(o, "copula_draws.arrow")) != bytes
    end
    # the fit fields are fit_doc's: one helper serves both tasks
    parsed = DskitChain.candidate_from(as_read(candidate), RANK_CELLS, "c")
    fields = DskitChain.fit_fields(parsed, fitted)
    doc = DskitChain.fit_doc(1, parsed, fitted, [])
    @test all(doc[k] == v for (k, v) in fields) && all(manifest[k] == v for (k, v) in fields)
end

@testset "copula_scenarios: cells a subset or a permutation of the record's roster" begin
    full = direct_fit(copula_candidate(id="t5", min_overlap=5, family=Dict{String,Any}("id" => "fixed", "df" => 5),
                                       score_pairs=all_pairs(RANK_CELLS)), 23)
    for cells in (["C", "B", "A"], ["B", "C", "A"], ["C", "A"])
        candidate = copula_candidate(id="t5", min_overlap=5, family=Dict{String,Any}("id" => "fixed", "df" => 5),
                                     score_pairs=all_pairs(cells))
        path, out = copula_scenarios_config(mktempdir(); candidate, cells, count=50, seed=7)
        run_named_task("copula_scenarios", path)
        dispersion, manifest = table_of(out, "copula_dispersion")
        draws, _ = table_of(out, "copula_draws")
        fitted = direct_fit(candidate, 23; cells)
        # rows in cells order, each the coordinate's own: the fit over cells, and for a permutation
        # of the whole roster, the roster-order fit permuted
        @test dispersion.coordinate == cells && draws.coordinate == cells && manifest["cells"] == cells
        @test manifest["rows"] == length(cells)
        @test rows_matrix(dispersion.values) == fitted.model.dispersion
        @test rows_matrix(draws.uniforms) == DskitCopulas.sample_copula(DskitChain.cutoff_rng(7, 23), fitted.model, 50)
        if length(cells) == length(RANK_CELLS)
            p = indexin(cells, RANK_CELLS)
            @test rows_matrix(dispersion.values) ≈ full.model.dispersion[p, p]
        end
    end
end

@testset "copula_scenarios: the record is read through the cutoff only" begin
    # a record whose bound falls on session 25: a fit at 23 never opens a later session
    dir = mktempdir()
    record = joinpath(dir, "record")
    cp(dirname(RANK_FIXTURE), record)
    index = joinpath(record, DskitChain.RECORD_INDEX)
    doc = DskitJuMP.parse_json(read(index, String))
    bound = Dict(e["session"] => e["date"] for e in doc["sessions"])[25]
    doc["read_bound"] = bound
    write(index, DskitJuMP.JSON.json(doc))
    candidate = copula_candidate(min_overlap=5, score_pairs=all_pairs(RANK_CELLS))
    path, out = copula_scenarios_config(mktempdir(), index; candidate, read_bound=bound)
    run_named_task("copula_scenarios", path)
    dispersion, _ = table_of(out, "copula_dispersion")
    @test rows_matrix(dispersion.values) == direct_fit(candidate, 23).model.dispersion
    # a cutoff past the bound's session opens it and refuses, writing nothing
    for cutoff in (26, 34)
        path, out = copula_scenarios_config(mktempdir(), index; candidate, read_bound=bound, cutoff)
        r = refusal_of(() -> run_named_task("copula_scenarios", path))
        @test r !== nothing && r.kind == "bound" && occursin("read_bound", r.message)
        @test filter(f -> f != DskitChain.LAUNCH_RECEIPT, readdir(out)) == []
    end
end

@testset "copula_scenarios: independence, Gaussian and a cutoff past the last session" begin
    pairs = [["A", "B"], ["A", "C"], ["B", "C"]]
    path, out = copula_scenarios_config(mktempdir();
                                        candidate=copula_candidate(id="ind", min_overlap=5, score_pairs=pairs,
                                                                   family=Dict{String,Any}("id" => "independence")))
    run_named_task("copula_scenarios", path)
    dispersion, manifest = table_of(out, "copula_dispersion")
    @test reduce(vcat, permutedims.(collect.(dispersion.values))) == [1.0 0 0; 0 1.0 0; 0 0 1.0]
    @test manifest["df"] === nothing && manifest["effective_shrinkage"] == 1.0
    # the Gaussian control: df null, its dispersion fit_copula's
    gauss = copula_candidate(id="g", min_overlap=5, score_pairs=pairs, family=Dict{String,Any}("id" => "gaussian"))
    path, out = copula_scenarios_config(mktempdir(); candidate=gauss, cutoff=34)
    run_named_task("copula_scenarios", path)
    dispersion, manifest = table_of(out, "copula_dispersion")
    @test manifest["df"] === nothing && manifest["cutoff"] == 34
    @test reduce(vcat, permutedims.(collect.(dispersion.values))) == direct_fit(gauss, 34).model.dispersion
end

@testset "copula_scenarios: the refusal matrix writes nothing" begin
    outputs(out) = filter(f -> f != DskitChain.LAUNCH_RECEIPT, readdir(out))
    function refuses(kind; at=nothing, edit=identity, kw...)
        path, out = copula_scenarios_config(mktempdir(); kw...)
        doc = DskitJuMP.parse_json(read(path, String))
        edit(doc)
        write(path, DskitJuMP.JSON.json(doc))
        r = refusal_of(() -> run_named_task("copula_scenarios", path))
        @test r !== nothing && r.kind == kind
        at === nothing || @test r !== nothing && occursin(at, r.message)
        @test isempty(outputs(out))
    end
    # a cell not in the record's roster
    refuses("bad_config"; at="roster", cells=["A", "Z"],
            candidate=copula_candidate(min_overlap=5, score_pairs=[["A", "Z"]]))
    # count not an integer of at least 1, a bool, a float
    for count in (0, -1, true, 2.0, "10")
        refuses("bad_config"; at="settings.scenarios.count", count)
    end
    # seed not an integer cutoff_rng takes
    for seed in (-1, true, 1.5, nothing)
        refuses("bad_config"; at="settings.scenarios.seed", seed)
    end
    # cutoff below 2, past the last dated session + 1, or not an integer
    for cutoff in (1, 0, 35, true, 23.0)
        refuses("bad_config"; at="settings.cutoff", cutoff)
    end
    # unknown and missing keys
    refuses("bad_config"; edit=doc -> doc["settings"]["extra"] = 1)
    refuses("bad_config"; edit=doc -> delete!(doc["settings"], "scenarios"))
    refuses("bad_config"; edit=doc -> doc["settings"]["scenarios"]["batch"] = 1)
    refuses("bad_config"; at="settings.candidate", edit=doc -> delete!(doc["settings"]["candidate"], "epsilon"))
    # a record under a later bound than the reader's, a wrong sha256, an unlisted record
    refuses("bound"; read_bound="2019-02-15", launch_bound="2019-02-15")
    refuses("record_not_listed"; listed=false)
    refuses("record_not_listed"; edit=doc -> doc["settings"]["record"]["sha256"] = "0"^64)
    edited = mktempdir()
    cp(dirname(RANK_FIXTURE), joinpath(edited, "record"))
    write(joinpath(edited, "record", "record-5.arrow"), UInt8[0, 1, 2])
    path, out = copula_scenarios_config(mktempdir(), joinpath(edited, "record", DskitChain.RECORD_INDEX))
    @test refusal_of(() -> run_named_task("copula_scenarios", path)).kind == "bad_data"
    @test isempty(outputs(out))
    # a fit the data cannot support is a refusal naming the cutoff and candidate
    refuses("copula"; at="cutoff 4, candidate t", cutoff=4)
end

"""A copula_study config under `dir` (6 cells, 3 periods) and its launch receipt."""
function copula_study_config(dir; seed=5, horizon=2)
    out = joinpath(dir, "out")
    mkpath(out)
    cells = ["c$(i)" for i in 1:6]
    doc = Dict{String,Any}(
        "julia" => Dict("project" => "julia/DskitChain", "module" => "DskitChain"), "task" => "copula_study",
        "boundary" => Dict{String,Any}("read_bound" => "2020-01-01"), "outputs" => Dict("root" => "out"),
        "settings" => Dict{String,Any}(
            "seed" => seed,
            "geometry" => Dict{String,Any}("cells" => cells, "periods" => 3, "period_length" => 30,
                                           "warmup" => 60, "horizon" => horizon),
            "truth" => Dict{String,Any}("family" => Dict{String,Any}("id" => "fixed", "df" => 4), "rho" => 0.4),
            "candidates" => [copula_candidate(min_overlap=10, score_pairs=[["c1", "c2"], ["c3", "c4"], ["c5", "c6"]]),
                             copula_candidate(id="gauss", min_overlap=10, family=Dict{String,Any}("id" => "gaussian"),
                                              score_pairs=[["c1", "c2"], ["c3", "c4"], ["c5", "c6"]])]))
    path = joinpath(dir, "run.json")
    write(path, DskitJuMP.JSON.json(doc))
    write(joinpath(out, DskitChain.LAUNCH_RECEIPT),
          DskitJuMP.JSON.json(Dict("hash" => "a"^64, "read_bound" => "2020-01-01", "seal" => SEAL)))
    return path, out
end

@testset "copula_study 11: seeded synthetic panel, refit share, byte-identical rerun" begin
    dir = mktempdir()
    path, out = copula_study_config(dir)
    result = run_named_task("copula_study", path)
    for id in ("t", "gauss")
        share = result["refit_share"][id]
        @test 0 <= share <= 1
    end
    bytes = Dict(f => read(joinpath(out, f)) for f in ("copula_study_terms.arrow", "copula_study_terms.json", "study.json"))
    terms = DskitJuMP.arrow_table("copula_study_terms", bytes["copula_study_terms.arrow"])
    @test sort!(unique(terms.fold)) == [1, 2, 3]
    @test length(terms.origin) == 2 * 3 * 30
    @test all(==(6), terms.cells)
    again = run_named_task("copula_study", path)
    @test again == result
    @test all(read(joinpath(out, f)) == b for (f, b) in bytes)
    other, _ = copula_study_config(mktempdir(); seed=6)
    @test run_named_task("copula_study", other)["refit_share"] != result["refit_share"]
end

@testset "copula_study 11b: every horizon scores period_length origins per block" begin
    for horizon in (0, 1, 2)
        path, out = copula_study_config(mktempdir(); horizon=horizon)
        run_named_task("copula_study", path)
        terms = DskitJuMP.arrow_table("copula_study_terms", read(joinpath(out, "copula_study_terms.arrow")))
        for (id, fold) in Iterators.product(("t", "gauss"), 1:3)
            @test count(==(fold), [f for (f, c) in zip(terms.fold, terms.candidate) if c == id]) == 30
        end
        study = DskitJuMP.JSON.parsefile(joinpath(out, "study.json"))
        for id in ("t", "gauss")
            blocks = study["block_sums"][id]
            @test blocks["refit"][1] == blocks["frozen"][1]
        end
    end
end

# --- the solve-time kernels (ADR-0334 addendum 1, U5a) ------------------------------------------
# Every kernel below runs as the run loop runs it: `step!(Val(id), StateView(state, step), tick, env)`
# with `step` from the generated STEPS (`run_step`, `step_of`); no view is built on a hand-made step
# except through `without_read`, which removes one read of a generated step.

"""The sha256 of the two sign-test fixtures as committed in U5a; Python's test_chain_parity.py pins the same bytes (ADR-0332 section 9)."""
const SIGN_TEST_SHA256 = Dict("sign_test_parity.json" => "45be90cbdf3fe340c6866b587ba05c818d8d6b050d3cf5b7936d6466fc9badba",
                              "sign_test_selection.json" => "e281b694a94e883f416cff40da9a9037114a7b7820d0ba918a65c22370f74f4d")
const SELECTION = DskitJuMP.JSON.parsefile(joinpath(@__DIR__, "fixtures", "sign_test_selection.json"))["cases"]
selection(name) = only(c for c in SELECTION if c["name"] == name)
"""The rows of a selection case as joint-record rows (u = w)."""
case_rows(case) = [RecordRow((Int(r[1]), Int(r[2]), Float64(r[3]), Float64(r[3]))) for r in case["rows"]]

@testset "U5a 1: the sign test and its sample" begin
    for (name, digest) in SIGN_TEST_SHA256
        @test DskitChain.file_sha256(joinpath(@__DIR__, "fixtures", name)) == digest
    end
    for case in DskitJuMP.JSON.parsefile(joinpath(@__DIR__, "fixtures", "sign_test_parity.json"))["cases"]
        @test abs(sign_test_p(case["k"], case["n"]) - case["p"]) <= 1e-12
    end
    for case in SELECTION
        kept = centring_sample(case_rows(case), case["cell"], case["hmax"], case["m"])
        k = count(r -> r.w > 0.5, kept)
        @test [r.a for r in kept] == case["kept_origins"]
        @test length(kept) == case["n"] && k == case["k"]
        @test abs(sign_test_p(k, length(kept)) - case["p"]) <= 1e-12
    end
    # hand check of "forty": n = floor(40/5) = 8, origins 1 and 6 above 1/2, p = 2 (1 + 8 + 28)/256
    forty = case_rows(selection("forty"))
    kept = centring_sample(forty, 1, 5, 40)
    @test [r.a for r in kept] == [1, 6, 11, 16, 21, 26, 31, 36] && count(r -> r.w > 0.5, kept) == 2
    @test sign_test_p(2, 8) ≈ 2 * (1 + 8 + 28) / 256 atol = 1e-12
    # the rule is what decides: the latest 8 rows hold 7 upper values, positions 5, 10, ..., 40 hold 8
    ordered = sort([r for r in forty if r.g == 1]; by=r -> r.a)
    @test count(r -> r.w > 0.5, ordered[33:40]) == 7 && count(r -> r.w > 0.5, ordered[5:5:40]) == 8
    # order does not matter
    shuffled = forty[DskitChain.Random.randperm(DskitChain.Random.Xoshiro(3), length(forty))]
    @test [r.a for r in centring_sample(shuffled, 1, 5, 40)] == [r.a for r in kept]
    # through the kernel: cell 1 kept on "forty" (p 0.289), refused on "forty_shifted" (p 0.0078)
    for (name, centred) in (("forty", [1, 2]), ("forty_shifted", [2]))
        state = kernel_state(rows=[(r.a, r.g, r.w) for r in case_rows(selection(name))], counts=[40, 5], horizon=[5, 5])
        env = kernel_env()
        run_step(:centre, state, solve_tick(41), env)
        @test DskitChain.work(env.scratch, :centred) == centred
    end
    # M = 3 with hmax = 0: n = 0, p = 1, the cell is kept
    state = kernel_state(rows=[(1, 1, 0.9), (2, 1, 0.9), (3, 1, 0.9)], counts=[3, 0], horizon=[0, 0])
    env = kernel_env()
    run_step(:centre, state, solve_tick(5), env)
    @test DskitChain.work(env.scratch, :centred) == [1, 2]
    # 39 rows of cell 1 against M = 40 refuses, naming the cell
    short = [(r.a, r.g, r.w) for r in forty if !(r.g == 1 && r.a == 40)]
    state = kernel_state(rows=short, counts=[40, 5], horizon=[5, 5])
    r = refusal_of(() -> run_step(:centre, state, solve_tick(41), kernel_env()))
    @test r !== nothing && r.kind == "bad_data" && occursin("cell 1", r.message) && occursin("40", r.message)
end

"""The document's table at cutoff 10 as joint-record rows: (4, B) is known only at 11, so it is not in the record yet."""
const DOC_ROWS = [(1, 1, .15), (1, 2, .10), (2, 1, .72), (2, 2, .65), (3, 1, .25), (3, 2, .75), (4, 1, .82), (5, 1, .45)]

"""A state at cutoff 10 over `cells` with the document's rows plus `extra`, and a pending row of origin 10 per cell."""
function copula_state(; cells=2, extra=(), reasons=fill("issued", cells))
    rows = [DOC_ROWS; collect(extra)]
    counts = [count(r -> r[2] == g, rows) for g in 1:cells]
    state = kernel_state(; cells, rows, counts, horizon=fill(3, cells))
    for g in 1:cells
        put!(state.pending, (10, g), pending_row(reason=reasons[g]))
    end
    return state
end

"""Run steps 8a and 8 at cutoff 10; returns the environment."""
function centre_and_fit(state; settings=TINY_SETTINGS)
    env, tick = kernel_env(settings), solve_tick(10)
    run_step(:centre, state, tick, env)
    run_step(:copula, state, tick, env)
    return env
end

@testset "U5a 2: the copula step on the document's table, and the copula stop" begin
    env = centre_and_fit(copula_state())
    fit = DskitChain.work(env.scratch, :copula)
    @test fit.cells == [1, 2] && fit.model.dispersion[1, 2] ≈ 0.4 && fit.model.df == 4
    scores = Dict(c.df => c.score for c in fit.diagnostics.candidate_scores)
    @test [round(scores[df]; digits=5) for df in (4.0, 8.0, Inf)] == [0.17571, 0.15123, 0.13082]
    @test isempty(note_texts(env.notes, :solve))
    # a third cell holding one row: the fit stops, and steps 9 and the solve log it and return
    three = tiny_settings(; cells=["A", "B", "C"])
    state = copula_state(cells=3, extra=[(6, 3, .5)])
    env = centre_and_fit(state; settings=three)
    reason = DskitChain.work(env.scratch, :stopped)
    @test occursin("coordinate C has 1 origins", reason) && note_texts(env.notes, :copula) == ["no solve: $(reason)"]
    run_step(:scenarios, state, solve_tick(10), env)
    run_step(:solve, state, solve_tick(10), env)
    @test note_texts(env.notes, :scenarios) == ["no solve: $(reason)"] && note_texts(env.notes, :solve) == ["no solve: $(reason)"]
    @test !haskey(env.scratch.work, :values)
    # a cell whose only pending row of the current origin is held is not usable
    state = copula_state(cells=3, extra=[(6, 3, .5)], reasons=["issued", "issued", "no_inputs"])
    env = centre_and_fit(state; settings=three)
    @test DskitChain.work(env.scratch, :copula).cells == [1, 2] && !haskey(env.scratch.work, :stopped)
    # no usable cell at all stops too
    state = copula_state()
    empty!(state.pending.rows)
    env = centre_and_fit(state)
    @test occursin("no usable cell", DskitChain.work(env.scratch, :stopped))
    # without a stop, a missing working value still refuses, naming it
    for (id, name) in ((:scenarios, "copula"), (:solve, "values"))
        r = refusal_of(() -> run_step(id, copula_state(), solve_tick(10), kernel_env()))
        @test r !== nothing && r.kind == "work" && occursin(name, r.message)
    end
end

@testset "U5a 3: one scenario value, and a book of offers" begin
    pending = DskitChain.Keyed(Dict{Tuple{Int,Int},typeof(pending_row())}())
    put!(pending, (10, 1), pending_row(level=100.0, scale=0.1))
    values = DskitChain.scenario_values([0.35;;], [1], [0.2 0.8], [0.3, 0.7], pending, 10)
    @test values[1, 1] ≈ 100 * exp(0.1 * -0.2533471) atol = 1e-4
    @test round(values[1, 1]; digits=4) == 97.4984
    put!(pending, (9, 1), pending_row(level=200.0, scale=0.1))
    @test DskitChain.scenario_values([0.35;;], [1], [0.2 0.8], [0.3, 0.7], pending, 10) == values
    tick = solve_tick(10; tables=Dict{Symbol,Any}(:offers => [(session=10, cell=1, cost=95.0, size=3)]))
    pm = profit_matrix(LinearBook(:offers), DskitChain.ScenarioValues([1], values), tick)
    @test round(pm.profit[1, 1]; digits=4) == 2.4984 && pm.upper == [3]
    # the step itself: values for every usable cell and scenario, from the current origin's rows only
    env = centre_and_fit(copula_state())
    state = copula_state()
    put!(state.Gamma, 10, [0.25 0.5 0.75; 0.25 0.5 0.75])
    put!(state.pending, (9, 1), pending_row(level=200.0))
    run_step(:scenarios, state, solve_tick(10), env)
    drawn = DskitChain.work(env.scratch, :values)
    @test drawn.cells == [1, 2] && size(drawn.values) == (2, 4) && all(v -> 70 < v < 140, drawn.values)
end

@testset "U5a 4: the solve with a fixed book, and the cutoff's random stream" begin
    state, env = kernel_state(), kernel_env()
    DskitChain.put_work!(env.scratch, :values, DskitChain.ScenarioValues([1, 2], zeros(2, 4)))
    run_step(:solve, state, solve_tick(10), env)
    note = only(n for n in env.notes if n.step === :solve)
    @test note.fields["units"] == [9, 10] && note.fields["expected_gain"] ≈ 82.5 && note.fields["cvar"] ≈ 60.0
    @test DskitChain.work(env.scratch, :solution).units == [9, 10]
    fit = DskitChain.work(centre_and_fit(copula_state()).scratch, :copula)
    draw(seed, session) = DskitCopulas.sample_copula(DskitChain.cutoff_rng(seed, session), fit.model, 4)
    @test draw(11, 10) == draw(11, 10) && draw(11, 10) != draw(11, 11) && draw(11, 10) != draw(12, 10)
end

"""The settings of the envelope solve through the step: `program` with the log envelope at knots 0.1 to 1.9, beta 1."""
envelope_settings(program; profit=[[4000.0, -100.0, -100.0, -100.0]]) = tiny_settings(solve_doc(
    program=Dict{String,Any}("name" => program, "params" => Dict{String,Any}("alpha" => 0.75, "beta" => 1.0),
                             "data_builders" => Any["log_envelope"],
                             "data" => Dict{String,Any}("knots" => [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0,
                                                                     1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9]),
                             "outcome" => "scenario_wealth", "cash" => 1000),
    book=Dict{String,Any}("name" => "fixed", "contracts" => ["c1"], "profit" => profit, "upper" => [9])))

"""Run the solve step at cutoff 10 under `settings` (values injected); returns the environment."""
function solve_with(settings; solver_result=nothing)
    state, env = kernel_state(), kernel_env(settings)
    DskitChain.put_work!(env.scratch, :values, DskitChain.ScenarioValues([1], zeros(1, 4)))
    view = StateView(state, step_of(:solve))
    solver_result === nothing ? run_step(:solve, state, solve_tick(10), env) :
        DskitChain.solve!(view, solve_tick(10), env; solver_result)
    return env
end

@testset "U5a 5 and 6: the envelope program through the step, its guard, and a program without one" begin
    Conformance.register_declared_programs!()
    stub(name, data, params; options...) = (solution=Dict{String,Any}("units" => [1]), record=Dict{String,Any}("objective" => 0.0))
    results = Dict{String,Any}()
    for program in ("tiny_envelope", "scenario_envelope_wealth")
        note = only(n for n in solve_with(envelope_settings(program)).notes if n.step === :solve)
        @test note.fields["units"] == [1] && round(note.fields["objective"]; digits=6) == 0.081443
        @test round(note.fields["mean_log"]; digits=6) == 0.323339 && note.fields["beyond_knots"] == 1
        @test note.fields["guards"] == "passed" && occursin("guards: passed", note.text)
        ruin = only(n for n in solve_with(envelope_settings(program; profit=[fill(-1000.0, 4)])).notes if n.step === :solve)
        @test ruin.fields["units"] == [0]
        r = refusal_of(() -> solve_with(envelope_settings(program; profit=[fill(-960.0, 4)]); solver_result=stub))
        @test r !== nothing && r.kind == "solve_failed"
        program == "tiny_envelope" && @test occursin("floor_held", r.message)
        results[program] = (note.fields["units"], note.fields["objective"], ruin.fields["units"], r.kind)
    end
    @test results["tiny_envelope"][[1, 3, 4]] == results["scenario_envelope_wealth"][[1, 3, 4]]
    @test results["tiny_envelope"][2] ≈ results["scenario_envelope_wealth"][2] atol = 1e-9
    # a program without a guard completes and says so
    doc = solve_doc()
    doc["program"]["name"] = "unguarded"
    state, env = kernel_state(), kernel_env(tiny_settings(doc))
    DskitChain.put_work!(env.scratch, :values, DskitChain.ScenarioValues([1, 2], zeros(2, 4)))
    run_step(:solve, state, solve_tick(10), env)
    note = only(n for n in env.notes if n.step === :solve)
    @test note.fields["units"] == [9, 10] && note.fields["guards"] == "none" && occursin("guards: none", note.text)
end

"""`solve_doc()` with `settings.arms` set to `arms` (each a Dict of an arm's keys)."""
function arms_doc(arms...; doc=solve_doc())
    doc["arms"] = Any[Dict{String,Any}(a) for a in arms]
    return doc
end

"""The solve notes and the environment of one solve at cutoff 10 under `doc` (values injected)."""
function solve_notes(doc; cells=[1, 2])
    state, env = kernel_state(), kernel_env(tiny_settings(doc))
    DskitChain.put_work!(env.scratch, :values, DskitChain.ScenarioValues(cells, zeros(length(cells), 4)))
    run_step(:solve, state, solve_tick(10), env)
    return [n for n in env.notes if n.step === :solve], env
end

@testset "ADR-0338 2: arms on one profit matrix, and one program arm is today's solve" begin
    # compatibility: one program arm gives today's note and solution exactly
    today, env0 = solve_notes(solve_doc())
    one, env1 = solve_notes(arms_doc(Dict("name" => "scenario_mean_wealth", "program" => "scenario_mean_wealth")))
    @test length(one) == 1 && one[1].text == only(today).text && one[1].fields == only(today).fields
    sol0, sol1 = DskitChain.work(env0.scratch, :solution), DskitChain.work(env1.scratch, :solution)
    timeless(record) = Dict(k => v for (k, v) in record if k != "seconds")   # the solver's clock differs run to run
    @test sol1.units == sol0.units && sol1.outcome == sol0.outcome && timeless(sol1.record) == timeless(sol0.record)
    # case 4's book (c1 = [20, 20, 20, -40], c2 = [-5, -5, -5, 30], upper 10 each), alpha .75, beta .08, cash
    # 1000: at four scenarios the CVaR is the worst loss, so the cap is 80 and a unit gains 5 (c1), 3.75 (c2)
    notes, env = solve_notes(arms_doc(Dict("name" => "e_cvar", "program" => "scenario_mean_wealth"),
                                      Dict("name" => "e_cvar_scaled", "program" => "scenario_mean_wealth", "scale_beta" => 0.04),
                                      Dict("name" => "cash", "rule" => "cash"),
                                      Dict("name" => "equal", "rule" => "equal_risk"),
                                      Dict("name" => "greedy", "rule" => "greedy")))
    by = Dict(split(n.text, ":")[1] => n for n in notes)
    @test [split(n.text, ":")[1] for n in notes] == ["e_cvar", "e_cvar_scaled", "cash", "equal", "greedy"]
    @test by["e_cvar"].fields["units"] == [9, 10] && by["e_cvar"].fields["expected_gain"] ≈ 82.5
    # [9, 10] has worst loss 60; scaled to a cap of 40 the largest common scale is 8/10: [7, 8], loss 40
    s = by["e_cvar_scaled"].fields
    @test s["units"] == [7, 8] && s["solved_units"] == [9, 10] && s["scale_beta"] == 0.04
    @test s["expected_gain"] ≈ 65.0
    @test s["cvar"] ≈ 40.0
    @test s["guards"] == by["e_cvar"].fields["guards"] == "none"   # scenario_mean_wealth defines no guard of its own
    @test occursin("scaled to beta 0.04", by["e_cvar_scaled"].text)
    @test by["cash"].fields["units"] == [0, 0] && by["cash"].fields["expected_gain"] == 0.0 && by["cash"].fields["cvar"] == 0.0
    # equal risk: [10, 10] loses 100 > 80; k on both loses 10 k, so [8, 8], gain 8 (5 + 3.75) = 70
    @test by["equal"].fields["units"] == [8, 8] && by["equal"].fields["expected_gain"] ≈ 70.0 && by["equal"].fields["cvar"] ≈ 80.0
    params = Dict{String,Any}("alpha" => 0.75, "beta" => 0.08)
    profit = [20.0 20.0 20.0 -40.0; -5.0 -5.0 -5.0 30.0]
    greedy = DskitJuMP.rule_units(DskitJuMP.GreedyRule(), profit, fill(1000.0, 4), [10, 10], params)
    @test by["greedy"].fields["units"] == greedy && by["greedy"].fields["cvar"] <= 80.0 + 1e-9
    @test all(by[k].fields["rule"] == r for (k, r) in (("cash", "cash"), ("equal", "equal_risk"), ("greedy", "greedy")))
    @test all(by[k].fields["guards"] == "none" && !haskey(by[k].fields, "objective") for k in ("cash", "equal", "greedy"))
    # every arm is scored by the one recompute on the same data at the same alpha
    for n in notes
        o = DskitJuMP.scenario_outcome(profit, fill(1000.0, 4), n.fields["units"], 0.75)
        @test n.fields["cvar"] ≈ o.cvar && n.fields["expected_gain"] ≈ o.expected_gain && n.fields["w0"] == 1000.0
    end
    arms = DskitChain.work(env.scratch, :arms)
    @test [a.name for a in arms] == ["e_cvar", "e_cvar_scaled", "cash", "equal", "greedy"]
    @test DskitChain.work(env.scratch, :solution).units == [9, 10] && arms[3].units == [0, 0]
end

@testset "ADR-0338 2: a program arm takes only its own data and params; the arms' refusals" begin
    # beside the envelope program (data from log_envelope), the mean arm reads only its own fields and
    # params; at beta 1 (cap 1000) a unit of c1 = [4000, -100, -100, -100] gains 925 and loses at most
    # 100, so the mean arm takes the bound 9, while the envelope takes 1; both are scored with the knots
    doc = envelope_settings("scenario_envelope_wealth").program.config.doc["settings"]
    doc["arms"] = Any[Dict{String,Any}("name" => "envelope", "program" => "scenario_envelope_wealth"),
                      Dict{String,Any}("name" => "mean", "program" => "scenario_mean_wealth"),
                      Dict{String,Any}("name" => "greedy", "rule" => "greedy")]
    notes, _ = solve_notes(doc; cells=[1])
    @test [n.fields["units"] for n in notes] == [[1], [9], [9]]
    @test all(n.fields["beyond_knots"] isa Int for n in notes)
    # refusals at start, naming the arm
    bad = ((Any[], "bad_config", "settings.arms"),
           (Any[Dict{String,Any}("name" => "a")], "bad_config", "exactly one of"),
           (Any[Dict{String,Any}("name" => "a", "program" => "scenario_mean_wealth", "rule" => "cash")], "bad_config", "exactly one of"),
           (Any[Dict{String,Any}("program" => "scenario_mean_wealth")], "bad_config", "name"),
           (Any[Dict{String,Any}("name" => "a", "rule" => "absent_rule")], "bad_config", "absent_rule"),
           (Any[Dict{String,Any}("name" => "a", "program" => "absent_program")], "unknown_program", "absent_program"),
           (Any[Dict{String,Any}("name" => "a", "rule" => "cash"), Dict{String,Any}("name" => "a", "rule" => "greedy")],
            "bad_config", "repeats"),
           (Any[Dict{String,Any}("name" => "a", "rule" => "cash", "colour" => 1)], "bad_config", "colour"),
           (Any[Dict{String,Any}("name" => "a", "rule" => "cash", "scale_beta" => 0.01)], "bad_config", "scale_beta"),
           (Any[Dict{String,Any}("name" => "a", "program" => "scenario_mean_wealth", "scale_beta" => 0.08)], "bad_config", "scale_beta"),
           (Any[Dict{String,Any}("name" => "a", "program" => "scenario_mean_wealth", "scale_beta" => -0.01)], "bad_config", "scale_beta"),
           ("cash", "bad_config", "settings.arms"),
           (nothing, "bad_config", "settings.arms"))
    for (arms, kind, word) in bad
        doc = solve_doc()
        doc["arms"] = arms
        r = refusal_of(() -> tiny_settings(doc))
        ok = r !== nothing && r.kind == kind && occursin(word, r.message)
        @test ok
        ok || println("arms $(repr(arms)): $(r === nothing ? "no refusal" : (r.kind, r.message))")
    end
    # the chain task takes settings.arms from a run config (case 7: both solves stop at the fit), and
    # refuses a bad arm at start, before any file is read
    dir = mktempdir()
    path, _ = chain_config(dir, case7_files(dir); solve=arms_doc(Dict("name" => "c", "rule" => "cash")))
    plain_dir = mktempdir()
    plain, _ = chain_config(plain_dir, case7_files(plain_dir))
    @test run_chain_task(path)["notes"] == run_chain_task(plain)["notes"]
    dir = mktempdir()
    path, out = chain_config(dir, case7_files(dir); solve=arms_doc(Dict("name" => "c", "rule" => "absent_rule")))
    r = refusal_of(() -> run_chain_task(path))
    @test r !== nothing && occursin("absent_rule", r.message) && !isdir(joinpath(out, DskitChain.RECORD_DIR))
    # a note-only key passes
    @test only(solve_notes(arms_doc(Dict("name" => "c", "rule" => "cash", "notes" => "the reference")))[1]).fields["units"] == [0, 0]
end

@testset "ADR-0338 2: arms are checked at start (params a rule needs, a program's schema) and a later arm's solve_failed" begin
    # a rule arm whose params the program does not supply refuses at start (bad_config), not at the solve
    for missing_param in ("alpha", "beta")
        doc = arms_doc(Dict("name" => "g", "rule" => "greedy"))
        delete!(doc["program"]["params"], missing_param)
        r = refusal_of(() -> tiny_settings(doc))
        @test r !== nothing && r.kind == "bad_config" && occursin(missing_param, r.message) && occursin("settings.arms[1]", r.message)
    end
    # a cash rule reads no params, so it needs none
    doc = arms_doc(Dict("name" => "c", "rule" => "cash"))
    empty!(doc["program"]["params"])
    @test refusal_of(() -> tiny_settings(doc)) === nothing
    # a registered program that names params but declares no schema refuses at start, not at the solve
    r = refusal_of(() -> tiny_settings(arms_doc(Dict("name" => "n", "program" => "schemaless"))))
    @test r !== nothing && r.kind == "bad_config" && occursin("schema", r.message) && occursin("settings.arms[1]", r.message)
    # solve_failed names a later, scoped arm
    stub(name, data, params; options...) = (solution=Dict{String,Any}("units" => name == "scenario_mean_wealth" ? nothing : [1]),
                                            record=Dict{String,Any}("objective" => 0.0))
    settings = tiny_settings(arms_doc(Dict("name" => "envelope", "program" => "scenario_envelope_wealth"),
                                      Dict("name" => "mean", "program" => "scenario_mean_wealth");
                                      doc=envelope_settings("scenario_envelope_wealth").program.config.doc["settings"]))
    r = refusal_of(() -> solve_with(settings; solver_result=stub))
    @test r !== nothing && r.kind == "solve_failed" && occursin("scenario_mean_wealth", r.message)
end

@testset "ADR-0338 2: the solve refuses a profit matrix of the wrong shape and a rule arm fractional bounds" begin
    raw(; profit, upper, contracts=["c1", "c2"]) = Dict{String,Any}("name" => "raw", "contracts" => contracts,
                                                                     "profit" => profit, "upper" => upper)
    ok = [[1.0, -1.0, 1.0, -1.0], [-1.0, 1.0, -1.0, 1.0]]
    doc = arms_doc(Dict("name" => "c", "rule" => "cash")); doc["book"] = raw(profit=ok, upper=[3, 3])
    @test refusal_of(() -> solve_notes(doc)[1]) === nothing
    # one profit row for two contracts, and three bounds for two contracts
    for (profit, upper) in ((ok[1:1], [3, 3]), (ok, [3, 3, 3]), ([[1.0, -1.0], [-1.0, 1.0]], [3, 3]))
        doc = arms_doc(Dict("name" => "c", "rule" => "cash")); doc["book"] = raw(; profit, upper)
        r = refusal_of(() -> solve_notes(doc))
        @test r !== nothing && r.kind == "bad_data" && occursin("contracts x 4 scenarios", r.message)
    end
    # a rule arm over fractional bounds refuses; a program arm does not read them as integers
    doc = arms_doc(Dict("name" => "c", "rule" => "cash")); doc["book"] = raw(profit=ok, upper=[3, 2.5])
    r = refusal_of(() -> solve_notes(doc))
    @test r !== nothing && r.kind == "bad_data" && occursin("integers for the rule c", r.message)
end

"""The mean of the pending law of `pending_row()` (100 exp(0.1 Z), Z standard normal): 100 exp(0.1^2 / 2)."""
const LAW_MEAN = 100 * exp(0.005)

"""
`solve_doc()` for the placebo: `count` scenarios from `source`, the placebo at `z` standard errors
(none when `nothing`) and the linear book of `offers` priced at `cost` with reference price `reference`.
"""
function placebo_doc(; count=4000, source="pricing_law", z=3)
    doc = solve_doc(scenarios=Dict{String,Any}("count" => count, "seed" => 11, "source" => source),
                    book=Dict{String,Any}("name" => "linear", "table" => "offers"))
    z === nothing || (doc["placebo"] = Dict{String,Any}("standard_errors" => z))
    return doc
end

"""The offers of cells 1 and 2 at cutoff 10: cost `cost`, reference price `reference`, size 3."""
offers(cost; reference=LAW_MEAN) =
    Dict{Symbol,Any}(:offers => [(session=10, cell=g, cost=cost, size=3, reference=reference) for g in 1:2])

"""The identity map of the tiny chain's thresholds .25, .5, .75 for two cells."""
const IDENTITY_MAP = [0.25 0.5 0.75; 0.25 0.5 0.75]

"""
Steps 8a, 8, 9 and the solve at cutoff 10 under `settings` on the offers `tables`, with the map
`map` at cutoff 10; returns the environment.
"""
function placebo_run(settings, tables; map=IDENTITY_MAP)
    env, state = centre_and_fit(copula_state(); settings), copula_state()
    put!(state.Gamma, 10, map)
    run_step(:scenarios, state, solve_tick(10), env)
    run_step(:solve, state, solve_tick(10; tables), env)
    return env
end

@testset "ADR-0338 3: the pricing_law source takes each uniform through the forecast's own law" begin
    pending = DskitChain.Keyed(Dict{Tuple{Int,Int},typeof(pending_row())}())
    put!(pending, (10, 1), pending_row(level=100.0, scale=0.1))
    corrected = DskitChain.scenario_values([0.35;;], [1], [0.2 0.8], [0.3, 0.7], pending, 10)
    @test round(corrected[1, 1]; digits=4) == 97.4984   # through the map: u 0.35 -> 0.4 (U5a 3)
    @test DskitChain.scenario_values([0.35;;], [1], [0.2 0.8], [0.3, 0.7], pending, 10;
                                     source=DskitChain.CorrectedSource()) == corrected
    # the pricing law ignores the map: 100 exp(0.1 z) at z = the standard normal quantile of 0.35, -0.3853205
    law = DskitChain.scenario_values([0.35;;], [1], [0.2 0.8], [0.3, 0.7], pending, 10; source=DskitChain.PricingLawSource())
    @test law[1, 1] ≈ 100 * exp(0.1 * -0.3853205) atol = 1e-4
    # the settings: no source is the corrected source (today's draw); a placebo needs the pricing law and a book
    # with a reference profit matrix
    @test tiny_settings().scenarios.source isa DskitChain.CorrectedSource
    @test tiny_settings().placebo isa DskitChain.NoPlacebo
    @test tiny_settings(placebo_doc(source="corrected", z=nothing)).scenarios.source isa DskitChain.CorrectedSource
    settings = tiny_settings(placebo_doc())
    @test settings.scenarios.source isa DskitChain.PricingLawSource && settings.scenarios.count == 4000
    @test settings.placebo == DskitChain.PricingLawPlacebo(3.0)
    fixed_book = placebo_doc()
    fixed_book["book"] = solve_doc()["book"]
    bad = ((placebo_doc(source="absent_source"), "absent_source"),
           (placebo_doc(source=nothing), "settings.scenarios.source"),
           (placebo_doc(source="corrected"), "pricing_law"),
           (placebo_doc(z=0), "standard_errors"),
           (placebo_doc(z=-1), "standard_errors"),
           (placebo_doc(z="3"), "standard_errors"),
           (fixed_book, "reference_profit_matrix"))
    for (doc, word) in bad
        r = refusal_of(() -> tiny_settings(doc))
        ok = r !== nothing && r.kind == "bad_config" && occursin(word, r.message)
        @test ok
        ok || println("$(word): $(r === nothing ? "no refusal" : (r.kind, r.message))")
    end
    for edit in (doc -> doc["placebo"]["colour"] = 1, doc -> delete!(doc["placebo"], "standard_errors"))
        doc = placebo_doc()
        edit(doc)
        r = refusal_of(() -> tiny_settings(doc))
        @test r !== nothing && r.kind == "bad_config" && occursin("settings.placebo", r.message)
    end
    # the chain task takes both keys from a run config (case 7: both solves stop at the fit)
    dir = mktempdir()
    doc = placebo_doc()
    path, _ = chain_config(dir, case7_files(dir); solve=doc)
    plain_dir = mktempdir()
    plain, _ = chain_config(plain_dir, case7_files(plain_dir))
    @test run_chain_task(path)["notes"] == run_chain_task(plain)["notes"]
end

@testset "ADR-0338 3: the placebo passes on the pricing law and catches a biased simulator" begin
    # 4000 draws of 100 exp(0.1 Z): sd about 10, so a standard error near 0.16; each offer is priced at the
    # law's mean with a cost one above it (about six standard errors)
    settings = tiny_settings(placebo_doc())
    env = placebo_run(settings, offers(LAW_MEAN + 1.0))
    notes = [n for n in env.notes if n.step === :solve]
    @test length(notes) == 2 && startswith(notes[1].text, "placebo: passed")
    f = notes[1].fields
    @test f["standard_errors"] == 3.0 && length(f["reference_gain"]) == 2
    @test all(abs(f["reference_gain"][c]) <= 3 * f["standard_error"][c] for c in 1:2)
    @test all(0.1 < se < 0.25 for se in f["standard_error"])
    @test f["gain"] ≈ f["reference_gain"] .- 1.0 atol = 1e-9
    @test notes[2].fields["units"] == [0, 0]   # no arm buys a contract that loses at execution
    # the same draws without the placebo: only the arm's note, the same units
    quiet = placebo_run(tiny_settings(placebo_doc(z=nothing)), offers(LAW_MEAN + 1.0))
    @test [n.fields for n in quiet.notes if n.step === :solve] == [notes[2].fields]
    # a deliberately biased simulator (every uniform pushed up before the law's inverse CDF) is caught
    biased = merge(settings, (scenarios=merge(settings.scenarios, (source=DriftSource(),)),))
    r = refusal_of(() -> placebo_run(biased, offers(LAW_MEAN + 1.0)))
    @test r !== nothing && r.kind == "placebo_failed" && occursin("reference price", r.message)
    # the corrected source through the identity map draws the same values and passes; through a map that
    # is not the identity it is a biased simulator too
    corrected = merge(settings, (scenarios=merge(settings.scenarios, (source=DskitChain.CorrectedSource(),)),))
    same = placebo_run(corrected, offers(LAW_MEAN + 1.0))
    @test [n.fields for n in same.notes if n.step === :solve] == [notes[1].fields, notes[2].fields]
    r = refusal_of(() -> placebo_run(corrected, offers(LAW_MEAN + 1.0); map=[0.1 0.3 0.6; 0.1 0.3 0.6]))
    @test r !== nothing && r.kind == "placebo_failed"
    # a book that earns at execution (cost below the reference price) is caught as well
    r = refusal_of(() -> placebo_run(settings, offers(LAW_MEAN - 1.0)))
    @test r !== nothing && r.kind == "placebo_failed" && occursin("at execution", r.message)
    # and a book whose reference price is not the law's
    r = refusal_of(() -> placebo_run(settings, offers(LAW_MEAN + 3.0; reference=LAW_MEAN + 2.0)))
    @test r !== nothing && r.kind == "placebo_failed" && occursin("reference price", r.message)
end

@testset "ADR-0338 3: a reference matrix over other contracts than the profit matrix refuses" begin
    doc = placebo_doc(count=4)
    doc["book"] = Dict{String,Any}("name" => "raw", "contracts" => ["c1", "c2"], "reference_contracts" => ["c2", "c1"],
                                   "profit" => [[1.0, -1.0, 1.0, -1.0], [-1.0, 1.0, -1.0, 1.0]], "upper" => [3, 3])
    r = refusal_of(() -> placebo_run(tiny_settings(doc), offers(LAW_MEAN)))
    @test r !== nothing && r.kind == "bad_data" && occursin("other contracts", r.message)
end

@testset "U5a 7: the task refuses a book, builder or outcome it cannot run, at start" begin
    for (edit, missing) in ((doc -> doc["book"] = Dict{String,Any}("name" => "nobook"), "NoBook"),
                            (doc -> doc["book"] = Dict{String,Any}("name" => "absent_book"), "absent_book"),
                            (doc -> doc["program"]["data_builders"] = Any["absent_builder"], "absent_builder"),
                            (doc -> doc["program"]["outcome"] = "absent_outcome", "absent_outcome"))
        dir = mktempdir()
        doc = solve_doc()
        edit(doc)
        path, out = chain_config(dir, case7_files(dir); solve=doc)
        r = refusal_of(() -> run_chain_task(path))
        @test r !== nothing && occursin(missing, r.message)
        @test !isdir(joinpath(out, DskitChain.RECORD_DIR))
    end
end

@testset "U5a 8: no instrument word in the package source" begin
    @test source_tokens("register_task!(RunTask)") == Set(["register", "task", "run"])
    @test isempty(intersect(source_tokens("forbid"), FORBIDDEN_TOKENS))
    @test issubset(["ask", "bid"], source_tokens("ask_price = bidSize"))
    @test "strike" in source_tokens("strikePrice")
    src = joinpath(@__DIR__, "..", "src")
    for file in sort!(readdir(src))
        found = intersect(source_tokens(read(joinpath(src, file), String)), FORBIDDEN_TOKENS)
        @test isempty(found) || (println("forbidden words in $(file): $(found)"); false)
    end
end

@testset "U5a 10: each solve-time kernel runs with only its declared reads" begin
    @test step_of(:centre).reads == ((:H, :next), (:M, :next), (:hmax, :next)) && isempty(step_of(:solve).reads)
    for (id, removed) in ((:centre, :M), (:centre, :hmax), (:centre, :H))
        state = kernel_state(rows=[(1, 1, 0.9)], counts=[1, 0], horizon=[1, 0])
        r = refusal_of(() -> run_step(id, state, solve_tick(5), kernel_env(); step=without_read(step_of(id), removed)))
        @test r !== nothing && r.kind == "undeclared_access" && occursin(String(removed), r.message)
    end
    env = kernel_env()
    DskitChain.put_work!(env.scratch, :centred, [1, 2])
    r = refusal_of(() -> run_step(:copula, copula_state(), solve_tick(10), env; step=without_read(step_of(:copula), :pending)))
    @test r !== nothing && r.kind == "undeclared_access" && occursin("pending", r.message)
    fitted = centre_and_fit(copula_state())
    for removed in (:pending, :Gamma)
        env = kernel_env()
        DskitChain.put_work!(env.scratch, :copula, DskitChain.work(fitted.scratch, :copula))
        state = copula_state()
        put!(state.Gamma, 10, [0.25 0.5 0.75; 0.25 0.5 0.75])
        r = refusal_of(() -> run_step(:scenarios, state, solve_tick(10), env; step=without_read(step_of(:scenarios), removed)))
        @test r !== nothing && r.kind == "undeclared_access" && occursin(String(removed), r.message)
    end
    scratch = DskitChain.Scratch()
    DskitChain.put_work!(scratch, :values, 1)
    r = refusal_of(() -> DskitChain.put_work!(scratch, :values, 2))
    @test r !== nothing && r.kind == "work" && occursin("values", r.message)
end

"""
Acceptance 11, the fit path: two cells, a forecast of each at every origin 1 to 10 settling three
sessions later, solves at 5 and 10, a copula needing 3 origins per cell. At 5 each cell has
settled two, so the real copula fit stops; at 10 both cells hold seven, the real fit (not an
injected working value) succeeds, the real scenario step draws four scenarios and FixedBook
(which ignores the values) gives the hand-checked units of case 4.
"""
function fit_path_run()
    zs = [-1.2, 0.4, -0.3, 0.9, -0.6, 1.4, 0.1, -0.9, 0.7, -0.2]
    forecasts = [normal_row(a, g, 100, 0.1, 0, 1) for a in 1:10 for g in 1:2]
    settlements = [DskitChain.SettlementRow(a, g, 100 * exp(0.1 * (zs[a] + (g - 1) * 0.3)), a + 3) for a in 1:7 for g in 1:2]
    ticks = ticks_of(forecasts, settlements, 10; solves=(5, 10))
    return run_tiny(ticks; settings=tiny_settings(solve_doc(copula=copula_candidate(min_overlap=3))))
end

@testset "U5a 11: the tiny run with the real kernels and FixedBook" begin
    receipt, _, state = fit_path_run()
    for t in (5, 10)
        steps = [s for (c, s) in receipt.log if c == t]
        @test steps[end-3:end] == [:centre, :copula, :scenarios, :solve]
        @test steps[1:end-4] == [s for s in (:settle, :count, :map, :admit) if s in steps[1:end-4]]
        @test :map in steps && :admit in steps
    end
    @test [s for (c, s) in receipt.log if c == 10] == [:settle, :count, :map, :admit, :centre, :copula, :scenarios, :solve]
    at5 = [n for n in receipt.notes if n.cutoff == 5 && n.step !== :centre]
    @test length(at5) == 3 && all(startswith(n.text, "no solve: ") for n in at5)
    solved = only(n for n in receipt.notes if n.cutoff == 10 && n.step === :solve)
    @test solved.fields["units"] == [9, 10] && solved.fields["guards"] == "none"
    @test state.M.values == [7, 7] && state.hmax.values == [3, 3]
    # case 7 (one cell, no pending forecast of either solve origin): the fit stops at both solves
    ticks = ticks_of(CASE7_FORECASTS, case7_settlements(), 10; solves=(5, 10))
    plain, _, _ = run_tiny(ticks)
    @test count(n -> n.step === :solve && startswith(n.text, "no solve: "), plain.notes) == 2
end

@testset "U5a: the solve's field and param names are DskitJuMP's" begin
    @test collect(values(DskitChain.SCENARIO_DATA)) == [f.name for f in DskitJuMP.SCENARIO_FIELDS]
    @test collect(values(DskitChain.ENVELOPE_DATA)) == [f.name for f in DskitJuMP.ENVELOPE_FIELDS]
    @test DskitChain.TAIL_PARAM in DskitJuMP.CVAR_PARAMS && DskitChain.CAP_PARAM in DskitJuMP.CVAR_PARAMS
    @test DskitChain.lookup(DskitChain.OUTCOMES, "scenario_wealth") === DskitChain.scenario_wealth
    @test DskitChain.lookup(DskitChain.DATA_BUILDERS, "log_envelope") === DskitChain.envelope_data
    # a null setting refuses through `setting`, naming the path
    doc = solve_doc()
    doc["scenarios"]["count"] = nothing
    r = refusal_of(() -> tiny_settings(doc))
    @test r !== nothing && occursin("settings.scenarios.count", r.message)
    doc = solve_doc()
    doc["centring"]["alpha"] = nothing
    r = refusal_of(() -> tiny_settings(doc))
    @test r !== nothing && occursin("settings.centring.alpha", r.message)
    settings = envelope_settings("tiny_envelope")
    settings.program.config.doc["settings"]["program"]["data"]["knots"] = nothing
    r = refusal_of(() -> solve_with(settings))
    @test r !== nothing && occursin("settings.program.data.knots", r.message)
end
