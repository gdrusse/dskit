# Test support: the tiny declaration's generated state, steps and boundary loaded into a module
# that uses DskitChain, with stub kernels for steps 8a, 8, 9 and the solve that only log.

module Tiny
using Dates
using DskitChain
import DskitChain: step!

const STUB_LOG = Tuple{Int,Symbol}[]
for (name, id) in ((:centre_cells!, :centre), (:copula_fit!, :copula), (:draw_scenarios!, :scenarios),
                   (:size_book!, :solve))
    @eval $name(view, tick, env) = push!(STUB_LOG, (tick.next, $(QuoteNode(id))))
end

include(joinpath(@__DIR__, "generated", "state.jl"))
include(joinpath(@__DIR__, "generated", "steps.jl"))
include(joinpath(@__DIR__, "generated", "boundary.jl"))
end

const TINY_NAMES = (counters=:M, hits=:A, map=:Gamma, pending=:pending, record=:H, horizon=:hmax)
const TINY_SETTINGS = (zeta=2.0, thresholds=[0.25, 0.5, 0.75], names=TINY_NAMES)
const TINY_DISPOSITIONS = Tiny.BOUNDARY[1].dispositions[:reason]

"""A forecast row of one normal component, as the chain's boundary file would carry it."""
normal_row(origin, cell, level, scale, centre, width; reason="issued") =
    DskitChain.ForecastRow(origin, cell, reason, reason == "issued" ? [1.0] : Float64[],
                           reason == "issued" ? [centre] : Float64[], reason == "issued" ? [width] : Float64[],
                           Float64(level), Float64(scale))

"""The ticks of sessions 1..`sessions`: forecasts by origin, settlements by d*."""
function ticks_of(forecasts, settlements, sessions; solves=(), period_starts=Dict{Int,Vector{Symbol}}())
    return [DskitChain.Tick(t - 1, t, filter(r -> r.origin == t, forecasts),
                            filter(r -> r.dstar == t, settlements);
                            period_starts=get(period_starts, t, Symbol[]), solve=t in solves)
            for t in 1:sessions]
end

const CASE7_FORECASTS = [normal_row(1, 1, 100, 0.10, 0, 1), normal_row(2, 1, 110, 0.20, 0.5, 2),
                         normal_row(3, 1, 120, 0.10, -0.5, 1), normal_row(4, 1, 130, 0.05, 0, 0.5)]
const CASE7_OUTCOMES = [91.9282, 109.8528, 112.7221, 131.7155]
case7_settlements() = [DskitChain.SettlementRow(a, 1, CASE7_OUTCOMES[a], a + 3) for a in 1:4]
