# Generated from declaration 'tiny' (sha256 277096f0105864596de5d894792e9cb6304109e58a2e7d3ebb4d3b2fe24ca7a0). Do not edit.
struct ChainState
    M::Carried{Int64,1}
    A::Carried{Int64,2}
    pending::Keyed{Tuple{Int, Int},@NamedTuple{reason::String, weights::Vector{Float64}, centres::Vector{Float64}, widths::Vector{Float64}, level::Float64, scale::Float64}}
    Gamma::Versioned{Float64,2}
    H::AppendOnly{@NamedTuple{a::Int64, g::Int64, u::Float64, w::Float64}}
    hmax::Carried{Int64,1}
end

const STATE = (
    StateSpec(:M, CarriedRetention, (:g,), Int64, Never()),
    StateSpec(:A, CarriedRetention, (:g, :q), Int64, Never()),
    StateSpec(:pending, KeyedRetention, (:o, :g), @NamedTuple{reason::String, weights::Vector{Float64}, centres::Vector{Float64}, widths::Vector{Float64}, level::Float64, scale::Float64}, WhenSettled()),
    StateSpec(:Gamma, VersionedRetention, (:g, :q), Float64, WhenNoKey(:pending, 1)),
    StateSpec(:H, AppendOnlyRetention, (), @NamedTuple{a::Int64, g::Int64, u::Float64, w::Float64}, Never()),
    StateSpec(:hmax, CarriedRetention, (:g,), Int64, Never()),
)

function initial_state(sizes::Dict{Symbol,Int})
    return ChainState(
        Carried(fill(Int64(0), sizes[:G])),
        Carried(fill(Int64(0), sizes[:G], sizes[:Q])),
        Keyed(Dict{Tuple{Int, Int},@NamedTuple{reason::String, weights::Vector{Float64}, centres::Vector{Float64}, widths::Vector{Float64}, level::Float64, scale::Float64}}()),
        Versioned(Dict{Int,Array{Float64,2}}()),
        AppendOnly(@NamedTuple{a::Int64, g::Int64, u::Float64, w::Float64}[]),
        Carried(fill(Int64(0), sizes[:G])),
    )
end
