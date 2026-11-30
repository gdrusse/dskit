# Checkpoints of a chain run (ADR-0334 D2): every state symbol by its spec, one Arrow file per
# symbol written by one method per container type, the tallies, and a JSON manifest with the
# config hash, the declaration hash, the cutoff, the file list and the state digest. A resumed
# run refuses any difference. The run never deletes a checkpoint.

"""The manifest file of one checkpoint directory."""
const CHECKPOINT_MANIFEST = "checkpoint.json"

"""
    save(container, path)

Write one carried container to the Arrow file `path` and return the file's sha256; one method
per container type. A `Carried` or `Versioned` array keeps its dimensions, a `Keyed` store its
keys (sorted), an `AppendOnly` record its rows in order.
"""
function save end

"""
    load(T, path)

The container of type `T` that `save` wrote to `path`; one method per container type.
"""
function load end

"""The Arrow IPC file bytes (not a stream) of the named-tuple table `columns`."""
function arrow_bytes(columns::NamedTuple)
    io = IOBuffer()
    DskitJuMP.Arrow.write(io, columns; file=true)
    return take!(io)
end

"""The Arrow table of the file at `path` (checked by its manifest before this is called)."""
arrow_file(path::AbstractString) = DskitJuMP.arrow_table(basename(path), read(path))

"""A loaded Arrow value as `T` (a list column comes back as a view)."""
loaded(::Type{T}, v) where {T} = convert(T, v)
loaded(::Type{Vector{T}}, v) where {T} = Vector{T}(v)

save(c::Carried{T,N}, path::AbstractString) where {T,N} =
    write_atomic(path, arrow_bytes((dims=[collect(Int64, size(c.values))], values=[vec(copy(c.values))])))

function load(::Type{Carried{T,N}}, path::AbstractString) where {T,N}
    t = arrow_file(path)
    return Carried{T,N}(reshape(Vector{T}(t.values[1]), Tuple(Int.(t.dims[1]))...))
end

function save(v::Versioned{T,N}, path::AbstractString) where {T,N}
    keys_ = sort!(collect(keys(v.versions)))
    return write_atomic(path, arrow_bytes((key=Int64[k for k in keys_],
                                           dims=Vector{Int64}[collect(Int64, size(v.versions[k])) for k in keys_],
                                           values=Vector{T}[vec(copy(v.versions[k])) for k in keys_])))
end

function load(::Type{Versioned{T,N}}, path::AbstractString) where {T,N}
    t = arrow_file(path)
    versions = Dict{Int,Array{T,N}}(Int(t.key[i]) => reshape(Vector{T}(t.values[i]), Tuple(Int.(t.dims[i]))...)
                                    for i in eachindex(t.key))
    return Versioned{T,N}(versions)
end

"""The column names of a key of `n` positions."""
key_columns(n::Int) = Tuple(Symbol("key_", i) for i in 1:n)

function save(k::Keyed{K,Row}, path::AbstractString) where {K,Row}
    keys_ = sort!(collect(keys(k.rows)))
    n = fieldcount(K)
    keycols = NamedTuple{key_columns(n)}(Tuple(Int64[key[i] for key in keys_] for i in 1:n))
    rowcols = NamedTuple{fieldnames(Row)}(Tuple(fieldtype(Row, f)[getfield(k.rows[key], f) for key in keys_]
                                                for f in fieldnames(Row)))
    return write_atomic(path, arrow_bytes(merge(keycols, rowcols)))
end

function load(::Type{Keyed{K,Row}}, path::AbstractString) where {K,Row}
    t = arrow_file(path)
    n = fieldcount(K)
    rows = Dict{K,Row}()
    for i in 1:length(getproperty(t, key_columns(n)[1]))
        key = K(Tuple(Int(getproperty(t, c)[i]) for c in key_columns(n)))
        rows[key] = Row(Tuple(loaded(fieldtype(Row, f), getproperty(t, f)[i]) for f in fieldnames(Row)))
    end
    return Keyed{K,Row}(rows)
end

save(a::AppendOnly{Row}, path::AbstractString) where {Row} =
    write_atomic(path, arrow_bytes(NamedTuple{fieldnames(Row)}(Tuple(fieldtype(Row, f)[getfield(r, f) for r in a.rows]
                                                                     for f in fieldnames(Row)))))

function load(::Type{AppendOnly{Row}}, path::AbstractString) where {Row}
    t = arrow_file(path)
    fields = fieldnames(Row)
    n = length(getproperty(t, fields[1]))
    return AppendOnly{Row}(Row[Row(Tuple(loaded(fieldtype(Row, f), getproperty(t, f)[i]) for f in fields)) for i in 1:n])
end

"""The digest of a checkpoint: a sha256 over each state id and its file's sha256, in spec order."""
checkpoint_digest(files) = bytes2hex(SHA.sha256(join(("$(f["id"]):$(f["sha256"])" for f in files), ";")))

"""The tallies as JSON."""
tallies_doc(t::Tallies) = Dict{String,Any}("settled" => t.settled, "skipped_unissued" => t.skipped_unissued,
                                           "dropped" => t.dropped)

"""The tallies of a checkpoint manifest's `tallies`."""
function tallies_of(doc)
    counts(x) = Dict{String,Int}(String(k) => Int(v) for (k, v) in x)
    return Tallies(Int(doc["settled"]), counts(doc["skipped_unissued"]), counts(doc["dropped"]))
end

"""
    save_state(dir, chain, state, tallies, meta)

Write a checkpoint into `dir` (created): one Arrow file per state symbol of `chain.state`, then
the manifest (last, atomically) with `meta.config_hash`, `meta.declaration_hash`,
`meta.cutoff`, the file list {id, file, sha256}, the digest, the tallies and `meta.extra` (a
JSON object a task keeps with the checkpoint). Returns the digest.
"""
function save_state(dir::AbstractString, chain::ChainSpec, state, tallies::Tallies, meta::NamedTuple)
    mkpath(dir)
    files = Dict{String,Any}[]
    for spec in chain.state
        file = "$(spec.id).arrow"
        sha = save(getfield(state, spec.id), joinpath(dir, file))
        push!(files, Dict{String,Any}("id" => String(spec.id), "file" => file, "sha256" => sha))
    end
    digest = checkpoint_digest(files)
    write_json_atomic(joinpath(dir, CHECKPOINT_MANIFEST), Dict{String,Any}(
        "config_hash" => meta.config_hash, "declaration_hash" => meta.declaration_hash,
        "cutoff" => meta.cutoff, "files" => files, "digest" => digest, "tallies" => tallies_doc(tallies),
        "extra" => meta.extra))
    return digest
end

"""
    load_state(dir, chain, meta)

The checkpoint in `dir` as `(state, tallies, cutoff, extra)`, the state of type
`meta.state_type`. Refuses (`resume`) a missing manifest, a config hash or declaration hash
other than `meta`'s, a file list other than the ids of `chain.state` in order, a missing file,
a file whose sha256 is not its entry's, and a digest that does not match the files.
"""
function load_state(dir::AbstractString, chain::ChainSpec, meta::NamedTuple)
    path = joinpath(dir, CHECKPOINT_MANIFEST)
    isfile(path) || refuse("resume", "no checkpoint manifest at $(path)")
    doc = DskitJuMP.parse_json(read(path, String))
    doc isa Dict{String,Any} || refuse("resume", "the checkpoint manifest $(path) is not a JSON object")
    get(doc, "config_hash", nothing) == meta.config_hash ||
        refuse("resume", "the checkpoint was written by config hash $(repr(get(doc, "config_hash", nothing))), " *
                         "not this run's $(repr(meta.config_hash))")
    get(doc, "declaration_hash", nothing) == meta.declaration_hash ||
        refuse("resume", "the checkpoint was written by declaration hash $(repr(get(doc, "declaration_hash", nothing))), " *
                         "not this run's $(repr(meta.declaration_hash))")
    files = doc["files"]
    ids = [f["id"] for f in files]
    ids == [String(s.id) for s in chain.state] ||
        refuse("resume", "the checkpoint holds $(ids); the declaration's state is $([s.id for s in chain.state])")
    for f in files
        file = joinpath(dir, f["file"])
        isfile(file) || refuse("resume", "the checkpoint file $(file) of $(f["id"]) is missing")
        file_sha256(file) == f["sha256"] || refuse("resume", "the checkpoint file $(file) does not match its sha256")
    end
    checkpoint_digest(files) == doc["digest"] || refuse("resume", "the checkpoint's digest does not match its files")
    T = meta.state_type
    byid = Dict(Symbol(f["id"]) => joinpath(dir, f["file"]) for f in files)
    Set(fieldnames(T)) == Set(keys(byid)) ||
        refuse("resume", "the state type $(T) holds $(fieldnames(T)); the checkpoint holds $(ids)")
    state = T((load(fieldtype(T, id), byid[id]) for id in fieldnames(T))...)
    return (; state, tallies=tallies_of(doc["tallies"]), cutoff=Int(doc["cutoff"]), extra=doc["extra"])
end

"""The checkpoint directory of `cutoff` under `root`."""
checkpoint_dir(root::AbstractString, cutoff::Int) = joinpath(root, "checkpoints", "cutoff-$(cutoff)")

"""The checkpoint directory of the latest cutoff under `root` that has a manifest, or `nothing`."""
function latest_checkpoint(root::AbstractString)
    base = joinpath(root, "checkpoints")
    isdir(base) || return nothing
    found = Int[]
    for name in readdir(base)
        m = match(r"^cutoff-(\d+)$", name)
        m === nothing || !isfile(joinpath(base, name, CHECKPOINT_MANIFEST)) || push!(found, parse(Int, m[1]))
    end
    return isempty(found) ? nothing : checkpoint_dir(root, maximum(found))
end
