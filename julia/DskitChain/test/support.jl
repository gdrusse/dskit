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

"""The ticks of sessions `start`..`start + sessions - 1`: forecasts by origin, settlements by d*."""
function ticks_of(forecasts, settlements, sessions; solves=(), period_starts=Dict{Int,Vector{Symbol}}(), start=1)
    return [DskitChain.Tick(t - 1, t, filter(r -> r.origin == t, forecasts),
                            filter(r -> r.dstar == t, settlements);
                            period_starts=get(period_starts, t, Symbol[]), solve=t in solves)
            for t in start:start + sessions - 1]
end

const CASE7_FORECASTS = [normal_row(1, 1, 100, 0.10, 0, 1), normal_row(2, 1, 110, 0.20, 0.5, 2),
                         normal_row(3, 1, 120, 0.10, -0.5, 1), normal_row(4, 1, 130, 0.05, 0, 0.5)]
const CASE7_OUTCOMES = [91.9282, 109.8528, 112.7221, 131.7155]
case7_settlements() = [DskitChain.SettlementRow(a, 1, CASE7_OUTCOMES[a], a + 3) for a in 1:4]

"""The run settings by the declared ids the generated references name (zeta, theta)."""
const CONFORMANCE_SETTINGS = (zeta=TINY_SETTINGS.zeta, theta=TINY_SETTINGS.thresholds)

"""
    run_case7(; stepper, forecasts, settlements, sessions, start)

Case 7 (2 cells, thresholds (.25, .5, .75), zeta 2, 8 cutoffs, settlements at cutoffs 4 to 7, a
solve at the fifth) traced, through the kernel seam `stepper`; mutated and normal runs share this
one path. Returns `(; receipt, state, trace, ticks)`.
"""
function run_case7(; stepper=DskitChain.step!, forecasts=CASE7_FORECASTS, settlements=case7_settlements(),
                   sessions=8, start=1)
    ticks = ticks_of(forecasts, settlements, sessions; solves=(start + 4,), start)
    state = Tiny.initial_state(Dict(:G => 2, :Q => 3))
    trace = ConformanceTrace()
    receipt = run_chain(Tiny.CHAIN, state, ticks; settings=TINY_SETTINGS, dispositions=TINY_DISPOSITIONS,
                        stepper, callbacks(trace)...)
    return (; receipt, state, trace, ticks)
end

# --- mutants (begin): each is a generic function of its own that falls through to the real
# kernels; none adds a method to DskitChain's step function, so none can replace a real kernel.

module CountTwice
using DskitChain
"""Every step but the count runs its real kernel."""
kernel(v, view, tick, env) = DskitChain.step!(v, view, tick, env)
"""The count, then one more for every settled cell: each settlement counts twice."""
function kernel(::Val{:count}, view, tick, env)
    DskitChain.count!(view, tick, env)
    counters = DskitChain.writable(view, env.settings.names.counters)
    for row in env.scratch.settled
        counters.values[row.cell] += 1
    end
    return nothing
end
end

module ShiftedMap
using DskitChain
"""Every step but the map runs its real kernel."""
kernel(v, view, tick, env) = DskitChain.step!(v, view, tick, env)
"""The map, with 0.01 added to every value of the version stamped at this cutoff."""
function kernel(::Val{:map}, view, tick, env)
    DskitChain.remap!(view, tick, env)
    DskitChain.version(DskitChain.writable(view, env.settings.names.map), tick.next) .+= 0.01
    return nothing
end
end

module CountWithoutHits
using DskitChain
"""Every step but the count runs its real kernel."""
kernel(v, view, tick, env) = DskitChain.step!(v, view, tick, env)
"""The count of the counters only: the hits are never added."""
function kernel(::Val{:count}, view, tick, env)
    counters = DskitChain.writable(view, env.settings.names.counters)
    for row in env.scratch.settled
        counters.values[row.cell] += 1
    end
    return nothing
end
end

# --- mutants (end)

"""A task type no one registers under `describe` (the registry refuses a second task under one name)."""
struct OtherTask <: DskitChain.RunTask end
