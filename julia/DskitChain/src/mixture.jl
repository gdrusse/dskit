# The Gaussian mixture of one issued forecast and its level-scale form (ADR-0334 D8). The
# algorithm is `MixtureCurve` of the predictive_cdf pack, step for step: component bounds, 42
# halvings, the midpoint; one component returns that component's quantile.

"""The largest distance of a mixture's weight sum from one that is renormalised, not refused."""
const WEIGHT_SUM_TOLERANCE = 1e-7

"""The bisection halvings of `mixture_quantile` (the Python pack's 42)."""
const QUANTILE_HALVINGS = 42

"""
    MixtureForecast(weights, centres, widths)

A finite Gaussian mixture in standardised units. Weights are non-negative and sum to one
within `WEIGHT_SUM_TOLERANCE` (then renormalised); widths are strictly positive; every value
is finite and the three vectors have one equal, non-zero length.
"""
struct MixtureForecast
    weights::Vector{Float64}
    centres::Vector{Float64}
    widths::Vector{Float64}

    function MixtureForecast(weights::AbstractVector, centres::AbstractVector, widths::AbstractVector)
        w, c, s = Float64.(weights), Float64.(centres), Float64.(widths)
        (length(w) >= 1 && length(w) == length(c) == length(s)) ||
            refuse("bad_data", "a mixture needs weights, centres and widths of one equal length >= 1")
        (all(isfinite, w) && all(isfinite, c) && all(isfinite, s) && all(>=(0), w) && all(>(0), s)) ||
            refuse("bad_data", "a mixture needs finite values, weights >= 0 and widths > 0")
        abs(sum(w) - 1) <= WEIGHT_SUM_TOLERANCE ||
            refuse("bad_data", "mixture weights must sum to one within $(WEIGHT_SUM_TOLERANCE), got $(sum(w))")
        return new(w ./ sum(w), c, s)
    end
end

"""The standard normal CDF."""
normal_cdf(x::Real) = 0.5 * erfc(-x / sqrt(2.0))

"""The standard normal quantile, `q` strictly inside (0, 1)."""
normal_quantile(q::Real) = -sqrt(2.0) * erfcinv(2.0 * q)

"""The mixture's cumulative probability at `z`."""
mixture_cdf(m::MixtureForecast, z::Real) =
    sum(m.weights[k] * normal_cdf((z - m.centres[k]) / m.widths[k]) for k in eachindex(m.weights))

"""The mixture's quantile at `q`, strictly inside (0, 1), by bisection on `mixture_cdf`."""
function mixture_quantile(m::MixtureForecast, q::Real)
    (isfinite(q) && 0 < q < 1) || refuse("bad_data", "quantile probabilities must be strictly inside (0, 1), got $q")
    z = normal_quantile(q)
    lo = hi = m.centres[1] + m.widths[1] * z  # each component's quantile at q: its bounds, without a vector
    for k in 2:length(m.centres)
        component = m.centres[k] + m.widths[k] * z
        lo, hi = min(lo, component), max(hi, component)
    end
    length(m.weights) == 1 && return lo
    for _ in 1:QUANTILE_HALVINGS
        mid = (lo + hi) / 2
        if mixture_cdf(m, mid) < q
            lo = mid
        else
            hi = mid
        end
    end
    return (lo + hi) / 2
end

"""The CDF of the forecast `level * exp(scale * z)`, z from `m`, at the positive `value`."""
function forecast_cdf(m::MixtureForecast, level::Real, scale::Real, value::Real)
    (isfinite(value) && value > 0 && level > 0 && scale > 0) ||
        refuse("bad_data", "forecast_cdf needs level, scale and value > 0")
    return mixture_cdf(m, log(value / level) / scale)
end

"""The quantile of the forecast `level * exp(scale * z)` at `q`."""
forecast_quantile(m::MixtureForecast, level::Real, scale::Real, q::Real) =
    level * exp(scale * mixture_quantile(m, q))
