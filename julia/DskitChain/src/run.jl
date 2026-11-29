# The run loop. It is final: at each cutoff the Local steps whose trigger fires run in declared
# order, each through a `StateView`; the kernels are the seam. After the last step of a cutoff
# each state's declared retire rule retires what is done.

"""What a run reports: the (cutoff, step) log, the tallies and the forecasts still pending."""
struct Receipt
    log::Vector{Tuple{Int,Symbol}}
    tallies::Tallies
    pending_at_end::Int
end

"""
    run_chain(chain, state, ticks; settings, dispositions, on_start, before_retire, on_cutoff, stepper = step!)

Run `ticks` over `state` (built by the declaration's `initial_state`). `settings` is a named
tuple with `zeta`, `thresholds` and `names` (the state ids the kernels use: counters, hits, map,
pending, record, horizon); `dispositions` is the table of the forecast `reason` field.
`on_start(tick, state)` runs before a cutoff's first step, `before_retire(tick, state, tallies)`
after its last step and before retirement, `on_cutoff(tick, state, tallies)` after retirement.
`stepper(Val(id), view, tick, env)` runs each step that fires; it is `step!` unless a test passes
a function of its own (the kernel seam: a changed kernel runs without adding a method to
`step!`). No config key reaches `stepper`. Returns a `Receipt`.
"""
function run_chain(chain::ChainSpec, state, ticks; settings::NamedTuple,
                   dispositions::Dict{String,<:Disposition}, on_start=nothing, before_retire=nothing,
                   on_cutoff=nothing, stepper=step!)
    tallies = Tallies()
    log = Tuple{Int,Symbol}[]
    table = Dict{String,Disposition}(dispositions)
    for tick in ticks
        scratch = Scratch()
        env = ChainEnv(settings, table, tallies, scratch)
        on_start === nothing || on_start(tick, state)
        for step in chain.steps
            (step.owner isa Local && fires(step.trigger, tick)) || continue
            push!(log, (tick.next, step.id))
            stepper(Val(step.id), StateView(state, step), tick, env)
        end
        before_retire === nothing || before_retire(tick, state, tallies)
        retire!(state, chain.state, scratch)
        on_cutoff === nothing || on_cutoff(tick, state, tallies)
    end
    pending = getfield(state, settings.names.pending)
    return Receipt(log, tallies, length(pending.rows))
end

"""
    state_digest(state, names)

A sha256 over every carried symbol the kernels write: the counters, the hits, the horizon, the
map versions (sorted), the pending rows (sorted) and the record rows. The tallies are not in it.
"""
function state_digest(state, names::NamedTuple)
    io = IOBuffer()
    for id in (names.counters, names.hits, names.horizon)
        print(io, id, ':', getfield(state, id).values, ';')
    end
    maps = getfield(state, names.map)
    for key in sort!(collect(keys(maps.versions)))
        print(io, "map", key, ':', maps.versions[key], ';')
    end
    pending = getfield(state, names.pending)
    for key in sort!(collect(keys(pending.rows)))
        print(io, "pending", key, ':', pending.rows[key], ';')
    end
    print(io, "record:", getfield(state, names.record).rows)
    return bytes2hex(sha256(take!(io)))
end
