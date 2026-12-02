# The run loop. It is final: at each cutoff the Local steps whose trigger fires run in declared
# order, each through a `StateView`; the kernels are the seam. After the last step of a cutoff
# each state's declared retire rule retires what is done.

"""What a run reports: the (cutoff, step) log, the tallies, the forecasts still pending and the steps' notes."""
struct Receipt
    log::Vector{Tuple{Int,Symbol}}
    tallies::Tallies
    pending_at_end::Int
    notes::Vector{Note}
end

"""
    run_chain(chain, state, ticks; settings, dispositions, on_start, before_retire, on_cutoff, stepper = step!, tallies)

Run `ticks` over `state` (built by the declaration's `initial_state`). `settings` is a named
tuple with `zeta`, `thresholds` and `names` (the state ids the kernels use: counters, hits, map,
pending, record, horizon); `dispositions` is the table of the forecast `reason` field.
`on_start(tick, state)` runs before a cutoff's first step, `before_retire(tick, state, tallies)`
after its last step and before retirement, `on_cutoff(tick, state, tallies)` after retirement.
`stepper(Val(id), view, tick, env)` runs each step that fires; it is `step!` unless a test passes
a function of its own (the kernel seam: a changed kernel runs without adding a method to
`step!`). No config key reaches `stepper`. `tallies` are the tallies to add to (a resumed run
passes those of its checkpoint). Returns a `Receipt`.
"""
function run_chain(chain::ChainSpec, state, ticks; settings::NamedTuple,
                   dispositions::Dict{String,<:Disposition}, on_start=nothing, before_retire=nothing,
                   on_cutoff=nothing, stepper=step!, tallies::Tallies=Tallies())
    log, notes = Tuple{Int,Symbol}[], Note[]
    table = Dict{String,Disposition}(dispositions)
    for tick in ticks
        scratch = Scratch()
        env = ChainEnv(settings, table, tallies, scratch, notes)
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
    return Receipt(log, tallies, length(pending.rows), notes)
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

# --- the chain task (ADR-0334 D9, U3c) ----------------------------------------------------------

"""
    ChainRun(chain, initial_state)

The batch task of one declared chain, registered as `chain` by the module that holds the
chain's generated files (`register_task!("chain", ChainRun(CHAIN, initial_state))`). It never
passes `stepper`: a run always takes the declared kernels.
"""
struct ChainRun{F} <: RunTask
    chain::ChainSpec
    initial_state::F
end

"""The keys of the config sections the chain task owns (default deny; `notes` allowed)."""
const CHAIN_KEYS = ("tables", "cells", "names", "sets", "solve_every", "solve_offset", "checkpoint_every")
const SETTINGS_KEYS = ("zeta", "thresholds", SOLVE_KEYS...)
"""The keys of `boundary` the chain task allows: the bound and the files it reads, and the keys only the
Python writers read (`calendar_start`, `availability_lag`, `source`, `real_data_authorisation`; ADR-0334 D3; and
stage S's `fold_forecasts`, ADR-0332), which it ignores."""
const BOUNDARY_KEYS = ("read_bound", "files", "calendar_start", "availability_lag", "source", "real_data_authorisation",
                       "fold_forecasts")
const ENV_KEYS = ("resume",)

"""The directory of a run's output segments and index, under the output root."""
const RECORD_DIR = "record"

"""An optional integer of `section` (null allowed); refuses (`bad_config`) another value."""
function count_or_null(section, key)
    v = section[key]
    (v === nothing || (v isa Int && v >= 1)) || refuse("bad_config", "chain.$(key) must be a positive integer or null")
    return v
end

"""The role tables of `chain.tables`: {forecasts, settlements, sessions, books}."""
function role_tables(doc)
    (doc isa Dict{String,Any} && Set(keys(doc)) == Set(("forecasts", "settlements", "sessions", "books"))) ||
        refuse("bad_config", "chain.tables is exactly {forecasts, settlements, sessions, books}")
    one(key) = doc[key] isa String ? Symbol(doc[key]) : refuse("bad_config", "chain.tables.$(key) must be a table id")
    return (forecasts=one("forecasts"), settlements=one("settlements"), sessions=one("sessions"),
            books=Tuple(Symbol.(string_list("chain.tables.books", doc["books"]))))
end

"""The state names of `chain.names`, exactly the roles of `NAME_ROLES`."""
function state_names(doc)
    roles = keys(NAME_ROLES)
    (doc isa Dict{String,Any} && Set(keys(doc)) == Set(String.(roles)) && all(v -> v isa String, values(doc))) ||
        refuse("bad_config", "chain.names maps exactly $(collect(roles)) to state ids")
    return NamedTuple{roles}(Tuple(Symbol(doc[String(r)]) for r in roles))
end

"""The boundary tables of the run: every manifest under `boundary.files`, read under `read_bound` and grouped by table."""
function read_tables(chain::ChainSpec, config::RunConfig, tables::NamedTuple; read_bound::Date, cells::Vector{String})
    files = setting(config, "boundary", "files")
    files isa Dict{String,Any} || refuse("bad_config", "boundary.files must be an object of file references")
    ids = (tables.forecasts, tables.settlements, tables.sessions, tables.books...)
    found = Dict{Symbol,Vector{BoundaryTable}}(id => BoundaryTable[] for id in ids)
    for name in sort!(collect(keys(files)))
        path = verified_path(config, files[name])
        table = read_manifest(path).table
        haskey(found, table) || refuse("bad_config", "boundary.files.$(name) holds table $(table), which no role of chain.tables names")
        push!(found[table], read_boundary(boundary_spec(chain, table), path; read_bound, cells))
    end
    for id in ids
        isempty(found[id]) && refuse("bad_config", "boundary.files holds no file of table $(id)")
    end
    whole(id) = concat_tables(boundary_spec(chain, id), found[id])
    return (forecasts=whole(tables.forecasts), settlements=whole(tables.settlements), sessions=whole(tables.sessions),
            books=Dict{Symbol,BoundaryTable}(id => whole(id) for id in tables.books))
end

"""The run's sizes of the sets `chain.sets` names: cells (the roster), thresholds and mixture components (the largest)."""
function run_sizes(doc, cells, thresholds, forecasts::BoundaryTable)
    (doc isa Dict{String,Any} && Set(keys(doc)) == Set(("cells", "thresholds", "components")) &&
     all(v -> v isa String, values(doc))) ||
        refuse("bad_config", "chain.sets maps exactly cells, thresholds and components to set ids")
    components = maximum(length, forecasts.columns[:weights]; init=0)
    return Dict{Symbol,Int}(Symbol(doc["cells"]) => length(cells), Symbol(doc["thresholds"]) => length(thresholds),
                            Symbol(doc["components"]) => components)
end

"""Whether the config asks to resume (`env.resume`, default false)."""
function resume_requested(config::RunConfig)
    haskey(config.doc, "env") || return false
    env = owned_section(config, "env", ENV_KEYS)
    flag = get(env, "resume", false)
    flag isa Bool || refuse("bad_config", "env.resume must be true or false")
    return flag
end

"""
    run_task(task::ChainRun, config, launch; stop_after = nothing)

Run the chain from its boundary files: when the chain solves, parse the settings of the
solve-time steps (`solve_settings`, which refuses a book, builder, outcome or program it cannot
run before any file is read); read and check every table under the read bound,
`check_chain`, build the ticks, start from `initial_state` or resume from the latest checkpoint
under the output root (`env.resume`), then `run_chain` with `before_retire` writing the
segments and the dated index and `on_cutoff` writing a checkpoint every `chain.checkpoint_every`
cutoffs. Returns the result the receipt carries: settled, skipped_unissued and dropped by
reason, pending_at_end, the state digest, the last cutoff, the cutoff resumed from, the
final record index sha256 and the steps' notes (one line each). `stop_after` ends the run after that cutoff (a test's interruption;
no config key reaches it).
"""
function run_task(task::ChainRun, config::RunConfig, launch; stop_after=nothing)
    chain = task.chain
    section = owned_section(config, "chain", CHAIN_KEYS)
    settings_doc = owned_section(config, "settings", SETTINGS_KEYS)
    owned_section(config, "boundary", BOUNDARY_KEYS)
    read_bound = parse_date("boundary.read_bound", setting(config, "boundary", "read_bound"))
    seal = parse_date("the launch receipt's seal", get(launch, "seal", nothing))
    cells = string_list("chain.cells", section["cells"])
    tables, names = role_tables(section["tables"]), state_names(section["names"])
    thresholds = settings_doc["thresholds"]
    (thresholds isa Vector{Any} && all(x -> x isa Real, thresholds)) ||
        refuse("bad_config", "settings.thresholds must be a list of numbers")
    thresholds = Float64.(thresholds)
    zeta = settings_doc["zeta"]
    zeta isa Real || refuse("bad_config", "settings.zeta must be a number")
    every = section["checkpoint_every"]
    (every isa Int && every >= 1) || refuse("bad_config", "chain.checkpoint_every must be a positive integer")
    solve_every, solve_offset = count_or_null(section, "solve_every"), count_or_null(section, "solve_offset")
    (solve_every === nothing) == (solve_offset === nothing) ||
        refuse("bad_config", "chain.solve_every and chain.solve_offset are both null (no solves) or both set")
    solving = solve_every === nothing ? NamedTuple() : solve_settings(config, cells)
    boundary = read_tables(chain, config, tables; read_bound, cells)
    sizes = run_sizes(section["sets"], cells, thresholds, boundary.forecasts)
    check_chain(chain, tables, names, sizes)
    ticks = Ticks(boundary; periods=chain_periods(chain), cells=length(cells), solve_every, solve_offset)
    root = output_root(config)
    record_dir = joinpath(root, RECORD_DIR)
    state = task.initial_state(merge(chain.sizes, sizes))
    meta = (config_hash=launch["hash"], declaration_hash=chain.hash, state_type=typeof(state))
    index = RecordIndex(launch["hash"], chain.hash, read_bound, seal, cells)
    tallies, resumed = Tallies(), nothing
    if resume_requested(config)
        dir = latest_checkpoint(root)
        dir === nothing && refuse("resume", "env.resume is true but $(root) holds no checkpoint")
        restored = load_state(dir, chain, meta)
        state, tallies, resumed = restored.state, restored.tallies, restored.cutoff
        index = RecordIndex(restored.extra)
    end
    todo = [t for t in ticks if (resumed === nothing || t.next > resumed) && (stop_after === nothing || t.next <= stop_after)]
    index_sha = Ref{Union{Nothing,String}}(nothing)
    settings = merge((zeta=Float64(zeta), thresholds, names), solving)
    before_retire(tick, st, _) = (index_sha[] = write_segments!(index, record_dir, tick, st, names))
    function on_cutoff(tick, st, t)
        tick.next % every == 0 || return nothing
        save_state(checkpoint_dir(root, tick.next), chain, st, t,
                   (config_hash=meta.config_hash, declaration_hash=meta.declaration_hash, cutoff=tick.next,
                    extra=index_doc(index)))
    end
    receipt = run_chain(chain, state, todo; settings, dispositions=boundary_spec(chain, tables.forecasts).dispositions[:reason],
                        before_retire, on_cutoff, tallies)
    return Dict{String,Any}(
        "settled" => receipt.tallies.settled, "skipped_unissued" => receipt.tallies.skipped_unissued,
        "dropped" => receipt.tallies.dropped, "pending_at_end" => receipt.pending_at_end,
        "digest" => state_digest(state, names), "last_cutoff" => isempty(todo) ? resumed : last(todo).next,
        "resumed_from" => resumed, "record_index_sha256" => index_sha[],
        "notes" => ["$(n.cutoff) $(n.step): $(n.text)" for n in receipt.notes])
end
