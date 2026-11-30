# Generated from declaration 'tiny' (sha256 fb0a123b2b12b3aca3ceca929e7869cee05c456819b167aeea2dd67002cf701e). Do not edit.
const BOUNDARY = (
    BoundarySpec(:forecasts, (:origin, :cell), (:origin_date, :settle_date), (:origin_date,), (:origin => Int64, :origin_date => Dates.Date, :cell => Int64, :settle_date => Dates.Date, :reason => String, :weights => Vector{Float64}, :centres => Vector{Float64}, :widths => Vector{Float64}, :level => Float64, :scale => Float64,), Dict{Symbol,Dict{String,Disposition}}(:reason => Dict{String,Disposition}("issued" => Issued(), "no_inputs" => Held(), "settles_past_seal" => Dropped()))),
    BoundarySpec(:settlements, (:origin, :cell), (:settle_date, :known_date), (:settle_date, :known_date), (:origin => Int64, :cell => Int64, :outcome => Float64, :settle_session => Int64, :settle_date => Dates.Date, :known_session => Int64, :known_date => Dates.Date,), Dict{Symbol,Dict{String,Disposition}}()),
    BoundarySpec(:sessions, (:session,), (:session_date,), (:session_date,), (:session => Int64, :session_date => Dates.Date, :quarter => Bool,), Dict{Symbol,Dict{String,Disposition}}()),
    BoundarySpec(:offers, (:session, :cell), (:session_date,), (:session_date,), (:session => Int64, :session_date => Dates.Date, :cell => Int64, :cost => Float64, :size => Int64,), Dict{Symbol,Dict{String,Disposition}}()),
)

const CHAIN = ChainSpec("tiny", "fb0a123b2b12b3aca3ceca929e7869cee05c456819b167aeea2dd67002cf701e", STATE, STEPS, BOUNDARY, Dict{Symbol,Int}(:G => 2, :Q => 3, :contract => 2, :scenario => 4, :knot => 3), Dict{Symbol,Int}(:K => 4))
