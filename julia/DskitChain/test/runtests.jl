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
    twice = run_case7(stepper=CountTwice.kernel)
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
