# The Program contract: one abstract type, its hooks, and the registry by name.
#
# A concrete program is a singleton subtype of `Program`. It declares its contract
# (`program_name`, `schema`, `variable_groups`, `components`), parses wire values into
# its own typed structs (`typed_data`, `typed_params`), and builds into the one flat
# model it is handed (`build!`). Everything else has a default. The base never branches
# on a program's name: it calls these hooks and Julia dispatches.

"""
    Program

The abstract type of a JuMP program the worker can build.

Required hooks, for a concrete `P <: Program`:

- `program_name(p)::String`: the registry name.
- `schema(p)::Schema`: the declared data contract (field types and dimensions).
- `variable_groups(p)::Vector{GroupSpec}`: the addressable variable groups.
- `typed_data(p, columns::Columns)`: the validated typed data struct (`D`).
- `typed_params(p, raw::Dict{String,Any}, attached::Vector{String})`: the typed params
  (`Q`); `Refusal("bad_request", ...)` when the program cannot build from them.
- `build!(model, p, setup::Setup{D,Q})`: add variables, constraints and the objective;
  return the program's state `S` (its variable and constraint references).
- `solution(p, state, setup, at)`: the named values to return; `at(v)` is variable
  `v`'s value at the point (an integer variable's already rounded), `at === nothing`
  when there is no point. The point is the last solve's, or a search's incumbent.
- `variables(p, state)`: one array of `VariableRef` per group of `variable_groups`,
  in that order, each shaped by the group's index dimensions.
- `constraint_groups(p, state, setup)`: the named constraint containers, in record
  order, as `Pair{String, Vector{<:ConstraintRef}}`.

Optional hooks: `components(p)` (default none), `signature(p, columns)` (default: the
spec's shape digest), `has_update(p)` with `update!(model, p, state, old, new)`
(default: no in-place update, so a change rebuilds), `direct_mode(p)` (default true),
`check_outcome(p, outcome, params)` (default: accept), and `param_names(p)` (no default;
only `exact_params` calls it, for a program whose `typed_params` opts in).

# Examples

    struct Tiny <: Program end
    DskitJuMP.program_name(::Tiny) = "tiny"
    # ... the other required hooks ...
    register_program!(Tiny())
"""
abstract type Program end

"""
    GroupSpec(name, index, domain)

A variable group as `describe` publishes it: its name, its index dimension names, and
its domain (`"binary"`, `"integer"` or `"continuous"`).
"""
struct GroupSpec
    name::String
    index::Vector{String}
    domain::String
end

"""The variable domains the wire knows."""
const DOMAINS = ("binary", "integer", "continuous")

"""
    Setup{D,Q}(data, params, params_json, attached)

What a model is built from: the typed data, the typed params, the params' canonical
JSON (for equality), and the attached optional components, sorted.
"""
struct Setup{D,Q}
    data::D
    params::Q
    params_json::String
    attached::Vector{String}
end

# --- required hooks --------------------------------------------------------------

"""The registry name of program `p`."""
function program_name end

"""The declared data contract of program `p` (a `Schema`)."""
function schema end

"""The addressable variable groups of program `p` (`Vector{GroupSpec}`)."""
function variable_groups end

"""Program `p`'s typed data struct from validated `columns`."""
function typed_data end

"""Program `p`'s typed params from the raw object and the attached components."""
function typed_params end

"""Build program `p` into `model` from `setup`; return the program's state."""
function build! end

"""The solution object of program `p` (JSON-able) at the point `at` reads (`nothing`: none)."""
function solution end

"""One `VariableRef` array per variable group of `p`, in declaration order."""
function variables end

"""The named constraint containers of `p` for the solve record, in record order."""
function constraint_groups end

# --- optional hooks with defaults ------------------------------------------------

"""The names of program `p`'s optional constraint groups (default none)."""
components(::Program) = String[]

"""Whether program `p` changes a live model in place (`update!`); default false."""
has_update(::Program) = false

"""
    update!(model, p, state, old::Setup, new::Setup)

Change the live `model` from `old` to `new` in place (numbers and components only; the
shape never changes here). Only called when `has_update(p)`.
"""
function update! end

"""
    param_names(p)

The exact param names of program `p`, a tuple of strings (ADR-0333). Optional, and with
no fallback method on purpose: a fallback would hide a program that forgot its names.
Only `exact_params` calls it, so a program needs a method only when its `typed_params`
opts in by calling `exact_params`.
"""
function param_names end

"""
    exact_params(p, raw)

`raw` itself when its keys are exactly `param_names(p)`; otherwise the refusal
`bad_request` naming the missing and the extra names. A program opts in by calling it
from `typed_params` before it reads any value; a `ScenarioRule` (rules.jl) always does.
The refusal names `p` by `params_owner(p)`.
"""
function exact_params(p, raw::Dict{String,Any})
    names = param_names(p)
    absent = sort!(String[n for n in names if !haskey(raw, n)])
    extra = sort!(String[k for k in keys(raw) if !(k in names)])
    isempty(absent) && isempty(extra) && return raw
    refuse("bad_request", "$(params_owner(p)) params are exactly $(String[n for n in names]): " *
                          "missing $(absent), extra $(extra)")
end

"""The name `exact_params` gives the owner of params `p`: a program's registry name."""
params_owner(p::Program) = program_name(p)

"""
    check_outcome(p, outcome, params)

A guard on the exact recompute of a solve's outcome (ADR-0333): the caller recomputes
the outcome from the data and the solution, never from solver values, and hands it here
with the program's typed params. Default for every program: accept (return `nothing`).
A program with a guard adds a method that refuses (`Refusal`) an outcome it must not
accept, such as one past a row the solver met only to its tolerance.
"""
check_outcome(::Program, outcome, params) = nothing

"""
    direct_mode(p)

Whether program `p` builds into a `direct_model` (default true). Direct mode keeps no
second copy of the model in a cache, so every in-place edit reaches the solver at once
and the memory is the solver's alone; it has no bridges, so a program whose
constraints need a bridge the solver lacks returns false and gets a cached model.
"""
direct_mode(::Program) = true

"""
    signature(p, columns)

The shape key of program `p`'s data (default: the spec's `shape:` digest over every
dimension's name, length and labels).
"""
signature(p::Program, columns::Columns) = shape_signature(schema(p), columns)

# --- the registry ----------------------------------------------------------------

"""The programs this worker knows, by registry name."""
const PROGRAMS = Dict{String,Program}()

"""
    register_program!(p)

Register program `p` under `program_name(p)` (replacing one of the same name).
"""
function register_program!(p::Program)
    PROGRAMS[program_name(p)] = p
    return p
end

"""The registered program named `name`, or the refusal `unknown_program` naming it."""
function lookup_program(name::String)
    p = get(PROGRAMS, name, nothing)
    p === nothing && refuse("unknown_program", "no program named $(repr(name))")
    return p
end
