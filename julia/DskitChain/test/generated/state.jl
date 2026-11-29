# Generated from declaration 'tiny' (sha256 baea616bc78d6a1f275d572d64a76bf268ed9d6bfb855fe1119ba2be10d91b70). Do not edit.
struct ChainState
    M::Carried{Int64,1}
    A::Carried{Int64,2}
    Gamma::Versioned{Float64,2}
    pending::Keyed{Tuple{Int, Int},@NamedTuple{reason::String, weights::Vector{Float64}, centres::Vector{Float64}, widths::Vector{Float64}, level::Float64, scale::Float64}}
    H::AppendOnly{@NamedTuple{a::Int64, g::Int64, u::Float64, w::Float64}}
    hmax::Carried{Int64,1}
end

const STATE = (
    StateSpec(:M, CarriedRetention, (:g,), Int64),
    StateSpec(:A, CarriedRetention, (:g, :q), Int64),
    StateSpec(:Gamma, VersionedRetention, (:g, :q), Float64),
    StateSpec(:pending, KeyedRetention, (:o, :g), @NamedTuple{reason::String, weights::Vector{Float64}, centres::Vector{Float64}, widths::Vector{Float64}, level::Float64, scale::Float64}),
    StateSpec(:H, AppendOnlyRetention, (), @NamedTuple{a::Int64, g::Int64, u::Float64, w::Float64}),
    StateSpec(:hmax, CarriedRetention, (:g,), Int64),
)

function initial_state(sizes::Dict{Symbol,Int})
    return ChainState(
        Carried(fill(Int64(0), sizes[:G])),
        Carried(fill(Int64(0), sizes[:G], sizes[:Q])),
        Versioned(Dict{Int,Array{Float64,2}}()),
        Keyed(Dict{Tuple{Int, Int},@NamedTuple{reason::String, weights::Vector{Float64}, centres::Vector{Float64}, widths::Vector{Float64}, level::Float64, scale::Float64}}()),
        AppendOnly(@NamedTuple{a::Int64, g::Int64, u::Float64, w::Float64}[]),
        Carried(fill(Int64(0), sizes[:G])),
    )
end
