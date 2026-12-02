# The run config of a batch run (ADR-0328 amendment 2). Python's launcher (`JuliaRun` in
# dskit/pipeline/libs/jump.py) hashes the config, checks the read bound and every file
# reference, writes the launch receipt and starts Julia with the config path and the hash.
# This side reads the config with the worker's strict parser, refuses a run that did not come
# through the launcher, and recomputes no hash.

"""The launch receipt the launcher writes under the output root (`LAUNCH_RECEIPT` in jump.py)."""
const LAUNCH_RECEIPT = "launch.json"

"""The note key every section allows (the identity strips it)."""
const NOTES_KEY = "notes"

"""
    RunConfig(path)

One run config: its absolute `path`, its directory `dir` (relative paths are taken from it,
as the launcher takes them) and the parsed document `doc`. Refuses (`bad_config`) a missing
file or a document that is not a JSON object; the parser refuses text that is not strict JSON.
"""
struct RunConfig
    path::String
    dir::String
    doc::Dict{String,Any}
end

function RunConfig(path::AbstractString)
    full = abspath(path)
    isfile(full) || refuse("bad_config", "no run config at $(full)")
    doc = DskitJuMP.parse_json(read(full, String))
    doc isa Dict{String,Any} || refuse("bad_config", "the run config $(full) is not a JSON object")
    return RunConfig(full, dirname(full), doc)
end

"""`text` as an absolute path; a relative one is taken from the config's directory."""
config_path(config::RunConfig, text::AbstractString) =
    normpath(isabspath(text) ? text : joinpath(config.dir, text))

"""
    setting(config, keys...)

The value at `keys` (`setting(config, "settings", "zeta")`). Refuses (`bad_config`), naming the
dotted path, when a key is absent, a parent is not an object, or the value is null: a run never
takes a null setting.
"""
function setting(config::RunConfig, keys::AbstractString...)
    node = config.doc
    for i in eachindex(keys)
        where = join(keys[1:i], ".")
        node isa Dict{String,Any} || refuse("bad_config", "$(join(keys[1:i-1], ".")) is not an object")
        haskey(node, keys[i]) || refuse("bad_config", "the run config has no $(where)")
        node = node[keys[i]]
    end
    node === nothing && refuse("bad_config", "$(join(keys, ".")) is null: a run never takes a null setting")
    return node
end

"""
    owned_section(config, name, keys)

The object at `name`, default deny: a key that is neither in `keys` nor `notes` refuses
(`bad_config`), naming it. A task calls this for every section it owns.
"""
function owned_section(config::RunConfig, name::AbstractString, keys)
    section = setting(config, name)
    section isa Dict{String,Any} || refuse("bad_config", "$(name) must be an object")
    for key in sort!(collect(Base.keys(section)))
        (key in keys || key == NOTES_KEY) || refuse("bad_config", "unknown key $(name).$(key)")
    end
    return section
end

"""The output root, `outputs.root` taken from the config's directory."""
function output_root(config::RunConfig)
    root = setting(config, "outputs", "root")
    root isa String || refuse("bad_config", "outputs.root must be a path")
    return config_path(config, root)
end

"""The sha256 of the bytes of the file at `path`, as hex."""
file_sha256(path::AbstractString) = open(io -> bytes2hex(SHA.sha256(io)), path)

"""
    parse_date(what, text)

The `Date` of `text`, which must be a `YYYY-MM-DD` string; refuses (`bad_data`) naming `what`.
Dates are compared as `Date` values, never as strings.
"""
function parse_date(what::AbstractString, text)
    (text isa String && occursin(r"^\d{4}-\d{2}-\d{2}$", text)) ||
        refuse("bad_data", "$(what) must be a YYYY-MM-DD date, got $(repr(text))")
    return try
        Date(text)
    catch
        refuse("bad_data", "$(what) is not a calendar date: $(repr(text))")
    end
end

"""
    verified_path(config, ref)

The absolute path of the file reference `ref` (`{path, sha256}`) after its bytes are read and
their sha256 matches; refuses (`bad_config`) a missing file or a mismatch. Julia reads no
referenced file without this.
"""
function verified_path(config::RunConfig, ref)
    (ref isa Dict{String,Any} && Set(keys(ref)) == Set(("path", "sha256")) &&
     ref["path"] isa String && ref["sha256"] isa String) ||
        refuse("bad_config", "a file reference is exactly {path, sha256}")
    path = config_path(config, ref["path"])
    isfile(path) || refuse("bad_config", "no file at $(path)")
    actual = file_sha256(path)
    actual == ref["sha256"] ||
        refuse("bad_config", "the sha256 of $(path) is $(actual), not $(ref["sha256"])")
    return path
end

"""
    check_launch(config, hash)

The launch receipt under the output root, after checking it is the receipt of this run: it
exists, its hash is `hash` (the launcher's argument) and its read_bound is the config's.
Refuses (`launch`) otherwise: a run that did not come through the launcher does not start.
A task copies `read_bound` and `seal` from the returned receipt.
"""
function check_launch(config::RunConfig, hash::AbstractString)
    root = output_root(config)
    path = joinpath(root, LAUNCH_RECEIPT)
    isfile(path) || refuse("launch", "no launch receipt $(LAUNCH_RECEIPT) under $(root): a run " *
                                     "starts only through the launcher (python -m dskit.pipeline.libs.jump run)")
    receipt = DskitJuMP.parse_json(read(path, String))
    receipt isa Dict{String,Any} || refuse("launch", "the launch receipt $(path) is not a JSON object")
    got = get(receipt, "hash", nothing)
    got == hash || refuse("launch", "the launch receipt's hash $(repr(got)) is not this run's $(repr(hash))")
    bound = setting(config, "boundary", "read_bound")
    mine = get(receipt, "read_bound", nothing)
    mine == bound ||
        refuse("launch", "the launch receipt's read_bound $(repr(mine)) is not the config's $(repr(bound))")
    return receipt
end
