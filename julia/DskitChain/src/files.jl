# The file layer of a chain run (ADR-0334 D3 as amended): bounded readers of the boundary
# tables, `check_chain` at task start and the ticks assembled from the tables. A boundary table
# is one Arrow IPC file per quarter with a JSON manifest beside it; Julia checks the manifest
# before it parses the Arrow bytes, then re-checks every bounded date in the rows. The readers
# do not know DEVELOPMENT_SEAL: the ceiling is the launcher's check.

"""The keys every boundary manifest carries; others (counts, recipe and fit hashes) are kept."""
const MANIFEST_KEYS = ("table", "file", "sha256", "rows", "date_range", "seal", "read_bound", "cells")

"""
    Manifest

One boundary manifest: its path, the table it holds, the Arrow file (absolute; the manifest
names it relative to its own directory), the file's sha256 and row count, the date range over
the bounded date fields, the seal, the read bound it was written under, the cell roster and
the whole document.
"""
struct Manifest
    path::String
    table::Symbol
    file::String
    sha256::String
    rows::Int
    date_min::Date
    date_max::Date
    seal::Date
    read_bound::Date
    cells::Vector{String}
    doc::Dict{String,Any}
end

"""A list of strings at `what`; refuses (`bad_data`) anything else."""
function string_list(what::AbstractString, value)
    (value isa Vector{Any} && all(x -> x isa String, value)) ||
        refuse("bad_data", "$(what) must be a list of strings")
    return String[x for x in value]
end

"""
    read_manifest(path)

The `Manifest` at `path`. Refuses (`bad_data`) a missing file, text that is not a strict JSON
object, a missing key of `MANIFEST_KEYS`, and a malformed value.
"""
function read_manifest(path::AbstractString)
    full = abspath(path)
    isfile(full) || refuse("bad_data", "no manifest at $(full)")
    doc = DskitJuMP.parse_json(read(full, String))
    doc isa Dict{String,Any} || refuse("bad_data", "the manifest $(full) is not a JSON object")
    for key in MANIFEST_KEYS
        haskey(doc, key) || refuse("bad_data", "the manifest $(full) has no $(key)")
    end
    span = doc["date_range"]
    (span isa Dict{String,Any} && haskey(span, "min") && haskey(span, "max")) ||
        refuse("bad_data", "the manifest $(full): date_range is {min, max}")
    (doc["table"] isa String && doc["file"] isa String && doc["sha256"] isa String &&
     doc["rows"] isa Int && doc["rows"] >= 0) ||
        refuse("bad_data", "the manifest $(full): table, file and sha256 are strings and rows a count")
    where = "the manifest $(full):"
    return Manifest(full, Symbol(doc["table"]), normpath(joinpath(dirname(full), doc["file"])),
                    doc["sha256"], doc["rows"], parse_date("$(where) date_range.min", span["min"]),
                    parse_date("$(where) date_range.max", span["max"]), parse_date("$(where) seal", doc["seal"]),
                    parse_date("$(where) read_bound", doc["read_bound"]), string_list("$(where) cells", doc["cells"]),
                    doc)
end

"""
    BoundaryTable(spec, columns, rows)

The rows of one boundary table, as one typed column per declared field.
"""
struct BoundaryTable
    spec::BoundarySpec
    columns::Dict{Symbol,AbstractVector}
    rows::Int
end

"""
    check_manifest_bounds(manifest, read_bound)

Refuse (`bound`) a manifest whose seal is below `read_bound`, that was written under a later
read bound (naming both), or whose largest bounded date is at or past `read_bound`.
"""
function check_manifest_bounds(m::Manifest, read_bound::Date)
    m.seal >= read_bound ||
        refuse("bound", "the manifest $(m.path) has seal $(m.seal), below read_bound $(read_bound)")
    m.read_bound <= read_bound ||
        refuse("bound", "the file $(m.path) was written under read_bound $(m.read_bound), later than " *
                        "this run's read_bound $(read_bound)")
    m.date_max < read_bound ||
        refuse("bound", "the manifest $(m.path) has largest bounded date $(m.date_max), at or past " *
                        "read_bound $(read_bound)")
    return nothing
end

"""
    typed_values(T, where, column)

The Arrow `column` as a `Vector{T}`, one method per declared field type; refuses (`bad_data`,
naming `where`) a column of another type or one that holds a null.
"""
function typed_values(::Type{T}, where::String, column) where {T}
    eltype(column) === T || refuse("bad_data", "$(where) must be $(T); the file holds $(eltype(column))")
    return Vector{T}(column)
end

function typed_values(::Type{String}, where::String, column)
    (eltype(column) === String && DskitJuMP.utf8_column(column)) ||
        refuse("bad_data", "$(where) must be a Utf8 string; the file holds $(eltype(column))")
    return Vector{String}(column)
end

function typed_values(::Type{Vector{Float64}}, where::String, column)
    eltype(column) <: AbstractVector{Float64} ||
        refuse("bad_data", "$(where) must be a list of float64; the file holds $(eltype(column))")
    return Vector{Float64}[Vector{Float64}(v) for v in column]
end

"""
    read_boundary(spec, manifest_path; read_bound, cells)

The `BoundaryTable` of one file. Checks, in this order: the manifest's bounds
(`check_manifest_bounds`), its table against `spec.id`, its roster against `cells`, the file's
sha256; then the Arrow parse; the schema (every declared field present with its declared type,
no other column, the manifest's row count); every bounded date before `read_bound`; every value
of a field with declared values among them. Refuses (`bound` or `bad_data`) at the first failure.
"""
function read_boundary(spec::BoundarySpec, manifest_path::AbstractString; read_bound::Date,
                       cells::Vector{String})
    m = read_manifest(manifest_path)
    check_manifest_bounds(m, read_bound)
    m.table === spec.id || refuse("bad_data", "the manifest $(m.path) holds table $(m.table), not $(spec.id)")
    m.cells == cells ||
        refuse("bad_data", "the manifest $(m.path) has cells $(m.cells); the run's roster is $(cells)")
    isfile(m.file) || refuse("bad_data", "no file at $(m.file) (named by $(m.path))")
    bytes = read(m.file)
    bytes2hex(SHA.sha256(bytes)) == m.sha256 ||
        refuse("bad_data", "the sha256 of $(m.file) is not the one its manifest names")
    table = DskitJuMP.arrow_table(String(spec.id), bytes)
    present = Symbol[Symbol(n) for n in DskitJuMP.Arrow.Tables.columnnames(table)]
    declared = Symbol[first(f) for f in spec.fields]
    extra = setdiff(present, declared)
    isempty(extra) || refuse("bad_data", "$(spec.id) holds undeclared columns $(extra)")
    columns = Dict{Symbol,AbstractVector}()
    for (field, T) in spec.fields
        field in present || refuse("bad_data", "$(spec.id) has no column $(field)")
        columns[field] = typed_values(T, "$(spec.id).$(field)", DskitJuMP.Arrow.Tables.getcolumn(table, field))
    end
    rows = isempty(declared) ? 0 : length(columns[first(declared)])
    rows == m.rows || refuse("bad_data", "$(spec.id) holds $(rows) rows; its manifest says $(m.rows)")
    for field in spec.bounded_date_fields, (i, d) in enumerate(columns[field])
        d < read_bound || refuse("bound", "$(spec.id).$(field) of row $(i) is $(d), at or past read_bound $(read_bound)")
    end
    for (field, values) in spec.dispositions, v in columns[field]
        haskey(values, v) ||
            refuse("bad_data", "$(spec.id).$(field) value $(repr(v)) is not declared (expected $(sort!(collect(keys(values)))))")
    end
    return BoundaryTable(spec, columns, rows)
end

"""The rows of `tables` (one spec) as one table, in the given order."""
function concat_tables(spec::BoundarySpec, tables::Vector{BoundaryTable})
    columns = Dict{Symbol,AbstractVector}(f => reduce(vcat, (t.columns[f] for t in tables); init=Vector{T}())
                                          for (f, T) in spec.fields)
    return BoundaryTable(spec, columns, sum((t.rows for t in tables); init=0))
end

# --- check_chain: the required ids of ADR-0334 amendment 1 -------------------------------------

"""The required fields of each boundary role, with their types (ADR-0334 amendment 1, D3)."""
const REQUIRED_FIELDS = (
    forecasts=(:origin => Int64, :origin_date => Date, :cell => Int64, :reason => String,
               :weights => Vector{Float64}, :centres => Vector{Float64}, :widths => Vector{Float64},
               :level => Float64, :scale => Float64),
    settlements=(:origin => Int64, :cell => Int64, :outcome => Float64, :settle_session => Int64,
                 :settle_date => Date, :known_session => Int64, :known_date => Date),
    sessions=(:session => Int64, :session_date => Date),
    books=(:session => Int64,))

"""The required fields of each role that are bounded dates."""
const REQUIRED_BOUNDED = (forecasts=(:origin_date,), settlements=(:settle_date, :known_date),
                          sessions=(:session_date,), books=())

"""The required fields of each role that carry declared values."""
const REQUIRED_VALUES = (forecasts=(:reason,), settlements=(), sessions=(), books=())

"""What each state name of the run settings must be: retention, axis count, element type (or `nothing`)."""
const NAME_ROLES = (counters=(CarriedRetention, 1, Int64), hits=(CarriedRetention, 2, Int64),
                    map=(VersionedRetention, 2, Float64), pending=(KeyedRetention, 2, nothing),
                    record=(AppendOnlyRetention, 0, nothing), horizon=(CarriedRetention, 1, Int64))

"""The periods the chain's triggers name (one method per trigger type)."""
trigger_periods(::Trigger) = ()
trigger_periods(t::AtPeriodStart) = (t.period,)

"""The clock periods of `chain`: every period an `AtPeriodStart` step names, in step order."""
chain_periods(chain::ChainSpec) = unique!(Symbol[p for s in chain.steps for p in trigger_periods(s.trigger)])

"""The boundary spec `id` of `chain`; refuses (`bad_config`) naming an id the declaration lacks."""
function boundary_spec(chain::ChainSpec, id::Symbol)
    i = findfirst(b -> b.id === id, chain.boundary)
    i === nothing && refuse("bad_config", "the declaration $(chain.name) has no boundary table $(id)")
    return chain.boundary[i]
end

"""Refuse (`bad_config`) a `spec` of role `role` that lacks a required field id, types it otherwise or does not bound it."""
function check_role(spec::BoundarySpec, role::Symbol)
    types = Dict(spec.fields)
    for (field, T) in getfield(REQUIRED_FIELDS, role)
        haskey(types, field) || refuse("bad_config", "the $(role) table $(spec.id) has no field $(field)")
        types[field] === T ||
            refuse("bad_config", "the $(role) table $(spec.id) types $(field) as $(types[field]), not $(T)")
    end
    for field in getfield(REQUIRED_BOUNDED, role)
        field in spec.bounded_date_fields ||
            refuse("bad_config", "the $(role) table $(spec.id) does not bound the date $(field)")
    end
    for field in getfield(REQUIRED_VALUES, role)
        haskey(spec.dispositions, field) ||
            refuse("bad_config", "the $(role) table $(spec.id) declares no values for $(field)")
    end
    return nothing
end

"""
    check_chain(chain, tables, names, sizes)

Refuse (`bad_config`, naming the id) a run whose declaration does not fit the file layer:
`tables` names the boundary table of each role (`forecasts`, `settlements`, `sessions`, a tuple
of `books`) and each must carry the required ids and types of ADR-0334 amendment 1 (the sessions
table one bool field per clock period, a book table at least one bounded date); each state named
in `names` must exist with the container its role needs (`NAME_ROLES`); each set of `sizes` (the
run's) must equal its declared exact size or keep within its `at_most` limit.
"""
function check_chain(chain::ChainSpec, tables::NamedTuple, names::NamedTuple, sizes::AbstractDict)
    for role in (:forecasts, :settlements, :sessions)
        check_role(boundary_spec(chain, getfield(tables, role)), role)
    end
    for id in tables.books
        spec = boundary_spec(chain, id)
        check_role(spec, :books)
        isempty(spec.bounded_date_fields) && refuse("bad_config", "the book table $(id) bounds no date field")
    end
    sessions = boundary_spec(chain, tables.sessions)
    for period in chain_periods(chain)
        get(Dict(sessions.fields), period, nothing) === Bool ||
            refuse("bad_config", "the sessions table $(sessions.id) has no bool field $(period) for the period $(period)")
    end
    for (role, (retention, rank, eltype)) in pairs(NAME_ROLES)
        id = getfield(names, role)
        i = findfirst(s -> s.id === id, chain.state)
        i === nothing && refuse("bad_config", "names.$(role) is $(id), which the declaration does not hold")
        spec = chain.state[i]
        (spec.retention === retention && length(spec.axes) == rank &&
         (eltype === nothing || spec.eltype === eltype)) ||
            refuse("bad_config", "names.$(role) is $(id), a $(spec.retention) of $(length(spec.axes)) axes " *
                                 "of $(spec.eltype); the role needs a $(retention) of $(rank) axes" *
                                 (eltype === nothing ? "" : " of $(eltype)"))
    end
    for (set, n) in sizes
        if haskey(chain.sizes, set)
            chain.sizes[set] == n ||
                refuse("bad_config", "the run's size of $(set) is $(n); the declaration fixes $(chain.sizes[set])")
        elseif haskey(chain.limits, set)
            n <= chain.limits[set] ||
                refuse("bad_config", "the run's size of $(set) is $(n); the declaration allows at most $(chain.limits[set])")
        else
            refuse("bad_config", "the declaration $(chain.name) has no set $(set)")
        end
    end
    return nothing
end

# --- ticks ------------------------------------------------------------------------------------

"""Whether session `s` is a solve session: `every === nothing` means none; else `s >= offset` and `(s - offset) % every == 0`."""
is_solve(s::Int, every::Nothing, offset) = false
is_solve(s::Int, every::Int, offset::Int) = s >= offset && (s - offset) % every == 0

"""The row `i` of `table` as a NamedTuple of its declared fields."""
table_row(t::BoundaryTable, i::Int) = NamedTuple{Tuple(first(f) for f in t.spec.fields)}(
    Tuple(t.columns[first(f)][i] for f in t.spec.fields))

"""The row numbers of the book table `t` by session, each list in table order."""
function rows_by_session(t)
    t.rows == 0 && return Dict{Int,Vector{Int}}()
    sessions = t.columns[:session]
    groups = Dict{eltype(sessions),Vector{Int}}()
    for j in 1:t.rows
        push!(get!(Vector{Int}, groups, sessions[j]), j)
    end
    return groups
end

"""
    Ticks(tables; periods, cells, solve_every, solve_offset)

The ticks of a run, one per session in session order, built from the boundary tables
(`tables` has `forecasts`, `settlements`, `sessions` and `books`, a Dict of id to table). Each
tick carries the forecast rows with `origin == s`, the settlement rows with `known_session == s`
(its d*), the periods whose bool field is true, whether `s` is a solve session (arithmetic from
`solve_every` and `solve_offset`), at a solve session the rows of each book table with
`session == s`, and the session's date. Refuses (`bad_data`) a session gap, a date that does not
increase, a row (of any table, book tables included) whose session is not in the sessions table,
a forecast or settlement row whose date is not its session's, a settlement with `settle_session`
past `known_session` or `settle_date` past `known_date`, a book row whose bounded date field is
past the date of its session, a cell outside `1:cells`, and (through `Tick`) a repeated (origin, cell) in one session.
"""
struct Ticks
    ticks::Vector{Tick}
end

Base.iterate(t::Ticks, i...) = iterate(t.ticks, i...)
Base.length(t::Ticks) = length(t.ticks)
Base.eltype(::Type{Ticks}) = Tick

function Ticks(tables::NamedTuple; periods, cells::Int, solve_every, solve_offset)
    st = tables.sessions
    order = sortperm(st.columns[:session])
    sessions, dates = st.columns[:session][order], st.columns[:session_date][order]
    for i in 2:length(sessions)
        sessions[i] == sessions[i - 1] + 1 ||
            refuse("bad_data", "the sessions jump from $(sessions[i - 1]) to $(sessions[i])")
        dates[i] > dates[i - 1] ||
            refuse("bad_data", "session $(sessions[i]) is dated $(dates[i]), not after session $(sessions[i - 1]) ($(dates[i - 1]))")
    end
    date_of = Dict(zip(sessions, dates))
    # `what()` names the row in a refusal: built only when one is refused.
    function session_of(what, s, d)
        haskey(date_of, s) || refuse("bad_data", "$(what()) names session $(s), which the sessions table lacks")
        date_of[s] == d || refuse("bad_data", "$(what()) dates session $(s) as $(d); the sessions table has $(date_of[s])")
        return s
    end
    check_cell(what, g) = 1 <= g <= cells || refuse("bad_data", "$(what()) names cell $(g), outside 1:$(cells)")
    forecasts = Dict(s => ForecastRow[] for s in sessions)
    f = tables.forecasts.columns
    for i in 1:tables.forecasts.rows
        what = () -> "forecast row ($(f[:origin][i]), $(f[:cell][i]))"
        s = session_of(what, f[:origin][i], f[:origin_date][i])
        check_cell(what, f[:cell][i])
        push!(forecasts[s], ForecastRow(s, f[:cell][i], f[:reason][i], f[:weights][i], f[:centres][i],
                                        f[:widths][i], f[:level][i], f[:scale][i]))
    end
    settled = Dict(s => SettlementRow[] for s in sessions)
    c = tables.settlements.columns
    for i in 1:tables.settlements.rows
        what = () -> "settlement row ($(c[:origin][i]), $(c[:cell][i]))"
        s = session_of(what, c[:known_session][i], c[:known_date][i])
        check_cell(what, c[:cell][i])
        c[:settle_session][i] <= s ||
            refuse("bad_data", "$(what()) settles in session $(c[:settle_session][i]), after its known_session $(s): " *
                               "settle_session must not exceed known_session")
        c[:settle_date][i] <= c[:known_date][i] ||
            refuse("bad_data", "$(what()) has settle_date $(c[:settle_date][i]), after its known_date $(c[:known_date][i]): " *
                               "settle_date must not exceed known_date")
        push!(settled[s], SettlementRow(c[:origin][i], c[:cell][i], c[:outcome][i], s))
    end
    for (id, t) in tables.books, j in 1:t.rows
        s = t.columns[:session][j]
        what = () -> "book table $(id) row $(j)"
        haskey(date_of, s) || refuse("bad_data", "$(what()) names session $(s), which the sessions table lacks")
        for field in t.spec.bounded_date_fields
            t.columns[field][j] <= date_of[s] ||
                refuse("bad_data", "$(what()) has $(field) $(t.columns[field][j]), after the date $(date_of[s]) of its session $(s)")
        end
    end
    book_rows = Dict(id => rows_by_session(t) for (id, t) in tables.books)
    flags = Dict(p => st.columns[p][order] for p in periods)
    ticks = Tick[]
    for (i, s) in enumerate(sessions)
        solve = is_solve(s, solve_every, solve_offset)
        books = Dict{Symbol,Any}()
        if solve
            for (id, t) in tables.books
                rows = [table_row(t, j) for j in get(book_rows[id], s, Int[])]
                books[id] = rows
            end
        end
        push!(ticks, Tick(s - 1, s, forecasts[s], settled[s];
                          period_starts=Set{Symbol}(p for p in periods if flags[p][i]),
                          solve, tables=books, date=dates[i]))
    end
    return Ticks(ticks)
end
