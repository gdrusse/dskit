# What a step may touch. A kernel never sees the state struct: it asks its `StateView` for a
# symbol it declared, and anything else is refused. `retire!` applies each state's declared
# retire rule after the last step of a cutoff.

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
    Tick(cut, next, forecasts, settlements; period_starts, solve, tables, date)

One cutoff: the previous cutoff `cut`, this one `next`, the forecast rows of origin `next`
(every reason), the settlement rows with `cut < d* <= next`, the periods that start here,
whether the book is solved, the book-table rows of the session by table id (`tables`, empty
unless the book is solved) and the session's date (`nothing` for an in-memory test tick).
`settles` is true when a row settles. A settlement outside `(cut, next]`, and a second row of
one (origin, cell) among the forecasts or among the settlements, refuse (`bad_data`) before
any step runs.
"""
struct Tick
    cut::Int
    next::Int
    forecasts::Vector{ForecastRow}
    settlements::Vector{SettlementRow}
    period_starts::Set{Symbol}
    solve::Bool
    settles::Bool
    tables::Dict{Symbol,Any}
    date::Union{Nothing,Date}
end

function Tick(cut::Int, next::Int, forecasts, settlements; period_starts=Set{Symbol}(), solve=false,
              tables=Dict{Symbol,Any}(), date=nothing)
    for row in settlements
        cut < row.dstar <= next ||
            refuse("bad_data", "settlement ($(row.origin), $(row.cell)) has d* $(row.dstar), not in ($cut, $next]")
    end
    rows, settled = collect(ForecastRow, forecasts), collect(SettlementRow, settlements)
    refuse_repeated_keys(rows, "forecast", next)
    refuse_repeated_keys(settled, "settlement", next)
    return Tick(cut, next, rows, settled, Set{Symbol}(period_starts), solve, !isempty(settled),
                Dict{Symbol,Any}(tables), date)
end

"""Refuse (`bad_data`, naming the key) a second row of one (origin, cell) among the `what` rows of a cutoff."""
function refuse_repeated_keys(rows, what::String, cutoff::Int)
    seen = Set{Tuple{Int,Int}}()
    for row in rows
        key = (row.origin, row.cell)
        key in seen && refuse("bad_data", "a second $what row for (origin, cell) = $key at cutoff $cutoff")
        push!(seen, key)
    end
    return nothing
end

"""Whether `trigger` fires at `tick`."""
function fires end
fires(::EveryCutoff, tick) = true
fires(::AtSettlement, tick) = tick.settles
fires(t::AtPeriodStart, tick) = t.period in tick.period_starts
fires(::AtSolve, tick) = tick.solve

"""What one cutoff's steps hand each other, and the keys settled at it, which its end retires."""
mutable struct Scratch
    settled::Vector{NamedTuple{(:cell, :u),Tuple{Int,Float64}}}
    done::Set{Tuple{Int,Int}}
end
Scratch() = Scratch(NamedTuple{(:cell, :u),Tuple{Int,Float64}}[], Set{Tuple{Int,Int}}())

"""
    mark_settled!(scratch, key)

Mark the (origin, cell) `key` settled at this cutoff; a key marked twice in one cutoff refuses
(`bad_data`, naming the key).
"""
function mark_settled!(scratch::Scratch, key::Tuple{Int,Int})
    key in scratch.done && refuse("bad_data", "(origin, cell) = $key is settled twice in one cutoff")
    push!(scratch.done, key)
    return scratch
end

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
    retire!(state, specs, scratch)

Apply each state's declared retire rule, in declared order, after a cutoff's last step. The
order matters: a `WhenNoKey` rule reads its keyed state after that state's own retirement.
"""
function retire!(state, specs::Tuple, scratch::Scratch)
    for spec in specs
        apply_retire!(spec.retire, getfield(state, spec.id), state, scratch)
    end
    return state
end

"""`apply_retire!(rule, container, state, scratch)`: retire what `rule` says is done, one method per rule."""
function apply_retire! end

apply_retire!(::Never, container, state, scratch::Scratch) = container

function apply_retire!(::WhenSettled, container::Keyed, state, scratch::Scratch)
    for key in scratch.done
        retire!(container, key)
    end
    return container
end

function apply_retire!(rule::WhenNoKey, container::Versioned, state, scratch::Scratch)
    live = Set(key[rule.position] for key in keys(getfield(state, rule.state).rows))
    for v in collect(keys(container.versions))
        v in live || retire!(container, v)
    end
    return container
end
