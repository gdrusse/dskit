# The kernels of steps 3, 4, 5 and 5a. A row's reason is looked up in the disposition table
# of the boundary spec and the row-level seams dispatch on it; there is no `if` on a reason.

"""The thresholds the correction map is stated at, from the run settings."""
thresholds(env::ChainEnv) = env.settings.thresholds

"""The disposition of `reason`, or `bad_data` naming a reason the file never declared."""
function disposition(env::ChainEnv, reason::AbstractString)
    haskey(env.dispositions, reason) ||
        refuse("bad_data", "reason $(repr(reason)) is not declared (expected $(sort!(collect(keys(env.dispositions)))))")
    return env.dispositions[reason]
end

# --- step 5a: admit the forecast rows of origin `next` -------------------------------------

"""Admit one forecast row by its disposition."""
function admit_row! end

function admit_row!(::Issued, view, tick, env, row::ForecastRow)
    admit_store!(view, env, row, row)
end

function admit_row!(::Held, view, tick, env, row::ForecastRow)
    admit_store!(view, env, row, ForecastRow(row.origin, row.cell, row.reason, Float64[], Float64[], Float64[],
                                              NaN, NaN))
end

function admit_row!(::Dropped, view, tick, env, row::ForecastRow)
    env.tallies.dropped[row.reason] = get(env.tallies.dropped, row.reason, 0) + 1
end

"""Put one row into the pending store under its (origin, cell); a second row for a key refuses."""
function admit_store!(view, env, row::ForecastRow, kept::ForecastRow)
    pending = writable(view, env.settings.names.pending)
    key = (row.origin, row.cell)
    get(pending, key, nothing) === nothing ||
        refuse("bad_data", "a second forecast row for (origin, cell) = $key")
    put!(pending, key, (reason=kept.reason, weights=kept.weights, centres=kept.centres,
                        widths=kept.widths, level=kept.level, scale=kept.scale))
end

"""Step 5a: admit every forecast row of the tick's origin to the pending store."""
function admit!(view::StateView, tick::Tick, env::ChainEnv)
    for row in tick.forecasts
        admit_row!(disposition(env, row.reason), view, tick, env, row)
    end
    return nothing
end

# --- step 3: settle the rows that became usable -----------------------------------------------

"""Settle one row by the disposition of its pending row's reason."""
function settle_row! end

function settle_row!(::Issued, view, tick, env, srow::SettlementRow, prow)
    names = env.settings.names
    forecast = MixtureForecast(prow.weights, prow.centres, prow.widths)
    u = forecast_cdf(forecast, prow.level, prow.scale, srow.outcome)
    maps = readable(view, names.map)
    haskey(maps.versions, srow.origin) ||
        refuse("bad_data", "no map version for origin $(srow.origin)")
    values = version(maps, srow.origin)[srow.cell, :]
    w = map_apply(ThresholdMap(thresholds(env), values), u)
    append!(writable(view, names.record), (a=Int64(srow.origin), g=Int64(srow.cell), u=u, w=w))
    horizon = writable(view, names.horizon)
    horizon.values[srow.cell] = max(horizon.values[srow.cell], srow.dstar - srow.origin)
    push!(env.scratch.settled, (cell=srow.cell, u=u))
    env.tallies.settled += 1
end

function settle_row!(::Held, view, tick, env, srow::SettlementRow, prow)
    env.tallies.skipped_unissued[prow.reason] = get(env.tallies.skipped_unissued, prow.reason, 0) + 1
end

"""Step 3: settle every settlement row against its pending row; refuse a row with no forecast."""
function settle!(view::StateView, tick::Tick, env::ChainEnv)
    pending = readable(view, env.settings.names.pending)
    for srow in tick.settlements
        key = (srow.origin, srow.cell)
        prow = get(pending, key, nothing)
        prow === nothing &&
            refuse("no_pending_row", "settlement (origin, cell) = $key has no forecast row")
        mark_settled!(env.scratch, key)
        settle_row!(disposition(env, prow.reason), view, tick, env, srow, prow)
    end
    return nothing
end

# --- steps 4 and 5: count, then stamp the map -------------------------------------------------

"""Step 4: add this cutoff's settled rows to the counters."""
function count!(view::StateView, tick::Tick, env::ChainEnv)
    names = env.settings.names
    counters, hits = writable(view, names.counters), writable(view, names.hits)
    levels = thresholds(env)
    for row in env.scratch.settled
        counters.values[row.cell] += 1
        for (q, level) in enumerate(levels)
            hits.values[row.cell, q] += row.u <= level
        end
    end
    return nothing
end

"""Step 5: stamp the correction map of origin `next` from the counters, (A + zeta theta) / (M + zeta)."""
function remap!(view::StateView, tick::Tick, env::ChainEnv)
    names = env.settings.names
    counters, hits = readable(view, names.counters), readable(view, names.hits)
    maps = writable(view, names.map)
    levels, zeta = thresholds(env), env.settings.zeta
    cells = size(hits.values, 1)
    values = [(hits.values[g, q] + zeta * levels[q]) / (counters.values[g] + zeta)
              for g in 1:cells, q in eachindex(levels)]
    put!(maps, tick.next, values)
    return nothing
end
