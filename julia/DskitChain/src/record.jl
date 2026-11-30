# The output segments of a chain run and their dated index (ADR-0334 D9 as amended). At each
# cutoff the run writes the joint-record rows appended there (with `appended_at`) and the map
# version stamped there, one Arrow file each, and rewrites the index atomically. The index is a
# manifest: the read bound and seal of the launch receipt, the date of every processed session
# and one entry per segment. A reader refuses a record built under a later bound.

"""The index file of a record directory."""
const RECORD_INDEX = "index.json"

"""The table the index names."""
const RECORD_TABLE = "joint_record"

"""The fields of a record row that name a session: the origin the step-3 kernel appends as `a`, and the cutoff."""
const RECORD_SESSION_FIELDS = (:a, :appended_at)

"""One segment of a record: the cutoff that wrote it, its file (relative to the record directory), sha256 and rows."""
struct Segment
    session::Int
    file::String
    sha256::String
    rows::Int
end

"""
    RecordIndex

The dated index of a record (ADR-0334 D9 as amended): the config and declaration hashes, the
read bound and seal of the run that wrote it, the roster, `sessions` (one session => date entry
per processed cutoff, increasing), the joint-record segments and the map segments.
"""
mutable struct RecordIndex
    config_hash::String
    declaration_hash::String
    read_bound::Date
    seal::Date
    cells::Vector{String}
    sessions::Vector{Pair{Int,Date}}
    segments::Vector{Segment}
    map_segments::Vector{Segment}
end

RecordIndex(config_hash, declaration_hash, read_bound::Date, seal::Date, cells) =
    RecordIndex(config_hash, declaration_hash, read_bound, seal, cells, Pair{Int,Date}[], Segment[], Segment[])

segment_doc(s::Segment) = Dict{String,Any}("session" => s.session, "file" => s.file, "sha256" => s.sha256, "rows" => s.rows)

"""The index as its JSON document (`date_range` is computed from `sessions`)."""
function index_doc(index::RecordIndex)
    dates = last.(index.sessions)
    return Dict{String,Any}(
        "table" => RECORD_TABLE, "config_hash" => index.config_hash, "declaration_hash" => index.declaration_hash,
        "read_bound" => string(index.read_bound), "seal" => string(index.seal), "cells" => index.cells,
        "date_range" => isempty(dates) ? nothing : Dict{String,Any}("min" => string(first(dates)), "max" => string(last(dates))),
        "sessions" => [Dict{String,Any}("session" => s, "date" => string(d)) for (s, d) in index.sessions],
        "segments" => segment_doc.(index.segments), "map_segments" => segment_doc.(index.map_segments))
end

"""The `RecordIndex` of a JSON document; refuses (`bad_data`) a malformed one."""
function RecordIndex(doc::AbstractDict)
    get(doc, "table", nothing) == RECORD_TABLE || refuse("bad_data", "the record index is not of table $(RECORD_TABLE)")
    segments(key) = Segment[Segment(Int(s["session"]), s["file"], s["sha256"], Int(s["rows"])) for s in doc[key]]
    sessions = Pair{Int,Date}[Int(e["session"]) => parse_date("the record index's session $(e["session"])", e["date"])
                              for e in doc["sessions"]]
    return RecordIndex(doc["config_hash"], doc["declaration_hash"], parse_date("the record index's read_bound", doc["read_bound"]),
                       parse_date("the record index's seal", doc["seal"]), string_list("the record index's cells", doc["cells"]),
                       sessions, segments("segments"), segments("map_segments"))
end

"""Write the index into `dir` atomically; returns its sha256."""
write_index(dir::AbstractString, index::RecordIndex) = write_json_atomic(joinpath(dir, RECORD_INDEX), index_doc(index))

"""
    read_index(dir; sha256)

The `RecordIndex` in `dir` after its bytes match `sha256`; refuses (`bad_data`) otherwise.
"""
function read_index(dir::AbstractString; sha256::AbstractString)
    path = joinpath(dir, RECORD_INDEX)
    isfile(path) || refuse("bad_data", "no record index at $(path)")
    bytes = read(path)
    bytes2hex(SHA.sha256(bytes)) == sha256 || refuse("bad_data", "the sha256 of $(path) is not $(sha256)")
    doc = DskitJuMP.parse_json(String(bytes))
    doc isa Dict{String,Any} || refuse("bad_data", "the record index $(path) is not a JSON object")
    return RecordIndex(doc)
end

"""The columns of `rows` (NamedTuples of one type) plus a column `appended_at` of `session`."""
function record_columns(rows::AbstractVector{Row}, session::Int) where {Row}
    names = fieldnames(Row)
    cols = NamedTuple{names}(Tuple(fieldtype(Row, f)[getfield(r, f) for r in rows] for f in names))
    return merge(cols, (appended_at=fill(Int64(session), length(rows)),))
end

"""
    write_segments!(index, dir, tick, state, names)

At the cutoff `tick` (before retirement): write the joint-record rows appended at this cutoff
(those past the rows the index already holds) with `appended_at`, and the map version stamped at
this cutoff as (stamped_at, cell, values); add the session's dated entry and the segments to
`index` and rewrite it. Refuses (`bad_data`) a tick without a date and a session or date that
does not follow the index's last. Returns the index's sha256.
"""
function write_segments!(index::RecordIndex, dir::AbstractString, tick::Tick, state, names::NamedTuple)
    tick.date === nothing && refuse("bad_data", "cutoff $(tick.next) has no date: segments are written only from dated ticks")
    if !isempty(index.sessions)
        (s, d) = last(index.sessions)
        (tick.next > s && tick.date > d) ||
            refuse("bad_data", "cutoff $(tick.next) ($(tick.date)) does not follow the index's last ($(s), $(d))")
    end
    mkpath(dir)
    rows = getfield(state, names.record).rows
    held = sum((seg.rows for seg in index.segments); init=0)
    if length(rows) > held
        file = "record-$(tick.next).arrow"
        new = rows[held + 1:end]
        sha = write_atomic(joinpath(dir, file), arrow_bytes(record_columns(new, tick.next)))
        push!(index.segments, Segment(tick.next, file, sha, length(new)))
    end
    maps = getfield(state, names.map)
    if haskey(maps.versions, tick.next)
        values = version(maps, tick.next)
        cells = size(values, 1)
        file = "map-$(tick.next).arrow"
        sha = write_atomic(joinpath(dir, file), arrow_bytes((stamped_at=fill(Int64(tick.next), cells),
                                                             cell=collect(Int64, 1:cells),
                                                             values=Vector{Float64}[values[g, :] for g in 1:cells])))
        push!(index.map_segments, Segment(tick.next, file, sha, cells))
    end
    push!(index.sessions, tick.next => tick.date)
    return write_index(dir, index)
end

"""
    check_record(index; read_bound, through)

The joint-record segments a reader under `read_bound` may open up to cutoff `through`, after the
refusals of ADR-0334 D9 (`bound`, naming both bounds or the session): the index was written under
a later read_bound or its seal is below the reader's; a segment to open names a session the
index's table lacks, or one dated at or past `read_bound`. One function, used by `read_record`
and by every task that consumes a record.
"""
function check_record(index::RecordIndex; read_bound::Date, through::Integer)
    index.read_bound <= read_bound ||
        refuse("bound", "the record was written under read_bound $(index.read_bound), later than this " *
                        "reader's read_bound $(read_bound)")
    index.seal >= read_bound ||
        refuse("bound", "the record's seal $(index.seal) is below this reader's read_bound $(read_bound)")
    dated = Dict(index.sessions)
    opened = Segment[s for s in index.segments if s.session <= through]
    for seg in opened
        haskey(dated, seg.session) ||
            refuse("bound", "the record's segment of session $(seg.session) names a session its index does not date")
        dated[seg.session] < read_bound ||
            refuse("bound", "the record's session $(seg.session) is dated $(dated[seg.session]), at or past " *
                            "read_bound $(read_bound)")
    end
    return opened
end

"""
    read_record(dir; sha256, read_bound, through)

The joint-record rows of the record in `dir` appended at cutoffs up to `through`, as NamedTuples
with `appended_at`. `read_bound` is required (a `Date` or a `YYYY-MM-DD` string). Calls
`check_record`, then opens only the segments it returns, each after its sha256 matches; refuses
(`bound`) a row whose origin or cutoff is a session the index does not date.
"""
function read_record(dir::AbstractString; sha256::AbstractString, read_bound, through::Integer)
    bound = read_bound isa Date ? read_bound : parse_date("read_bound", read_bound)
    index = read_index(dir; sha256)
    dated = Dict(index.sessions)
    rows = NamedTuple[]
    for seg in check_record(index; read_bound=bound, through)
        path = joinpath(dir, seg.file)
        isfile(path) || refuse("bad_data", "the record segment $(path) is missing")
        bytes = read(path)
        bytes2hex(SHA.sha256(bytes)) == seg.sha256 || refuse("bad_data", "the record segment $(path) does not match its sha256")
        t = DskitJuMP.arrow_table(seg.file, bytes)
        names = Tuple(Symbol(n) for n in DskitJuMP.Arrow.Tables.columnnames(t))
        for i in 1:seg.rows
            row = NamedTuple{names}(Tuple(DskitJuMP.Arrow.Tables.getcolumn(t, n)[i] for n in names))
            for field in RECORD_SESSION_FIELDS
                haskey(dated, getfield(row, field)) ||
                    refuse("bound", "a record row names session $(getfield(row, field)) ($(field)), which the index does not date")
            end
            push!(rows, row)
        end
    end
    return rows
end
