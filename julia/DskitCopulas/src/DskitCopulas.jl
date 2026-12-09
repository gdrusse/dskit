"""
Causal fitting, prospective scoring and simulation of elliptical copulas for
already calibrated probability integral transforms (PITs). The caller supplies
validated issuance and settlement provenance and owns the marginal forecasts.
"""
module DskitCopulas

using Dates: Date, DateTime
using Distributions: Chisq, Normal, TDist, cdf, logpdf, params, quantile
using LinearAlgebra: Cholesky, Diagonal, LowerTriangular, Symmetric, cholesky, diag, eigen, eigmin, isposdef, ldiv!, lmul!
using Random: AbstractRNG, rand, randn!
using SpecialFunctions: loggamma

export fit_copula, score_copula, sample_copula, copula_model, exceedance_diagnostics
export CopulaFamily, SelectedDf, FixedDf, Independence
export DispersionRepair, UniformShrink, NearestCorrelation

const MIN_DF = 1.0
const MAX_DF = 200.0
const LOG_2PI = log(2π)
const _Clock = Union{Integer,Date,DateTime}

struct _CopulaModel{T<:_Clock}
    cutoff::T
    coordinates::Vector{String}
    dispersion::Matrix{Float64}
    factor::LowerTriangular{Float64,Matrix{Float64}}
    df::Float64
    candidates::Vector{Float64}
    score_pairs::Vector{Tuple{Int,Int}}
    epsilon::Float64
end

function _finite_float(value, name)
    value isa Real && !(value isa Bool) || throw(ArgumentError("$name must be real"))
    number = Float64(value)
    isfinite(number) || throw(ArgumentError("$name must be finite"))
    return number
end

function _integer(value, minimum, name)
    value isa Integer && !(value isa Bool) && minimum <= value <= typemax(Int) ||
        throw(ArgumentError("$name must be an integer of at least $minimum"))
    return Int(value)
end

function _coordinates(ids)
    labels = String[]
    for id in ids
        id isa AbstractString && !isempty(strip(id)) ||
            throw(ArgumentError("coordinate IDs must be nonblank strings"))
        push!(labels, id)
    end
    length(labels) >= 2 && allunique(labels) ||
        throw(ArgumentError("at least two distinct coordinate IDs are required"))
    return labels
end

function _pairs(edges, p)
    pairs = Tuple{Int,Int}[]
    for edge in edges
        edge isa Tuple && length(edge) == 2 ||
            throw(ArgumentError("score pairs must be two-element index tuples"))
        first = _integer(edge[1], 1, "score pair index")
        second = _integer(edge[2], 1, "score pair index")
        first <= p && second <= p && first != second ||
            throw(ArgumentError("invalid score pair $edge for $p coordinates"))
        push!(pairs, minmax(first, second))
    end
    !isempty(pairs) && allunique(pairs) ||
        throw(ArgumentError("declare distinct unordered scoring pairs"))
    return sort!(pairs)
end

function _candidates(grid)
    finite = [_finite_float(df, "degrees of freedom") for df in grid]
    !isempty(finite) && allunique(finite) && all(df -> MIN_DF <= df <= MAX_DF, finite) ||
        throw(ArgumentError("declare distinct finite df values in [$MIN_DF, $MAX_DF]"))
    return sort!(push!(finite, Inf); rev=true)
end

"""
    CopulaFamily

The family a fit holds (ADR-0331 amendment 1). A family answers three hooks: the candidates it
scores (`_family_candidates`), the dispersion it fits (`_dispersion_for`) and the df it keeps
from the candidate scores (`_choose`). The fit never branches on a family's name.
"""
abstract type CopulaFamily end

"""Choose the df in sample: the best candidate score, ties to the Gaussian and then larger df (ADR-0331)."""
struct SelectedDf <: CopulaFamily end

"""
    FixedDf(nu)

Hold the df at `nu` (in [1, 200], or `Inf` for the Gaussian) whatever the candidates score. An
`nu` off the declared grid joins the candidates, so its score is reported beside theirs.
"""
struct FixedDf <: CopulaFamily
    df::Float64
    function FixedDf(nu)
        df = nu isa Real && !(nu isa Bool) && !isnan(nu) ? Float64(nu) :
             throw(ArgumentError("FixedDf takes a real df"))
        (MIN_DF <= df <= MAX_DF || df == Inf) ||
            throw(ArgumentError("FixedDf takes a df in [$MIN_DF, $MAX_DF] or Inf, got $nu"))
        return new(df)
    end
end

"""Independent coordinates: identity dispersion and the Gaussian, whose log copula density is zero."""
struct Independence <: CopulaFamily end

"""The candidates `family` scores, given the declared ones (sorted with Inf first)."""
_family_candidates(::CopulaFamily, candidates) = candidates
_family_candidates(family::FixedDf, candidates) =
    family.df in candidates ? candidates : sort!(push!(copy(candidates), family.df); rev=true)

"""The df `family` keeps from the candidate scores."""
_choose(::SelectedDf, candidate_scores) = argmax(candidate -> candidate.score, candidate_scores).df
_choose(family::FixedDf, candidate_scores) = family.df
_choose(::Independence, candidate_scores) = Inf

"""The dispersion, its factor and the repair diagnostics `family` fits from the pair moments."""
_dispersion_for(::CopulaFamily, args...) = _dispersion(args...)

function _dispersion_for(::Independence, counts, concordance, labels, pairs, minimum, shrinkage, floor, kappa,
                         repair=UniformShrink())
    prior_only_pairs = _check_support(counts, labels, pairs, minimum)
    p = length(labels)
    matrix = [j == k ? 1.0 : 0.0 for j in 1:p, k in 1:p]
    diagnostics = (; raw_eigenmin=1.0, effective_shrinkage=1.0, prior_only_pairs,
                   repair_method="none", projection_iterations=0, projection_change=0.0)
    return matrix, cholesky(Symmetric(matrix, :L)).L, diagnostics
end

function _family(value)
    value isa CopulaFamily || throw(ArgumentError("family must be SelectedDf(), FixedDf(nu) or Independence()"))
    return value
end

function _checked_clock(value)
    value isa _Clock && !(value isa Bool) ||
        throw(ArgumentError("cutoff must be an integer, Date or DateTime"))
    return value
end

"""The PIT matrix (origins by `labels`, NaN where absent) and its sorted origins."""
function _panel(records, cutoff::T, labels, first_origin=nothing) where {T}
    columns = Dict(label => j for (j, label) in enumerate(labels))
    origins = Dict{T,Int}()
    entries = Tuple{T,Int,Float64}[]
    for record in records
        hasproperty(record, :coordinate) && record.coordinate isa AbstractString ||
            throw(ArgumentError("each record requires a string coordinate"))
        j = get(columns, record.coordinate, 0)
        j == 0 && continue
        hasproperty(record, :origin) && hasproperty(record, :known_at) ||
            throw(ArgumentError("each selected coordinate requires origin and known_at"))
        a, known_at = record.origin, record.known_at
        a isa T && known_at isa T && !(a isa Bool) && !(known_at isa Bool) && a <= known_at ||
            throw(ArgumentError("inconsistent clocks for $(labels[j]): $a and $known_at"))
        a < cutoff && known_at <= cutoff && (isnothing(first_origin) || a >= first_origin) ||
            continue
        hasproperty(record, :pit) || throw(ArgumentError("missing PIT for $(labels[j]) at $a"))
        pit = record.pit
        pit isa Real && !(pit isa Bool) && 0 <= pit <= 1 ||
            throw(ArgumentError("PIT for $(labels[j]) at $a must be a real number in [0, 1]"))
        origins[a] = 0
        push!(entries, (a, j, Float64(pit)))
    end

    order = sort!(collect(keys(origins)))
    for (i, a) in enumerate(order)
        origins[a] = i
    end
    pits = fill(NaN, length(origins), length(labels))
    for (a, j, pit) in entries
        i = origins[a]
        isnan(pits[i, j]) || throw(ArgumentError("duplicate origin $a for $(labels[j])"))
        pits[i, j] = pit
    end
    return pits, order
end

function _moments(pits)
    observed = zeros(size(pits))
    signed = zeros(size(pits))
    upper = zeros(Int, size(pits, 2))
    ties = zeros(Int, size(pits, 2))
    for j in axes(pits, 2), i in axes(pits, 1)
        w = pits[i, j]
        isnan(w) && continue
        above = w > 0.5
        observed[i, j] = 1.0
        signed[i, j] = above ? 1.0 : -1.0
        upper[j] += above
        ties[j] += w == 0.5
    end
    counts = round.(Int, transpose(observed) * observed)
    lower = [counts[j, j] - upper[j] for j in axes(counts, 1)]
    return counts, transpose(signed) * signed, (lower=lower, upper=upper, ties=ties)
end

"""Refuse a coordinate or scoring pair below `minimum` origins; return the count of other pairs below it."""
function _check_support(counts, labels, pairs, minimum)
    p = length(labels)
    for j in 1:p
        count = counts[j, j]
        count >= minimum ||
            throw(ArgumentError("coordinate $(labels[j]) has $count origins, need $minimum"))
    end
    for (j, k) in pairs
        count = counts[j, k]
        count >= minimum ||
            throw(ArgumentError("score pair $(labels[j]), $(labels[k]) has $count origins, need $minimum"))
    end
    return count(counts[j, k] < minimum for k in 1:p for j in 1:k-1)
end

"""
    DispersionRepair

How a fit turns the raw pairwise estimate into a valid dispersion (ADR-0331 amendment 3). A repair
answers one hook, `_repair(repair, raw, shrinkage, floor)`, returning the matrix (unit diagonal,
smallest eigenvalue at least `floor`; after `NearestCorrelation`'s final rescale, to within about 1e-9),
the projection iterations and the largest absolute change
the projection made. The fit never branches on a repair's name.
"""
abstract type DispersionRepair end

"""Interpolate toward the identity by max(shrinkage, the least that reaches the floor): ADR-0331, the default."""
struct UniformShrink <: DispersionRepair end

"""
    NearestCorrelation(; tolerance = 1e-10, max_iterations = 10_000)

Shrink by the nominal `shrinkage` only, then, if the smallest eigenvalue is below the floor, move
to the nearest unit-diagonal matrix (Frobenius) whose eigenvalues reach it, by Higham's (2002)
alternating projections with Dykstra's correction. Iteration stops when the relative change of
an iterate falls below `tolerance`; more than `max_iterations` refuses. A last eigenvalue clip
and unit-diagonal rescale make the result positive definite with a unit diagonal; the rescale can
leave the smallest eigenvalue below the floor by about 1e-9.
"""
struct NearestCorrelation <: DispersionRepair
    tolerance::Float64
    max_iterations::Int
    function NearestCorrelation(; tolerance=1e-10, max_iterations=10_000)
        t = _finite_float(tolerance, "tolerance")
        t > 0 || throw(ArgumentError("NearestCorrelation tolerance must be positive"))
        return new(t, _integer(max_iterations, 1, "max_iterations"))
    end
end

_repair_name(::UniformShrink) = "uniform_shrink"
_repair_name(::NearestCorrelation) = "nearest_correlation"

function _repair_value(value)
    value isa DispersionRepair || throw(ArgumentError("repair must be UniformShrink() or NearestCorrelation()"))
    return value
end

"""Shrink the off-diagonal of `raw` by `h` (unit diagonal)."""
function _shrunk(raw, h)
    matrix = (1.0 - h) .* raw
    for j in axes(matrix, 1)
        matrix[j, j] = 1.0
    end
    return matrix
end

"""The symmetric matrix `x` with its eigenvalues raised to at least `floor`."""
function _clip(x, floor)
    vals, vecs = eigen(Symmetric(x))
    return Matrix(Symmetric(vecs * Diagonal(max.(vals, floor)) * vecs'))
end

function _repair(::UniformShrink, raw, shrinkage, floor)
    b = eigmin(Symmetric(raw))
    h = b < floor ? max(shrinkage, (floor - b) / (1.0 - b)) : shrinkage
    return _shrunk(raw, h), 0, 0.0, h
end

function _repair(r::NearestCorrelation, raw, shrinkage, floor)
    start = _shrunk(raw, shrinkage)
    eigmin(Symmetric(start)) >= floor && return start, 0, 0.0, shrinkage
    y, correction, iterations = copy(start), zeros(size(start)), 0
    while true
        iterations += 1
        iterations > r.max_iterations &&
            throw(ArgumentError("nearest correlation did not converge in $(r.max_iterations) iterations"))
        residual = y .- correction
        x = _clip(residual, floor)
        correction = x .- residual
        previous = y
        y = copy(x)
        for j in axes(y, 1)
            y[j, j] = 1.0
        end
        sqrt(sum(abs2, y .- previous)) <= r.tolerance * sqrt(sum(abs2, y)) && break
    end
    x = _clip(y, floor)
    scale = 1.0 ./ sqrt.(diag(x))
    matrix = Matrix(Symmetric(scale .* x .* scale'))
    for j in axes(matrix, 1)
        matrix[j, j] = 1.0
    end
    return matrix, iterations, maximum(abs.(matrix .- start)), shrinkage
end

function _dispersion(counts, concordance, labels, pairs, minimum, shrinkage, floor, kappa, repair=UniformShrink())
    p = length(labels)
    prior_only_pairs = _check_support(counts, labels, pairs, minimum)
    raw = zeros(p, p)
    for k in 1:p
        raw[k, k] = 1.0
        for j in 1:k-1
            count = counts[j, k]
            count < minimum && continue
            raw[j, k] = raw[k, j] = sinpi(concordance[j, k] / (2.0 * count)) * (count / (count + kappa))
        end
    end
    raw_eigenmin = eigmin(Symmetric(raw))
    isfinite(raw_eigenmin) || throw(ArgumentError("the raw dispersion eigenvalue is nonfinite"))
    matrix, iterations, change, effective = _repair(repair, raw, shrinkage, floor)
    decomposition = cholesky(Symmetric(matrix, :L); check=false)
    isposdef(decomposition) ||
        throw(ArgumentError("dispersion is not numerically positive definite at shrinkage $effective"))
    diagnostics = (; raw_eigenmin, effective_shrinkage=effective, prior_only_pairs,
                   repair_method=_repair_name(repair), projection_iterations=iterations, projection_change=change)
    return matrix, decomposition.L, diagnostics
end

function _score_mask(pits, pairs, epsilon)
    used = falses(size(pits))
    coverage = zeros(Int, length(pairs))
    for (edge, (j, k)) in enumerate(pairs), i in axes(pits, 1)
        if !isnan(pits[i, j]) && !isnan(pits[i, k])
            used[i, j] = used[i, k] = true
            coverage[edge] += 1
        end
    end
    terms = sum(coverage)
    terms > 0 || throw(ArgumentError("no eligible pair-origin terms"))
    clipped_pits = count(index -> used[index] && !(epsilon <= pits[index] <= 1.0 - epsilon),
                         eachindex(pits))
    return used, coverage, terms, clipped_pits
end

_distribution(df) = isinf(df) ? Normal() : TDist(df)
_log_kernel(::Normal, q) = 0.5 * q
_log_kernel(dist::TDist, q) = ((only(params(dist)) + 2.0) * 0.5) * log1p(q / only(params(dist)))

"""The marginal quantiles and log densities of the PITs where `mask` holds (clipped at `epsilon`)."""
function _transforms(pits, mask, dist, epsilon, df)
    quantiles = zeros(size(pits))
    marginal = zeros(size(pits))
    for index in eachindex(pits)
        mask[index] || continue
        z = quantile(dist, clamp(pits[index], epsilon, 1.0 - epsilon))
        density = logpdf(dist, z)
        isfinite(z) && isfinite(density) ||
            throw(ArgumentError("nonfinite marginal transform for df $df"))
        quantiles[index] = z
        marginal[index] = density
    end
    return quantiles, marginal
end

"""The bivariate log copula density of one pair-origin term (coefficient `r`)."""
function _pair_term(dist, r, x, y, mx, my, df)
    determinant = (1.0 - r) * (1.0 + r)
    q = (x - r * y)^2 / determinant + y^2
    term = -LOG_2PI - 0.5 * log(determinant) - _log_kernel(dist, q) - mx - my
    isfinite(term) || throw(ArgumentError("nonfinite copula log density for df $df"))
    return term
end

function _candidate_score(pits, used, pairs, matrix, dist, epsilon, terms, df)
    quantiles, marginal = _transforms(pits, used, dist, epsilon, df)
    total = 0.0
    for (j, k) in pairs
        r = matrix[j, k]
        for i in axes(pits, 1)
            if !isnan(pits[i, j]) && !isnan(pits[i, k])
                total += _pair_term(dist, r, quantiles[i, j], quantiles[i, k], marginal[i, j], marginal[i, k], df)
            end
        end
    end
    isfinite(total) || throw(ArgumentError("nonfinite composite score for df $df"))
    return total / terms
end

"""The log joint density of the centred elliptical family at squared radius `q` in `d` dimensions, less its log determinant."""
_log_joint(::Normal, d, q) = -0.5 * d * LOG_2PI - 0.5 * q
function _log_joint(dist::TDist, d, q)
    nu = only(params(dist))
    return loggamma((nu + d) / 2) - loggamma(nu / 2) - 0.5 * d * log(nu * π) - ((nu + d) / 2) * log1p(q / nu)
end

"""The Cholesky factor of the sub-matrix of `matrix` on the cells `observed`; `ArgumentError` unless positive definite."""
function _observed_factor(matrix, observed)
    factor = cholesky(Symmetric(matrix[observed, observed], :L); check=false)
    isposdef(factor) || throw(ArgumentError("the observed dispersion is not positive definite"))
    return factor
end

"""
The full-dimension log copula density of one origin over the cells `observed` (indices), from
the Cholesky factor of the observed sub-matrix: log f_R(z) minus the marginal log densities.
The factor belongs to the current observed-coordinate group, so other groups'
dense factors need not stay in memory.
"""
function _full_term(dist, factor, observed, z, marginal, df)
    d = length(observed)
    d < 2 && return 0.0
    solved = ldiv!(factor.L, copy(z))
    q = sum(abs2, solved)
    logdet = 2.0 * sum(log, diag(factor.L))
    term = _log_joint(dist, d, q) - 0.5 * logdet - sum(marginal)
    isfinite(term) || throw(ArgumentError("nonfinite full-dimension log density for df $df"))
    return term
end

"""Per origin: the full term over the observed `columns`, their count, and the pairwise sum with its term count."""
function _origin_terms(pits, order, pairs, matrix, df, epsilon, columns)
    dist = _distribution(df)
    observed = .!isnan.(pits)
    quantiles, marginal = _transforms(pits, observed, dist, epsilon, df)
    # Group row positions, not factors. Process each pattern once and retain only
    # its factor; all-unique patterns have O(d^2), not O(origins*d^2), factor memory.
    groups = Dict{Vector{Int},Vector{Int}}()
    for i in axes(pits, 1)
        present = [j for j in columns if observed[i, j]]
        push!(get!(Vector{Int}, groups, present), i)
    end
    rows = [(origin=order[i], cells=0, full=0.0, pair=0.0, pair_terms=0) for i in axes(pits, 1)]
    for (present, indices) in groups
        factor = length(present) < 2 ? nothing : _observed_factor(matrix, present)
        for i in indices
            full = _full_term(dist, factor, present, quantiles[i, present], marginal[i, present], df)
            pair, count = 0.0, 0
            for (j, k) in pairs
                observed[i, j] && observed[i, k] || continue
                pair += _pair_term(dist, matrix[j, k], quantiles[i, j], quantiles[i, k], marginal[i, j],
                                   marginal[i, k], df)
                count += 1
            end
            rows[i] = (origin=order[i], cells=length(present), full, pair, pair_terms=count)
        end
    end
    return rows
end

"""The column indices of the coordinate IDs `cells` (all coordinates when `nothing`)."""
_columns(labels, ::Nothing) = collect(eachindex(labels))
function _columns(labels, cells)
    ids = collect(cells)
    allunique(ids) || throw(ArgumentError("cells must be distinct coordinate IDs"))
    columns = Int[]
    for id in ids
        j = findfirst(==(id), labels)
        j === nothing && throw(ArgumentError("cell $(repr(id)) is not a fitted coordinate"))
        push!(columns, j)
    end
    return columns
end

function _score_panel(pits, pairs, matrix, candidates, epsilon)
    used, coverage, terms, clipped_pits = _score_mask(pits, pairs, epsilon)
    candidate_scores = [(df=df, score=_candidate_score(pits, used, pairs, matrix, _distribution(df),
                                                       epsilon, terms, df)) for df in candidates]
    return (; candidate_scores, coverage, terms, clipped_pits, independence_score=0.0)
end

"""
    fit_copula(records, cutoff, coordinates; score_pairs, min_overlap,
               shrinkage, eigen_floor, df_grid, epsilon, family, overlap_pseudocount)

Fit a latent dispersion by fixed-median PIT sign concordance and choose degrees
of freedom by pooled bivariate log copula score. Each record supplies
`(origin, coordinate, known_at, pit)`. Clocks use the cutoff's concrete integer,
`Date`, or `DateTime` type. Only selected coordinates with
`origin < cutoff` and `known_at <= cutoff` are read as PITs. Missing outcomes are
absent records. Use the PIT computed with the correction map issued at its origin.

Supply distinct string coordinate IDs in result row order. `score_pairs` contains
distinct unordered, one-based index tuples. Require `min_overlap >= 2` for each
coordinate and scoring pair. Other unsupported pairs have zero latent dispersion
before shrinkage. Exact median values count on the lower side. `shrinkage` is in
[0, 1] and `eigen_floor` in (0, 1). Declare a distinct finite `df_grid` in
[1, 200]. The exact Gaussian (df Inf) also competes. Ties favor higher df.
`epsilon` is in (0, 0.5) and must leave `1-epsilon < 1` in Float64. It clips
the PITs used for numerical density evaluation only.

`family` (required) is `SelectedDf()` (the df of the best candidate score), `FixedDf(nu)` (held
at `nu`) or `Independence()` (identity dispersion, Gaussian). `overlap_pseudocount` kappa >= 0
(required) multiplies each supported pair's raw estimate by cnt/(cnt + kappa) before the common
shrinkage; `SelectedDf()` with kappa 0 is the fit of ADR-0331 exactly (ADR-0331 amendment 1).
`repair` (optional) is `UniformShrink()` (the default, ADR-0331) or `NearestCorrelation()` (the
nominal shrinkage, then Higham's nearest valid matrix; ADR-0331 amendment 3). Diagnostics name it
(`repair_method`) with the projection's iterations and largest change.

Return `(; model, diagnostics)`. The fitted state exposes its `cutoff`,
`coordinates`, `dispersion`, `factor`, `df` and scoring settings for inspection.
Treat the state and its arrays as read-only. Diagnostics report fit coverage, side
counts, repair, all candidate scores, their common term count and clipping count.
Malformed input or numerical failure raises `ArgumentError`.
"""
function fit_copula(records, cutoff, coordinates; score_pairs, min_overlap, shrinkage,
                    eigen_floor, df_grid, epsilon, family, overlap_pseudocount, repair=UniformShrink())
    _checked_clock(cutoff)
    chosen = _family(family)
    method = _repair_value(repair)
    labels = _coordinates(coordinates)
    pairs = _pairs(score_pairs, length(labels))
    candidates = _family_candidates(chosen, _candidates(df_grid))
    kappa = _finite_float(overlap_pseudocount, "overlap_pseudocount")
    kappa >= 0 || throw(ArgumentError("overlap_pseudocount must be at least 0"))
    minimum = _integer(min_overlap, 2, "min_overlap")
    s = _finite_float(shrinkage, "shrinkage")
    floor = _finite_float(eigen_floor, "eigen_floor")
    eps = _finite_float(epsilon, "epsilon")
    0 <= s <= 1 || throw(ArgumentError("shrinkage must lie in [0, 1]"))
    0 < floor < 1 || throw(ArgumentError("eigen_floor must lie in (0, 1)"))
    0 < eps < 0.5 && 1.0 - eps < 1.0 ||
        throw(ArgumentError("epsilon must be in (0, 0.5) and leave a strict Float64 upper bound"))

    pits, _ = _panel(records, cutoff, labels)
    counts, concordance, side_counts = _moments(pits)
    matrix, factor, repaired = _dispersion_for(chosen, counts, concordance, labels, pairs, minimum, s, floor, kappa,
                                               method)
    scores = _score_panel(pits, pairs, matrix, candidates, eps)
    df = _choose(chosen, scores.candidate_scores)
    model = _CopulaModel(cutoff, labels, matrix, factor, df, candidates, pairs, eps)
    diagnostics = (; overlap=counts, side_counts, min_overlap=minimum, shrinkage=s,
                   eigen_floor=floor, overlap_pseudocount=kappa, family=chosen, repaired..., scores...)
    return (; model, diagnostics)
end

"""
    score_copula(model, records, cutoff; origin_terms = false, cells = nothing)

Score a frozen fit on forecasts with `model.cutoff <= origin < cutoff` and
`known_at <= cutoff`. Use the fitted coordinate order, scoring pairs, numerical
interior bound and dispersion. Return the selected-family, Gaussian and
independence scores with all training candidate df scores, counts for each edge
(including zeros), total pair-origin terms and the number of clipped unique
PITs. All candidate scores share the same terms and normalization.
An incompatible cutoff or empty eligible panel raises `ArgumentError`.

With `origin_terms = true` the result also holds `origin_terms`, one row per scored origin in
origin order: `origin`, `cells` (the observed cells among `cells`, coordinate IDs, all when
`nothing`), `full` (the log copula density of the selected family over those cells, 0 below two),
`pair` (the sum of its pair-origin terms) and `pair_terms`. The `pair` sum over origins divided
by the `pair_terms` sum is `selected_score` (ADR-0331 amendment 1).
"""
function score_copula(model::_CopulaModel, records, cutoff; origin_terms=false, cells=nothing)
    _checked_clock(cutoff)
    typeof(cutoff) === typeof(model.cutoff) && cutoff > model.cutoff ||
        throw(ArgumentError("scoring cutoff must use the fit clock and follow the fit cutoff"))
    origin_terms isa Bool || throw(ArgumentError("origin_terms must be true or false"))
    columns = _columns(model.coordinates, cells)
    pits, order = _panel(records, cutoff, model.coordinates, model.cutoff)
    scores = _score_panel(pits, model.score_pairs, model.dispersion, model.candidates, model.epsilon)
    result = (; scores..., selected_df=model.df,
              selected_score=only(row.score for row in scores.candidate_scores if row.df == model.df),
              gaussian_score=first(scores.candidate_scores).score)
    origin_terms || return result
    rows = _origin_terms(pits, order, model.score_pairs, model.dispersion, model.df, model.epsilon, columns)
    return (; result..., origin_terms=rows)
end

"""
    copula_model(coordinates, dispersion; df, cutoff, score_pairs, epsilon)

A frozen model of a declared truth: the coordinate IDs, a unit-diagonal positive definite
`dispersion`, the df (in [1, 200] or Inf), the fit clock `cutoff`, the scoring pairs and the
interior bound. For synthetic studies and checks; it scores and samples like a fitted model.
Malformed input raises `ArgumentError`.
"""
function copula_model(coordinates, dispersion; df, cutoff, score_pairs, epsilon)
    _checked_clock(cutoff)
    labels = _coordinates(coordinates)
    pairs = _pairs(score_pairs, length(labels))
    nu = FixedDf(df).df
    eps = _finite_float(epsilon, "epsilon")
    0 < eps < 0.5 && 1.0 - eps < 1.0 ||
        throw(ArgumentError("epsilon must be in (0, 0.5) and leave a strict Float64 upper bound"))
    p = length(labels)
    matrix = Matrix{Float64}(dispersion)
    size(matrix) == (p, p) && all(isfinite, matrix) && matrix == transpose(matrix) &&
        all(matrix[j, j] == 1.0 for j in 1:p) ||
        throw(ArgumentError("dispersion must be a finite symmetric $p x $p matrix with a unit diagonal"))
    decomposition = cholesky(Symmetric(matrix, :L); check=false)
    isposdef(decomposition) || throw(ArgumentError("dispersion is not positive definite"))
    candidates = nu == Inf ? [Inf] : [Inf, nu]
    return _CopulaModel(cutoff, labels, matrix, decomposition.L, nu, candidates, pairs, eps)
end

function _draw_block!(rng, draws, model, distribution, radial, scales)
    for j in axes(draws, 2)
        randn!(rng, view(draws, :, j))
        if radial !== nothing
            q = rand(rng, radial)
            isfinite(q) && q > 0 || throw(ArgumentError("unrepresentable radial draw for df $(model.df)"))
            scale = sqrt(model.df / q)
            isfinite(scale) && scale > 0 || throw(ArgumentError("unrepresentable radial scale for df $(model.df)"))
            scales[j] = scale
        end
    end
    lmul!(model.factor, draws)
    for j in axes(draws, 2), i in axes(draws, 1)
        latent = draws[i, j] * scales[j]
        isfinite(latent) || throw(ArgumentError("nonfinite scenario latent value"))
        w = cdf(distribution, latent)
        0.0 < w < 1.0 || throw(ArgumentError("scenario uniform is outside the representable interior"))
        draws[i, j] = w
    end
    return draws
end

"""
    sample_copula(rng, model, scenarios; batch_size=256)

Return a Float64 matrix with one row per fitted coordinate and one column per
scenario. For each column, draw its normal vector first, then a single
chi-square value shared across its rows for finite df. The Gaussian uses the
normal vector alone. A batch uses the cached Cholesky factor. The caller owns
the RNG. Repeatability assumes the same Julia and dependency versions and
numerical settings. Unrepresentable radial values or uniforms raise
`ArgumentError` before a result is returned.
"""
function sample_copula(rng::AbstractRNG, model::_CopulaModel, scenarios; batch_size=256)
    m = _integer(scenarios, 1, "scenarios")
    batch = min(m, _integer(batch_size, 1, "batch_size"))
    result = Matrix{Float64}(undef, length(model.coordinates), m)
    distribution = _distribution(model.df)
    radial = isinf(model.df) ? nothing : Chisq(model.df)
    scales = ones(batch)
    for first in 1:batch:m
        last = first + min(batch - 1, m - first)
        _draw_block!(rng, view(result, :, first:last), model, distribution, radial, scales)
    end
    return result
end

include("diagnostics.jl")

end # module
