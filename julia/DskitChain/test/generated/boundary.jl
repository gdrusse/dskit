# Generated from declaration 'tiny' (sha256 baea616bc78d6a1f275d572d64a76bf268ed9d6bfb855fe1119ba2be10d91b70). Do not edit.
const BOUNDARY = (
    BoundarySpec(:forecasts, (:origin_date, :cell), (:origin_date, :settle_date), (:origin_date,), (:origin_date => Dates.Date, :cell => Int64, :settle_date => Dates.Date, :reason => String, :weights => Vector{Float64}, :centres => Vector{Float64}, :widths => Vector{Float64}, :level => Float64, :scale => Float64,), Dict{Symbol,Dict{String,Disposition}}(:reason => Dict{String,Disposition}("issued" => Issued(), "no_inputs" => Held(), "settles_past_seal" => Dropped()))),
    BoundarySpec(:observations, (:session,), (:session, :settle_session, :known_date), (:session, :settle_session, :known_date), (:session => Dates.Date, :settle_session => Dates.Date, :known_date => Dates.Date, :outcome => Float64,), Dict{Symbol,Dict{String,Disposition}}()),
)

const CHAIN = ChainSpec("tiny", "baea616bc78d6a1f275d572d64a76bf268ed9d6bfb855fe1119ba2be10d91b70", STATE, STEPS, BOUNDARY, Dict{Symbol,Int}(:G => 2, :Q => 3, :contract => 2, :scenario => 4, :knot => 3))
