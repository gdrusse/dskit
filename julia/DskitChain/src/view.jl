# What a step may touch. A kernel never sees the state struct: it asks its `StateView` for a
# symbol it declared, and anything else is refused. `retire!` applies the retention rules
# after the last step of a cutoff.

"""The rows of one tick: a forecast issued at an origin, and an outcome that settles one."""
struct ForecastRow
    origin::Int
    cell::Int
    reason::String
    weights::Vector{Float64}
    centres::Vector{Float64}
    widths::Vector{Float64}
    level::Float64
    scale::Float64
end

"""An observed outcome of the forecast of `origin` and `cell`, usable from the cutoff `dstar`."""
struct SettlementRow
    origin::Int
    cell::Int
    outcome::Float64
    dstar::Int
end

"""
    Tick(cut, next, forecasts, settlements, period_starts, solve)

One cutoff: the previous cutoff `cut`, this one `next`, the forecast rows of origin `next`
(every reason), the settlement rows with `cut < d* <= next`, the periods that start here and
whether the book is solved. `settles` is true when a row settles.
"""
struct Tick
    cut::Int
    next::Int
    forecasts::Vector{ForecastRow}
    settlements::Vector{SettlementRow}
    period_starts::Set{Symbol}
    solve::Bool
    settles::Bool
end

function Tick(cut::Int, next::Int, forecasts, settlements; period_starts=Set{Symbol}(), solve=false)
    for row in settlements
        cut < row.dstar <= next ||
            refuse("bad_data", "settlement ($(row.origin), $(row.cell)) has d* $(row.dstar), not in ($cut, $next]")
    end
    return Tick(cut, next, collect(ForecastRow, forecasts), collect(SettlementRow, settlements),
                Set{Symbol}(period_starts), solve, !isempty(settlements))
end

"""Whether `trigger` fires at `tick`."""
function fires end
fires(::EveryCutoff, tick) = true
fires(::AtSettlement, tick) = tick.settles
fires(t::AtPeriodStart, tick) = t.period in tick.period_starts
fires(::AtSolve, tick) = tick.solve

"""What one cutoff's steps hand each other and what its end retires."""
mutable struct Scratch
    settled::Vector{NamedTuple{(:cell, :u),Tuple{Int,Float64}}}
    done::Vector{Tuple{Int,Int}}
end
Scratch() = Scratch(NamedTuple{(:cell, :u),Tuple{Int,Float64}}[], Tuple{Int,Int}[])

"""The tallies of a run: settled rows, held rows skipped at settlement and dropped rows, by reason."""
mutable struct Tallies
    settled::Int
    skipped_unissued::Dict{String,Int}
    dropped::Dict{String,Int}
end
Tallies() = Tallies(0, Dict{String,Int}(), Dict{String,Int}())

"""
    ChainEnv(settings, dispositions, tallies, scratch)

What a kernel gets besides the view and the tick: the run settings (`zeta`, `thresholds` and
the state ids under `names`), the disposition table of the forecast `reason`, and the tallies.
"""
struct ChainEnv
    settings::NamedTuple
    dispositions::Dict{String,Disposition}
    tallies::Tallies
    scratch::Scratch
end

"""
    StateView(state, step)

A step's window on the carried state: `readable` and `writable` hand out a symbol only when
the step declared it.
"""
struct StateView{S}
    state::S
    step::StepSpec
end

"""The carried object `id`, for a step that declared a read or a write of it."""
function readable(view::StateView, id::Symbol)
    (any(r -> r[1] == id, view.step.reads) || id in view.step.writes) ||
        refuse("undeclared_access", "step $(view.step.id) reads $id, which it did not declare")
    return getfield(view.state, id)
end

"""The carried object `id`, for a step that declared a write of it."""
function writable(view::StateView, id::Symbol)
    id in view.step.writes ||
        refuse("undeclared_access", "step $(view.step.id) writes $id, which it did not declare")
    return getfield(view.state, id)
end

"""
    retire!(state, scratch, names)

Apply the retention rules after a cutoff's last step: a pending row that settled is dropped,
and a map version with no pending row of its origin is retired.
"""
function retire!(state, scratch::Scratch, names::NamedTuple)
    pending, maps = getfield(state, names.pending), getfield(state, names.map)
    for key in scratch.done
        retire!(pending, key)
    end
    live = Set(first(key) for key in keys(pending.rows))
    for origin in collect(keys(maps.versions))
        origin in live || retire!(maps, origin)
    end
    return state
end
