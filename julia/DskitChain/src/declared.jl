# The types the generated files of a declaration target (ADR-0334 D4). Hand-written and
# written first: the generated state.jl, steps.jl and boundary.jl construct exactly these
# types with exactly these positional arguments, so a change here is a change of the ADR
# table in the same commit. It depends only on Dates and has no module wrapper: the
# package includes it unchanged.

using Dates

import Base: put!, get, append!

# --- retention: how one state symbol is held ------------------------------------------

"""How a state symbol is held between cutoffs."""
abstract type Retention end

"""A value carried unchanged until a step writes it."""
struct CarriedRetention <: Retention end

"""Rows only ever added."""
struct AppendOnlyRetention <: Retention end

"""One value per version key, retired when its rule holds."""
struct VersionedRetention <: Retention end

"""At most one row per key until its retire rule holds."""
struct KeyedRetention <: Retention end

"""
    Carried{T,N}(values)

A carried array of element type `T` and rank `N`.
"""
struct Carried{T,N}
    values::Array{T,N}
end

"""
    Versioned{T,N}(versions)

One array per integer version key. `put!(v, key, value)` stores a version, `version(v, key)`
reads it and `retire!(v, key)` drops it.
"""
struct Versioned{T,N}
    versions::Dict{Int,Array{T,N}}
end

put!(v::Versioned{T,N}, key::Int, value::Array{T,N}) where {T,N} = (v.versions[key] = value; v)
version(v::Versioned, key::Int) = v.versions[key]
retire!(v::Versioned, key::Int) = (delete!(v.versions, key); v)

"""
    Keyed{K,Row}(rows)

Rows of a `NamedTuple` type `Row` under a tuple-of-`Int` key of type `K`.
"""
struct Keyed{K,Row}
    rows::Dict{K,Row}
end

put!(k::Keyed{K,Row}, key::K, row::Row) where {K,Row} = (k.rows[key] = row; k)
get(k::Keyed{K}, key::K, default) where {K} = Base.get(k.rows, key, default)
retire!(k::Keyed{K}, key::K) where {K} = (delete!(k.rows, key); k)

"""
    AppendOnly{Row}(rows)

A growing list of `NamedTuple` rows; `append!(a, row)` adds one and nothing removes any.
"""
struct AppendOnly{Row}
    rows::Vector{Row}
end

append!(a::AppendOnly{Row}, row::Row) where {Row} = (push!(a.rows, row); a)

# --- retire rules: when a held row or version is dropped (ADR-0329 amendment 1 revision 1) ------

"""When the run loop retires part of a state symbol after a cutoff's last step."""
abstract type RetireRule end

"""Never retired: a carried or append-only state."""
struct Never <: RetireRule end

"""A keyed row is retired after the cutoff in which a step marked its key settled."""
struct WhenSettled <: RetireRule end

"""
    WhenNoKey(state, position)

A version `v` is retired after the cutoff when the keyed state `state` holds no row whose key
at `position` equals `v`.
"""
struct WhenNoKey <: RetireRule
    state::Symbol
    position::Int
end

"""
    StateSpec(id, retention, axes, eltype, retire)

One state symbol: its id, its retention type, its axis ids, its element type and its retire rule.
"""
struct StateSpec
    id::Symbol
    retention::Type{<:Retention}
    axes::Tuple{Vararg{Symbol}}
    eltype::DataType
    retire::RetireRule
end

# --- triggers, owners, dispositions -----------------------------------------------------

"""When a step runs."""
abstract type Trigger end
struct EveryCutoff <: Trigger end
struct AtSettlement <: Trigger end
struct AtSolve <: Trigger end

"""A step that runs at the first cutoff of each `period`."""
struct AtPeriodStart <: Trigger
    period::Symbol
end

"""Who runs a step: another process (`External`) or this one (`Local`)."""
abstract type Owner end
struct External <: Owner end
struct Local <: Owner end

"""What happens to a boundary row by one reason value."""
abstract type Disposition end
struct Issued <: Disposition end
struct Held <: Disposition end
struct Dropped <: Disposition end

"""
    StepSpec(id, label, stage, trigger, owner, reads, writes)

One update step; a read is `(id, :cut)` or `(id, :next)`.
"""
struct StepSpec
    id::Symbol
    label::String
    stage::String
    trigger::Trigger
    owner::Owner
    reads::Tuple{Vararg{Tuple{Symbol,Symbol}}}
    writes::Tuple{Vararg{Symbol}}
end

"""
    BoundarySpec(id, keys, date_fields, bounded_date_fields, fields, dispositions)

One boundary file: its key fields, its date fields, the dates a run's read bound applies to,
its typed fields, and per string field with declared values the disposition of each value.
"""
struct BoundarySpec
    id::Symbol
    keys::Tuple{Vararg{Symbol}}
    date_fields::Tuple{Vararg{Symbol}}
    bounded_date_fields::Tuple{Vararg{Symbol}}
    fields::Tuple{Vararg{Pair{Symbol,DataType}}}
    dispositions::Dict{Symbol,Dict{String,Disposition}}
end

"""
    ChainSpec(name, hash, state, steps, boundary, sizes, limits)

A whole declared chain: the declaration's name and hash, its state, step and boundary
tables, its fixed set sizes and the limits of the sets declared `{at_most: n}`.
"""
struct ChainSpec
    name::String
    hash::String
    state::Tuple
    steps::Tuple
    boundary::Tuple
    sizes::Dict{Symbol,Int}
    limits::Dict{Symbol,Int}
end

"""`step!(::Val{id}, view, tick, env)`: the method each Local step of the declaration defines."""
function step! end
