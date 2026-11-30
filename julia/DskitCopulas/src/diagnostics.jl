# Exceedance diagnostics (ADR-0331 amendment 1, decision 3): per scoring pair and level, the
# observed joint-low and joint-high shares beside the model's simulated shares. Report only.

function _levels(levels)
    values = [_finite_float(q, "level") for q in levels]
    !isempty(values) && allunique(values) && all(q -> 0 < q <= 0.5, values) ||
        throw(ArgumentError("declare distinct levels in (0, 0.5]"))
    return values
end

"""The share of the columns `(x, y)` of the two rows of `values` that are both below `q` and both above `1 - q`."""
function _joint_shares(xs, ys, q)
    n = length(xs)
    low = count(i -> xs[i] < q && ys[i] < q, 1:n)
    high = count(i -> xs[i] > 1 - q && ys[i] > 1 - q, 1:n)
    return low / n, high / n
end

"""
    exceedance_diagnostics(rng, model, records, cutoff; levels, draws)

For each scoring pair of `model` and each level q in `levels` (distinct, in (0, 0.5]): the
observed share of origins with both PITs below q (`observed_low`) and both above 1 - q
(`observed_high`) among the origins `score_copula` would score (`model.cutoff <= origin <
cutoff`, `known_at <= cutoff`) that observe both cells (`terms`), beside the same shares in
`draws` scenarios from `sample_copula(rng, model, draws)` (`simulated_low`, `simulated_high`).
Rows are in pair order, then level order. A report: it validates nothing. A pair with no
observed origin reports `terms` 0 and NaN observed shares.
"""
function exceedance_diagnostics(rng::AbstractRNG, model::_CopulaModel, records, cutoff; levels, draws)
    _checked_clock(cutoff)
    typeof(cutoff) === typeof(model.cutoff) && cutoff > model.cutoff ||
        throw(ArgumentError("the diagnostic cutoff must use the fit clock and follow the fit cutoff"))
    qs = _levels(levels)
    m = _integer(draws, 1, "draws")
    pits, _ = _panel(records, cutoff, model.coordinates, model.cutoff)
    simulated = sample_copula(rng, model, m)
    rows = []
    for (j, k) in model.score_pairs
        both = [i for i in axes(pits, 1) if !isnan(pits[i, j]) && !isnan(pits[i, k])]
        for q in qs
            observed_low, observed_high = isempty(both) ? (NaN, NaN) :
                                          _joint_shares(pits[both, j], pits[both, k], q)
            simulated_low, simulated_high = _joint_shares(view(simulated, j, :), view(simulated, k, :), q)
            push!(rows, (pair=(model.coordinates[j], model.coordinates[k]), level=q, terms=length(both),
                         observed_low, observed_high, simulated_low, simulated_high))
        end
    end
    return [rows...]
end
