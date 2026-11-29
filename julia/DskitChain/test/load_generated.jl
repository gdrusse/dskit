# Loads declared.jl and the generated state, steps and boundary files in a bare module and
# checks them; then loads the generated programs under the DskitJuMP project, solves one
# instance and calls the program hooks. Run: julia --project=julia/DskitJuMP this-file.

using Test
using Dates

const SRC = joinpath(@__DIR__, "..", "src")
const GEN = joinpath(@__DIR__, "generated")

module Bare
using Dates
include(joinpath(@__DIR__, "..", "src", "declared.jl"))
include(joinpath(@__DIR__, "generated", "state.jl"))
include(joinpath(@__DIR__, "generated", "steps.jl"))
include(joinpath(@__DIR__, "generated", "boundary.jl"))
end

@testset "generated structure" begin
    B = Bare
    @test length(B.STEPS) == 12
    @test B.STEPS[5].id === :settle
    @test (:pending, :cut) in B.STEPS[5].reads
    @test B.STEPS[5].label == "3"
    state = B.initial_state(Dict(:G => 2, :Q => 3))
    @test state.M.values == zeros(Int, 2)
    @test size(state.A.values) == (2, 3)
    @test isempty(state.pending.rows) && isempty(state.H.rows)
    forecasts = B.BOUNDARY[1]
    @test forecasts.id === :forecasts
    @test Dict(forecasts.fields)[:origin_date] == Date
    @test Dict(forecasts.fields)[:weights] == Vector{Float64}
    @test forecasts.dispositions[:reason]["no_inputs"] isa B.Held
    @test forecasts.dispositions[:reason]["issued"] isa B.Issued
    @test forecasts.dispositions[:reason]["settles_past_seal"] isa B.Dropped
    @test B.CHAIN.name == "tiny" && B.CHAIN.sizes[:G] == 2 && B.CHAIN.sizes[:Q] == 3 && !haskey(B.CHAIN.sizes, :K)
    @test B.CHAIN.limits[:K] == 4 && length(B.CHAIN.limits) == 1
    @test length(B.BOUNDARY) == 4 && [b.id for b in B.BOUNDARY] == [:forecasts, :settlements, :sessions, :offers]
    @test Dict(forecasts.fields)[:origin] == Int64 && forecasts.keys == (:origin, :cell)
    settlements = B.BOUNDARY[2]
    @test Dict(settlements.fields)[:known_session] == Int64 && Dict(settlements.fields)[:known_date] == Date
    @test settlements.bounded_date_fields == (:settle_date, :known_date)
    @test Dict(B.BOUNDARY[3].fields)[:quarter] == Bool
    @test [s.retire for s in B.STATE] == [B.Never(), B.Never(), B.WhenSettled(), B.WhenNoKey(:pending, 1), B.Never(), B.Never()]
    put!(state.pending, (3, 1), (reason="issued", weights=[1.0], centres=[0.0], widths=[1.0], level=0.0, scale=1.0))
    @test get(state.pending, (3, 1), nothing).reason == "issued"
    append!(state.H, (a=3, g=1, u=0.5, w=0.4))
    @test length(state.H.rows) == 1
end

using DskitJuMP
using JuMP

module Programs
using DskitJuMP
using JuMP
include(joinpath(@__DIR__, "generated", "program.jl"))
end

@testset "generated programs" begin
    P = Programs
    data = Dict{String,Any}(
        "contracts" => ["c1", "c2"],
        "profit" => [20.0 20.0 20.0 -40.0; -5.0 -5.0 -5.0 30.0],
        "base_wealth" => fill(1000.0, 4), "upper" => [10, 10])
    params = Dict{String,Any}("alpha" => 0.75, "beta" => 0.08)
    P.register_declared_programs!()
    out = DskitJuMP.solve_program("tiny_mean", data, params; options=Dict{String,Any}("threads" => 1))
    @test out.solution["units"] == [9, 10]
    @test out.record["objective"] ≈ 82.5
    @test DskitJuMP.param_names(P.DeclaredTinyMean()) == ("alpha", "beta")
    @test DskitJuMP.param_names(P.DeclaredTinyEnvelope()) == ("alpha", "beta", "wealth_floor", "utility_cap")
    @test_throws DskitJuMP.Refusal DskitJuMP.solve_program("tiny_mean", data, merge(params, Dict("utility_cap" => 1.0)))
    envelope = DskitJuMP.log_envelope([0.5, 1.0, 1.5, 2.0], 1000.0)
    edata = merge(data, Dict("tangent_intercept" => envelope.intercept, "tangent_slope" => envelope.slope))
    eparams = merge(params, Dict("beta" => 1.0, "wealth_floor" => envelope.wealth_floor,
                                 "utility_cap" => envelope.utility_cap))
    eout = DskitJuMP.solve_program("tiny_envelope", edata, eparams; options=Dict{String,Any}("threads" => 1))
    @test length(eout.solution["units"]) == 2
    @test Set(r["name"] for r in eout.record["binding"]) == Set(["cvar", "envelope", "floor", "cap"])
    full = (wealth_floor=100.0, alpha=0.75, beta=1.0, utility_cap=0.5)
    err = try
        DskitJuMP.check_outcome(P.DeclaredTinyEnvelope(), (; min_wealth=50.0), full); nothing
    catch e
        e
    end
    @test err isa DskitJuMP.Refusal && occursin("floor_held", err.message)
    @test DskitJuMP.check_outcome(P.DeclaredTinyEnvelope(), (; min_wealth=100.0), full) === nothing
    @test DskitJuMP.check_outcome(P.DeclaredTinyMean(), (; min_wealth=-5.0), full) === nothing
end
