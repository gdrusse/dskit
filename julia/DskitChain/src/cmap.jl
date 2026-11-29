# The correction map: a piecewise-linear increasing map of [0, 1] through (0, 0), the
# thresholds with their values, and (1, 1).

"""
    ThresholdMap(thresholds, values)

The map through `(0, 0)`, `(thresholds[i], values[i])` and `(1, 1)`. Thresholds are strictly
increasing inside (0, 1); values are non-decreasing inside [0, 1].
"""
struct ThresholdMap
    xs::Vector{Float64}
    ys::Vector{Float64}

    function ThresholdMap(thresholds::AbstractVector, values::AbstractVector)
        t, v = Float64.(thresholds), Float64.(values)
        length(t) == length(v) || refuse("bad_data", "a map needs one value per threshold")
        (all(x -> 0 < x < 1, t) && issorted(t; lt=<=)) ||
            refuse("bad_data", "map thresholds must be strictly increasing inside (0, 1)")
        (all(y -> 0 <= y <= 1, v) && issorted(v)) ||
            refuse("bad_data", "map values must be non-decreasing inside [0, 1]")
        return new([0.0; t; 1.0], [0.0; v; 1.0])
    end
end

"""Interpolate `x` along `from` and read `to` (both non-decreasing; ties take the first)."""
function interpolate(from::Vector{Float64}, to::Vector{Float64}, x::Real)
    i = clamp(searchsortedlast(from, x), 1, length(from) - 1)
    span = from[i + 1] - from[i]
    span == 0 && return to[i]
    return to[i] + (x - from[i]) / span * (to[i + 1] - to[i])
end

"""The map's value at `x` in [0, 1]."""
function map_apply(m::ThresholdMap, x::Real)
    (isfinite(x) && 0 <= x <= 1) || refuse("bad_data", "map_apply needs x in [0, 1], got $x")
    return interpolate(m.xs, m.ys, x)
end

"""The point whose image is `y` (the map's inverse; a flat stretch returns its right end)."""
function map_invert(m::ThresholdMap, y::Real)
    (isfinite(y) && 0 <= y <= 1) || refuse("bad_data", "map_invert needs y in [0, 1], got $y")
    return interpolate(m.ys, m.xs, y)
end
