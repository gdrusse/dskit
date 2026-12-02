# The trace a conformance check reads (ADR-0334 amendment 1). A test runs the chain with the
# trace's callbacks; the generated `conformance_failures` compares every declared reference with
# the kernel's value in the trace, at every cutoff where its step fired. The trace deep-copies the
# state twice per cutoff, so it is for tests only: the chain task never builds one.

"""One traced cutoff: its tick, the state before its first step (`cut`) and after its last step, before retirement (`next`)."""
struct TraceEntry{S}
    tick::Tick
    cut::S
    next::S
end

"""
    ConformanceTrace()

The traced cutoffs of one run, in order. `callbacks(trace)` gives the `on_start` and
`before_retire` keywords of `run_chain` that fill it.
"""
mutable struct ConformanceTrace
    entries::Vector{TraceEntry}
    open::Union{Nothing,Tuple{Tick,Any}}
end
ConformanceTrace() = ConformanceTrace(TraceEntry[], nothing)

"""Copy the state before the first step of `tick`."""
function trace_start!(trace::ConformanceTrace, tick::Tick, state)
    trace.open === nothing || throw(ArgumentError("cutoff $(tick.next) starts before the last one ended"))
    trace.open = (tick, deepcopy(state))
    return trace
end

"""Copy the state after the last step of `tick`, before retirement, and close its entry."""
function trace_steps!(trace::ConformanceTrace, tick::Tick, state)
    trace.open === nothing && throw(ArgumentError("cutoff $(tick.next) ends without a start"))
    started, cut = trace.open
    started === tick || throw(ArgumentError("cutoff $(tick.next) ends, but cutoff $(started.next) started"))
    push!(trace.entries, TraceEntry(tick, cut, deepcopy(state)))
    trace.open = nothing
    return trace
end

"""The `on_start` and `before_retire` keywords of `run_chain` that fill `trace`."""
callbacks(trace::ConformanceTrace) = (on_start=(tick, state) -> trace_start!(trace, tick, state),
                                      before_retire=(tick, state, tallies) -> trace_steps!(trace, tick, state))

"""The rows the append-only state `id` gained at one traced cutoff; its `next` rows must extend its `cut` rows."""
function appended_rows(entry::TraceEntry, id::Symbol)
    before, after = getfield(entry.cut, id).rows, getfield(entry.next, id).rows
    (length(after) >= length(before) && isequal(after[1:length(before)], before)) ||
        refuse("bad_data", "record $id at cutoff $(entry.tick.next) does not extend its rows at the cut")
    return after[length(before)+1:end]
end

"""The value a kernel left in a state at one cutoff: a carried array, or the version stamped at it (`nothing` if none)."""
function conformance_value end
conformance_value(c::Carried, cutoff::Int) = c.values
conformance_value(v::Versioned, cutoff::Int) = get(v.versions, cutoff, nothing)

"""
    check_references(trace, steps, checks, env_of) -> (; failures, comparisons)

For every traced cutoff and every check `(step, id, reference)` whose step fired there, compare
`reference(env, index...)` with the kernel's value of state `id` at every index, where `env` is
`env_of(entry)`, built from the trace only. One line per mismatch names the symbol, the cutoff
and the index; `comparisons` counts the comparisons made per symbol.
"""
function check_references(trace::ConformanceTrace, steps, checks, env_of)
    failures = String[]
    comparisons = Dict{Symbol,Int}(id => 0 for (_, id, _) in checks)
    by_id = Dict(s.id => s for s in steps)
    for entry in trace.entries
        env = env_of(entry)
        for (step, id, reference) in checks
            spec = by_id[step]
            (spec.owner isa Local && fires(spec.trigger, entry.tick)) || continue
            compare_reference!(failures, comparisons, id, entry, reference, env)
        end
    end
    return (; failures, comparisons)
end

"""Compare one reference with the kernel's value of state `id` at one traced cutoff, at every index."""
function compare_reference!(failures, comparisons, id::Symbol, entry::TraceEntry, reference, env)
    cutoff = entry.tick.next
    actual = conformance_value(getfield(entry.next, id), cutoff)
    actual === nothing && return push!(failures, "$id at cutoff $cutoff: no version was stamped")
    for index in CartesianIndices(actual)
        at = Tuple(index)
        expected = reference(env, at...)
        comparisons[id] += 1
        isapprox(expected, actual[index]) ||
            push!(failures, "$id at cutoff $cutoff, index $at: expected $expected, got $(actual[index])")
    end
    return failures
end
