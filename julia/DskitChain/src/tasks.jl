# The task registry and the batch entry (ADR-0328 amendment 2). A task is a `RunTask` value
# registered under a name; `main` looks the config's `task` up and calls `run_task`, so the
# base never branches on a task name. Exit codes: 0 ran, 3 refused (a `Refusal` is a result),
# 1 any other error.

"""The receipt a finished run writes under the output root."""
const RUN_RECEIPT = "receipt.json"

"""A batch task: one method `run_task(task, config, launch)` returning a JSON-able result."""
abstract type RunTask end

"""
    run_task(task, config, launch)

Run `task` on the `RunConfig` `config` and return its result (written into the run receipt).
`launch` is the launch receipt `main` checked (`check_launch`): a task takes the run's hash,
read_bound and seal from it. Each task type adds one method; there is no fallback.
"""
function run_task end

"""The registered tasks, by name."""
const TASKS = Dict{String,RunTask}()

"""
    register_task!(name, task)

Register `task` under `name`. Registering an equal task again is a no-op (module init runs
once per process, but a child may register at its own init); a different task under a name
already taken refuses (`bad_config`), naming it.
"""
function register_task!(name::AbstractString, task::RunTask)
    existing = get(TASKS, name, nothing)
    (existing === nothing || existing == task) ||
        refuse("bad_config", "a different task is already registered as $(repr(name))")
    TASKS[String(name)] = task
    return task
end

"""The task registered as `name`; refuses (`unknown_task`) naming it when there is none."""
function registered_task(name::AbstractString)
    task = get(TASKS, name, nothing)
    task === nothing && refuse("unknown_task", "no task registered as $(repr(name)); known: " *
                                               "$(sort!(collect(keys(TASKS))))")
    return task
end

"""The Julia version and the versions of DskitChain and of the packages DskitJuMP reports."""
chain_versions() = Dict{String,Any}("julia" => string(VERSION),
                                    "packages" => merge(DskitJuMP.package_versions(),
                                                        Dict{String,Any}("DskitChain" => string(pkgversion(@__MODULE__)))))

"""The task that reports the versions a run would use, and reads nothing."""
struct Describe <: RunTask end

run_task(::Describe, ::RunConfig, launch) = chain_versions()

"""
    write_atomic(path, bytes)

Write `bytes` to `path` atomically (a temporary file in the same directory, then a rename) and
return their sha256 as hex. Every file a run writes goes through this.
"""
function write_atomic(path::AbstractString, bytes::AbstractVector{UInt8})
    temp, io = mktemp(dirname(path))
    try
        write(io, bytes)
        flush(io)
    finally
        close(io)
    end
    mv(temp, path; force=true)
    return bytes2hex(SHA.sha256(bytes))
end

"""`body` as canonical JSON (sorted keys) and one newline, written by `write_atomic`; returns its sha256."""
write_json_atomic(path::AbstractString, body) =
    write_atomic(path, Vector{UInt8}(DskitJuMP.canonical_json(body) * "\n"))

"""
    write_receipt(config, body)

Write `body` as `receipt.json` under the output root, atomically.
"""
function write_receipt(config::RunConfig, body::AbstractDict)
    target = joinpath(output_root(config), RUN_RECEIPT)
    write_json_atomic(target, body)
    return target
end

"""The sha256 of the config's declaration file, verified by reading it, or `nothing`."""
function declaration_sha256(config::RunConfig)
    haskey(config.doc, "declaration") || return nothing
    ref = setting(config, "declaration")
    verified_path(config, ref)
    return ref["sha256"]
end

"""
    main(args = ARGS)

The batch entry: `args` are the config path and the launcher's hash. Checks the launch
receipt, runs the registered task and writes the run receipt (the hash, the declaration's
sha256, the Julia and package versions, the task, the bound and seal of the launch receipt and
the task's result). Returns the exit code: 0 ran, 3 refused (one line on stderr), 1 error. The
launcher's entry expression is `exit(<module>.main())`.
"""
function main(args::AbstractVector{<:AbstractString}=ARGS)
    try
        length(args) == 2 ||
            refuse("bad_config", "main takes the config path and the launcher's hash; got $(length(args)) arguments")
        config = RunConfig(args[1])
        hash = String(args[2])
        launch = check_launch(config, hash)
        name = setting(config, "task")
        name isa String || refuse("bad_config", "task must be a name")
        task = registered_task(name)
        declared = declaration_sha256(config)
        result = run_task(task, config, launch)
        versions = chain_versions()
        write_receipt(config, Dict{String,Any}(
            "hash" => hash, "declaration_sha256" => declared, "task" => name,
            "julia" => versions["julia"], "packages" => versions["packages"],
            "read_bound" => launch["read_bound"], "seal" => get(launch, "seal", nothing),
            "result" => result))
        return 0
    catch err
        err isa InterruptException && rethrow()
        if err isa Refusal
            println(stderr, "refused: ", err.kind, ": ", err.message)
            return 3
        end
        println(stderr, "error: ", sprint(showerror, err, catch_backtrace()))
        return 1
    end
end
