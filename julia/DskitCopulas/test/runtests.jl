using DskitCopulas
using Test

observations(values, labels; start=1) = [
    (origin=start+a-1, coordinate=labels[j], known_at=start+a, pit=values[a, j])
    for a in axes(values, 1) for j in axes(values, 2) if !ismissing(values[a, j])
]

@testset "A causal bivariate PIT fit" begin
    labels = ["A/1", "A/2"]
    training = observations([.21 .18; .66 .53; .14 .29; .85 .73; .79 .35; .42 .68], labels)
    fitted = fit_copula(training, 8, labels; score_pairs=[(1, 2)], min_overlap=2,
                       shrinkage=.2, eigen_floor=.01, df_grid=[1, 4, 8, 200], epsilon=1e-6,
                       family=SelectedDf(), overlap_pseudocount=0)
    @test hasproperty(fitted, :model)
    @test hasproperty(fitted, :diagnostics)
end

using Dates: Date, Day
using Distributions: Chisq
using LinearAlgebra: Symmetric, eigmin, I
using Random

const OPTIONS = (score_pairs=[(1, 2)], min_overlap=2, shrinkage=.2, eigen_floor=.01,
                 df_grid=[1, 4, 8, 200], epsilon=1e-6, family=SelectedDf(), overlap_pseudocount=0)

fit(records, cutoff, labels; options...) = fit_copula(records, cutoff, labels; OPTIONS..., options...)
event(a, id, known, w) = (origin=a, coordinate=id, known_at=known, pit=w)

@testset "Reference densities and prospective scoring" begin
    labels = ["A/1", "A/2"]
    training = observations([.21 .18; .66 .53; .14 .29; .85 .73; .79 .35; .42 .68], labels)
    later = observations([.32 .27; .83 .79; .12 .75; .78 .93], labels; start=8)
    fitted = fit(training, 8, labels)
    model, diagnostics = fitted
    @test model.coordinates == labels
    @test model.dispersion ≈ [1.0 .4; .4 1.0]
    @test model.factor * model.factor' ≈ model.dispersion
    @test model.cutoff == 8
    @test model.df == 1
    @test diagnostics.overlap == [6 6; 6 6]
    @test diagnostics.terms == 6
    # Independent reference from SciPy 1.18.1 multivariate_t/normal and marginal logpdf.
    @test [item.df for item in diagnostics.candidate_scores] == [Inf, 200, 8, 4, 1]
    @test [item.score for item in diagnostics.candidate_scores] ≈
        [.12431655871568821, .12525352240671328, .14699327034383103,
         .16760402615778733, .23185599961264822] rtol=1e-9
    history = vcat(training, later, [event(7, labels[1], 9, .01), event(7, labels[2], 9, .99)])
    scored = score_copula(model, history, 12)
    @test scored.coverage == [4]
    @test scored.terms == 4
    @test scored.selected_df == model.df
    @test scored.selected_score ≈ .13951138634773141 rtol=1e-9
    @test scored.gaussian_score ≈ .09315172034742919 rtol=1e-9
    @test [item.score for item in scored.candidate_scores] ≈
        [.09315172034742919, .09343311588755798, .10184398671124528,
         .11226242855236279, .13951138634773141] rtol=1e-9
    @test scored.independence_score === 0.0
    @test fitted.diagnostics.independence_score === 0.0
    @test_throws ArgumentError score_copula(model, training, 9)
    @test_throws ArgumentError score_copula(model, later, 8)
    @test_throws ArgumentError score_copula(model, later, Date(2026, 1, 1))

    first_day = Date(2026, 1, 1)
    date_rows = [event(first_day + Day(r.origin), r.coordinate,
                       first_day + Day(r.known_at), r.pit) for r in training]
    dated = fit(date_rows, first_day + Day(8), labels)
    @test dated.model.cutoff == first_day + Day(8)
    @test dated.model.dispersion == model.dispersion
end

@testset "Availability, ragged support, order and clipping" begin
    labels = ["A/1", "A/2", "B/1"]
    training = observations([.5 .8 missing; .99 .2 missing; missing .1 .3;
                             missing .7 .8; missing missing 0.0], labels)
    extra = [(coordinate=labels[1], origin=7, known_at=8),
             (coordinate=labels[2], origin=6, known_at=8),
             (coordinate="other", unknown_metadata=1)]
    available_now = [event(5, labels[1], 7, 0.0), event(5, labels[2], 7, 1.0)]
    baseline = fit(vcat(training, available_now), 7, labels; score_pairs=[(3, 2), (2, 1)])
    fit_with_future = fit(reverse(vcat(training, extra, available_now)), 7, labels;
                          score_pairs=[(1, 2), (2, 3)])
    @test fit_with_future.diagnostics == baseline.diagnostics
    @test baseline.model.score_pairs == [(1, 2), (2, 3)]
    # Observed origins by ID are {1,2,5}, {1,2,3,4,5}, and {3,4,5}.
    @test baseline.diagnostics.overlap == [3 3 1; 3 5 3; 1 3 3]
    @test baseline.diagnostics.side_counts.ties == [1, 0, 0]
    @test baseline.diagnostics.side_counts.lower == [2, 2, 2]
    @test baseline.diagnostics.side_counts.upper == [1, 3, 1]
    @test baseline.diagnostics.prior_only_pairs == 1
    # Origin 5 contributes endpoints on all three IDs, A/2 only once.
    @test baseline.diagnostics.clipped_pits == 3
    unpaired = fit(training, 7, labels; score_pairs=[(1, 2), (2, 3)])
    @test unpaired.diagnostics.clipped_pits == 0  # B/1's endpoint has no partner at origin 5.
    @test baseline.model.dispersion[1, 3] == 0
    @test_throws ArgumentError fit(training, 7, labels; score_pairs=[(1, 3)])
    @test_throws ArgumentError fit(training, 7, [labels; "cold"])

    later = observations([.2 .15 missing; .22 .31 missing; missing .67 .83], labels; start=7)
    score = score_copula(baseline.model, later, 10)
    one = score_copula(baseline.model, later[1:4], 10)
    other = score_copula(baseline.model, later[5:end], 10)
    @test score.coverage == [2, 1]
    @test one.coverage == [2, 0]
    @test other.coverage == [0, 1]
    @test score.selected_score ≈ (2 * one.selected_score + other.selected_score) / 3
    @test score.gaussian_score ≈ (2 * one.gaussian_score + other.gaussian_score) / 3

    # Reorder coordinates while preserving the intended edges.
    order = [2, 3, 1]
    reordered = fit(vcat(training, available_now), 7, labels[order];
                    score_pairs=[(1, 2), (1, 3)])
    @test reordered.model.dispersion ≈ baseline.model.dispersion[order, order]
    @test reordered.diagnostics.overlap == baseline.diagnostics.overlap[order, order]
    labels[1] = "mutated input label"
    @test baseline.model.coordinates[1] == "A/1"
end

@testset "Indefinite pair moments are repaired" begin
    labels = ["A", "B", "C"]
    pits = [.2 .2 missing; .8 .8 missing; .2 missing .2; .8 missing .8;
            missing .2 .8; missing .8 .2]
    fitted = fit(observations(pits, labels), 8, labels;
                 shrinkage=0, eigen_floor=.2, score_pairs=[(1, 2), (1, 3), (2, 3)])
    @test fitted.diagnostics.raw_eigenmin ≈ -1
    @test fitted.diagnostics.effective_shrinkage ≈ .6
    @test fitted.model.dispersion ≈ [1 .4 .4; .4 1 -.4; .4 -.4 1]
    @test eigmin(Symmetric(fitted.model.dispersion)) ≈ .2
    @test fitted.model.factor * fitted.model.factor' ≈ fitted.model.dispersion
end

@testset "Malformed input and numerical envelope refuse" begin
    labels = ["A", "B"]
    rows = observations([.2 .3; .8 .1; .4 .7], labels)
    @test_throws ArgumentError fit([rows; first(rows)], 5, labels)
    @test_throws ArgumentError fit([rows; event(1, "A", 0, .5)], 5, labels)
    for value in (NaN, Inf, -.1, 1.1, true, missing, "0.9")
        @test_throws ArgumentError fit([rows; event(4, "A", 5, value)], 5, labels)
    end
    @test_throws ArgumentError fit(rows, true, labels)
    @test_throws ArgumentError fit(rows, 5, ["A"])
    @test_throws ArgumentError fit(rows, 5, ["A", "A"])
    for overrides in (
        (; score_pairs=[]), (; score_pairs=[(1, 2), (2, 1)]), (; score_pairs=[(1, 1)]),
        (; score_pairs=[(1, 3)]), (; score_pairs=[(true, 2)]), (; min_overlap=1),
        (; min_overlap=3.0), (; df_grid=[]), (; df_grid=[4, 4.0]), (; df_grid=[Inf]),
        (; df_grid=[nextfloat(0.0)]), (; df_grid=[nextfloat(200.0)]),
        (; epsilon=nextfloat(0.0)), (; epsilon=.5), (; shrinkage=NaN),
        (; shrinkage=1.1), (; eigen_floor=0), (; eigen_floor=1),
        (; overlap_pseudocount=-1), (; overlap_pseudocount=Inf), (; overlap_pseudocount=true),
        (; family=:selected), (; family=nothing),
    )
        @test_throws ArgumentError fit(rows, 5, labels; overrides...)
    end
end

struct ScriptedRNG <: AbstractRNG
    normal::Float64
    radial::Float64
end

Random.randn!(rng::ScriptedRNG, out::AbstractArray{Float64}) = fill!(out, rng.normal)
Random.rand(rng::ScriptedRNG, ::Chisq) = rng.radial

@testset "Joint draws, seeded batches and inverse-map order" begin
    labels = ["A/1", "A/2"]
    tails = [.02 .03; .98 .97; .02 .97; .98 .03;
             .35 .40; .65 .60; .35 .60; .65 .40]
    mids = [.01 .49; .99 .51; .01 .51; .99 .49;
            .48 .02; .52 .98; .48 .98; .52 .02]
    student = fit(observations(tails, labels), 10, labels; df_grid=[4]).model
    gaussian = fit(observations(mids, labels), 10, labels; df_grid=[4]).model
    @test student.df == 4
    @test gaussian.df == Inf
    @test iszero(student.dispersion[1, 2])
    @test iszero(gaussian.dispersion[1, 2])
    pit = sample_copula(Xoshiro(827), student, 30000; batch_size=256)
    control = sample_copula(Xoshiro(827), gaussian, 30000; batch_size=256)
    @test size(pit) == (2, 30000)
    @test all(w -> 0 < w < 1, pit)
    @test all(abs.(sum(pit; dims=2) / size(pit, 2) .- .5) .< .012)
    @test pit == sample_copula(Xoshiro(827), student, 30000; batch_size=256)
    @test pit ≈ sample_copula(Xoshiro(827), student, 30000; batch_size=73) rtol=1e-13
    for tail in (w -> w < .02, w -> w > .98)
        coexceed(draws) = count(col -> all(tail, col), eachcol(draws))
        @test coexceed(pit) > 2 * coexceed(control)
    end

    # A unit latent normal and common chi-square draw of 2 produce
    # T4(sqrt(4/2)); the reference comes from SciPy's t(df=4).cdf(sqrt(2)).
    @test sample_copula(ScriptedRNG(1.0, 2.0), student, 1) ≈ fill(.8849001794597505, 2, 1)
    @test_throws ArgumentError sample_copula(ScriptedRNG(0.0, 0.0), student, 1)
    @test_throws ArgumentError sample_copula(ScriptedRNG(0.0, -1.0), student, 1)
    @test_throws ArgumentError sample_copula(ScriptedRNG(1e50, 2.0), student, 1)
    @test_throws ArgumentError sample_copula(ScriptedRNG(1e50, 2.0), gaussian, 1)
    @test_throws ArgumentError sample_copula(Xoshiro(1), student, 0)
    @test_throws ArgumentError sample_copula(Xoshiro(1), student, 1; batch_size=true)

    inverse_correction = (w -> w^2, w -> sqrt(w))
    inverse_forecast = (u -> 90 + 20u, u -> 110 + 8u)
    small = view(pit, :, 1:3)
    prices = [inverse_forecast[j](inverse_correction[j](small[j, k]))
              for j in axes(small, 1), k in axes(small, 2)]
    @test prices[1, :] ≈ 90 .+ 20 .* small[1, :] .^ 2
    @test prices[2, :] ≈ 110 .+ 8 .* sqrt.(small[2, :])
end

# --- ADR-0331 amendment 1 --------------------------------------------------------------------

using Distributions: MvNormal, MvTDist, Normal, TDist, logpdf, quantile

@testset "Both new keywords are required" begin
    labels = ["A", "B"]
    rows = observations([.2 .3; .8 .1; .4 .7], labels)
    base = (score_pairs=[(1, 2)], min_overlap=2, shrinkage=.2, eigen_floor=.01, df_grid=[4], epsilon=1e-6)
    @test_throws UndefKeywordError fit_copula(rows, 5, labels; base..., family=SelectedDf())
    @test_throws UndefKeywordError fit_copula(rows, 5, labels; base..., overlap_pseudocount=0)
    for bad in (0.5, 201, NaN, -Inf, true)
        @test_throws ArgumentError FixedDf(bad)
    end
    @test FixedDf(8).df == 8.0
    @test FixedDf(Inf).df == Inf
end

# Acceptance 1: the outputs of the fit before this amendment, recorded on 29 Nov 2026 with the
# code at d0946690 (the same panels as the reference and repair testsets above).
@testset "SelectedDf with kappa 0 reproduces the present fit exactly" begin
    labels = ["A/1", "A/2"]
    training = observations([.21 .18; .66 .53; .14 .29; .85 .73; .79 .35; .42 .68], labels)
    model, diagnostics = fit(training, 8, labels)
    @test model.dispersion == [1.0 0.4; 0.4 1.0]
    @test Matrix(model.factor) == [1.0 0.0; 0.4 0.916515138991168]
    @test model.df === 1.0
    @test [c.score for c in diagnostics.candidate_scores] ==
        [0.12431655871568816, 0.12525352240678775, 0.14699327034383103, 0.16760402615778724, 0.23185599961264877]
    three = ["A", "B", "C"]
    pits = [.2 .2 missing; .8 .8 missing; .2 missing .2; .8 missing .8; missing .2 .8; missing .8 .2]
    repaired = fit(observations(pits, three), 8, three; shrinkage=0, eigen_floor=.2,
                   score_pairs=[(1, 2), (1, 3), (2, 3)])
    r = 0.3999999999999999
    @test repaired.model.dispersion == [1.0 r r; r 1.0 -r; r -r 1.0]
    @test Matrix(repaired.model.factor) ==
        [1.0 0.0 0.0; r 0.9165151389911681 0.0; r -0.6110100926607784 0.6831300510639735]
    @test repaired.model.df === 1.0
    @test [c.score for c in repaired.diagnostics.candidate_scores] ==
        [0.28955563665833006, 0.2914293161462993, 0.33726710304285445, 0.38646620504479934, 0.6992728079686588]
end

# The document's worked example (stage 10): five origins, cells A and B, cutoff 10.
const WORKED_CELLS = ["A-rank1", "B-rank2"]
worked_row(a, g, k, w) = (origin=a, coordinate=WORKED_CELLS[g], known_at=k, pit=w)
const WORKED = [worked_row(1, 1, 4, .15), worked_row(1, 2, 6, .10), worked_row(2, 1, 5, .72),
                worked_row(2, 2, 7, .65), worked_row(3, 1, 6, .25), worked_row(3, 2, 8, .75),
                worked_row(4, 1, 7, .82), worked_row(4, 2, 11, .78), worked_row(5, 1, 8, .45)]
worked(; options...) = fit_copula(WORKED, 10, WORKED_CELLS; score_pairs=[(1, 2)], min_overlap=2, shrinkage=0.2,
                                  eigen_floor=0.01, df_grid=[4.0, 8.0], epsilon=1e-8, family=SelectedDf(),
                                  overlap_pseudocount=0, options...)

@testset "The worked example: SelectedDf, FixedDf(8), FixedDf(Inf)" begin
    selected = worked()
    @test selected.model.dispersion[1, 2] ≈ 0.4
    @test selected.model.df == 4
    scores = Dict(c.df => c.score for c in selected.diagnostics.candidate_scores)
    @test round(scores[4.0]; digits=5) == 0.17571
    @test round(scores[8.0]; digits=5) == 0.15123
    @test round(scores[Inf]; digits=5) == 0.13082
    fixed = worked(family=FixedDf(8))
    @test fixed.model.df == 8
    @test fixed.diagnostics.candidate_scores == selected.diagnostics.candidate_scores
    @test fixed.model.dispersion == selected.model.dispersion
    @test worked(family=FixedDf(Inf)).model.df == Inf
    # A fixed df off the grid still scores: it joins the candidates.
    off = worked(family=FixedDf(6))
    @test off.model.df == 6
    @test 6.0 in [c.df for c in off.diagnostics.candidate_scores]
end

@testset "The overlap pseudocount shrinks a pair by its own support" begin
    shrunk = worked(overlap_pseudocount=3)
    # raw 0.5 at overlap 3 becomes 0.5 x 3/(3 + 3) = 0.25; the common shrinkage 0.2 gives 0.2.
    @test shrunk.diagnostics.overlap[1, 2] == 3
    @test shrunk.model.dispersion[1, 2] ≈ 0.2
    @test shrunk.diagnostics.overlap_pseudocount == 3.0
    @test worked().model.dispersion[1, 2] ≈ 0.4
end

@testset "Independence: identity dispersion and zero terms" begin
    ind = worked(family=Independence())
    @test ind.model.dispersion == [1.0 0.0; 0.0 1.0]
    @test ind.model.df == Inf
    later = [worked_row(10, 1, 14, .40), worked_row(10, 2, 16, .70), worked_row(11, 1, 15, .03),
             worked_row(11, 2, 17, .91)]
    scored = score_copula(ind.model, later, 30; origin_terms=true)
    @test scored.selected_score ≈ 0 atol=1e-12
    @test all(t -> isapprox(t.full, 0; atol=1e-12) && isapprox(t.pair, 0; atol=1e-12), scored.origin_terms)
    @test_throws ArgumentError worked(family=Independence(), score_pairs=[(1, 3)])
end

@testset "The full-dimension term: Gaussian reference values" begin
    gaussian = worked(family=FixedDf(Inf)).model
    @test gaussian.dispersion[1, 2] ≈ 0.4
    one = score_copula(gaussian, [worked_row(10, 1, 14, .5), worked_row(10, 2, 15, .5)], 30; origin_terms=true)
    term = only(one.origin_terms)
    @test term.origin == 10
    @test term.cells == 2
    @test term.pair_terms == 1
    @test term.full ≈ -0.5 * log(1 - 0.16) rtol=1e-12
    @test term.pair ≈ -0.5 * log(1 - 0.16) rtol=1e-12
    @test round(term.full; digits=7) == 0.0871767
    identity = worked(family=Independence()).model
    for (x, y) in ((.1, .9), (.37, .52), (.999, .002))
        t = only(score_copula(identity, [worked_row(10, 1, 14, x), worked_row(10, 2, 15, y)], 30;
                              origin_terms=true).origin_terms)
        @test t.full ≈ 0 atol=1e-12
    end
end

# A three-cell panel that gives a positive definite dispersion; the fit is held at t(4).
const RAGGED_CELLS = ["A", "B", "C"]
const RAGGED_TRAINING = observations([.2 .3 .25; .8 .7 .9; .3 .6 .2; .7 .8 .6; .1 .2 .4; .9 .6 .8;
                                      .4 .1 .3; .6 .9 .7], RAGGED_CELLS)
ragged(; options...) = fit_copula(RAGGED_TRAINING, 9, RAGGED_CELLS; score_pairs=[(1, 2), (1, 3), (2, 3)],
                                  min_overlap=2, shrinkage=.2, eigen_floor=.01, df_grid=[4, 8], epsilon=1e-6,
                                  family=FixedDf(4), overlap_pseudocount=0, options...)

"""The bivariate t(nu) log copula density at PITs (x, y) with coefficient r: the pairwise formula."""
function pairwise_t(nu, r, x, y)
    dist = TDist(nu)
    a, b = quantile(dist, x), quantile(dist, y)
    q = (a^2 - 2r * a * b + b^2) / (1 - r^2)
    return -log(2π) - 0.5 * log(1 - r^2) - (nu + 2) / 2 * log1p(q / nu) - logpdf(dist, a) - logpdf(dist, b)
end

@testset "Ragged origins: two cells, one cell, three cells" begin
    model = ragged().model
    @test model.df == 4
    later = [event(9, "A", 10, .35), event(9, "C", 11, .62),
             event(10, "B", 11, .55),
             event(11, "A", 12, .12), event(11, "B", 12, .81), event(11, "C", 13, .47)]
    scored = score_copula(model, later, 20; origin_terms=true)
    byorigin = Dict(t.origin => t for t in scored.origin_terms)
    two, one, three = byorigin[9], byorigin[10], byorigin[11]
    @test two.cells == 2
    @test two.full ≈ pairwise_t(4, model.dispersion[1, 3], .35, .62) rtol=1e-10
    @test two.full ≈ two.pair rtol=1e-10
    @test one.cells == 1
    @test one.full == 0
    @test one.pair == 0 && one.pair_terms == 0
    @test three.cells == 3
    dist = TDist(4)
    z = quantile.(dist, [.12, .81, .47])
    reference = logpdf(MvTDist(4.0, zeros(3), Matrix(model.dispersion)), z) - sum(logpdf.(dist, z))
    @test three.full ≈ reference atol=1e-10
    @test three.pair_terms == 3
    # Totals reproduce the means.
    @test sum(t.pair for t in scored.origin_terms) / sum(t.pair_terms for t in scored.origin_terms) ≈
        scored.selected_score atol=1e-12
    @test sum(t.pair_terms for t in scored.origin_terms) == scored.terms
    # A subset of cells: the full term is over the observed cells of the subset only.
    sub = score_copula(model, later, 20; origin_terms=true, cells=["A", "C"])
    subthree = only(t for t in sub.origin_terms if t.origin == 11)
    @test subthree.cells == 2
    @test subthree.full ≈ pairwise_t(4, model.dispersion[1, 3], .12, .47) rtol=1e-10
    @test subthree.pair == three.pair
    @test_throws ArgumentError score_copula(model, later, 20; origin_terms=true, cells=["A", "Z"])
    @test_throws ArgumentError score_copula(model, later, 20; origin_terms=true, cells=["A", "A"])
    @test !hasproperty(score_copula(model, later, 20), :origin_terms)
end

@testset "Origins that share an observed-cell pattern share one factor, term for term" begin
    model = ragged().model
    # Patterns {A, C}, {A, B, C}, {A, C}, {A, B, C}, {B}, {B, C}: each repeated pattern reuses
    # the factor of its first origin; every term equals the origin scored alone, bit for bit.
    later = [event(9, "A", 10, .35), event(9, "C", 11, .62),
             event(10, "A", 11, .12), event(10, "B", 11, .81), event(10, "C", 12, .47),
             event(11, "A", 12, .71), event(11, "C", 12, .08),
             event(12, "A", 13, .55), event(12, "B", 13, .29), event(12, "C", 14, .93),
             event(13, "B", 14, .44),
             event(14, "B", 15, .66), event(14, "C", 15, .21)]
    scored = score_copula(model, later, 20; origin_terms=true)
    @test [t.origin for t in scored.origin_terms] == 9:14
    @test [t.cells for t in scored.origin_terms] == [2, 3, 2, 3, 1, 2]
    for t in scored.origin_terms
        t.cells < 2 && continue
        alone = only(score_copula(model, [r for r in later if r.origin == t.origin], 20; origin_terms=true).origin_terms)
        @test t.full === alone.full
        @test t.pair === alone.pair && t.pair_terms == alone.pair_terms
    end
    @test only(t.full for t in scored.origin_terms if t.origin == 13) == 0
end

@testset "Exceedance diagnostics against a known t(4) model" begin
    cells = ["A", "B"]
    truth = copula_model(cells, [1.0 0.5; 0.5 1.0]; df=4, cutoff=1, score_pairs=[(1, 2)], epsilon=1e-6)
    @test truth.df == 4
    @test truth.dispersion == [1.0 0.5; 0.5 1.0]
    draws = sample_copula(Xoshiro(2026), truth, 4000)
    records = [(origin=i, coordinate=cells[j], known_at=i + 1, pit=draws[j, i]) for i in 1:4000 for j in 1:2]
    report = exceedance_diagnostics(Xoshiro(7), truth, records, 4002; levels=[.1, .05], draws=20000)
    @test length(report) == 2
    row = only(r for r in report if r.level == .1)
    @test row.pair == ("A", "B")
    @test row.terms == 4000
    se = sqrt(row.simulated_low * (1 - row.simulated_low) / row.terms)
    @test abs(row.observed_low - row.simulated_low) < 3se
    seh = sqrt(row.simulated_high * (1 - row.simulated_high) / row.terms)
    @test abs(row.observed_high - row.simulated_high) < 3seh
    @test row.simulated_low > .1^2  # joint tails heavier than independence
    @test report == exceedance_diagnostics(Xoshiro(7), truth, records, 4002; levels=[.1, .05], draws=20000)
    @test_throws ArgumentError exceedance_diagnostics(Xoshiro(7), truth, records, 4002; levels=[.6], draws=10)
    @test_throws ArgumentError exceedance_diagnostics(Xoshiro(7), truth, records, 4002; levels=[.1], draws=0)
    @test_throws ArgumentError copula_model(cells, [1.0 1.5; 1.5 1.0]; df=4, cutoff=1, score_pairs=[(1, 2)],
                                            epsilon=1e-6)
end

# Track retained factor buffers, not cumulative allocations: unique patterns must
# not keep every dense Cholesky alive until scoring finishes.
struct FactorProbeMatrix <: AbstractMatrix{Float64}
    data::Matrix{Float64}
    factors::Vector{WeakRef}
    live::Base.RefValue{Int}
end
Base.size(m::FactorProbeMatrix) = size(m.data)
Base.getindex(m::FactorProbeMatrix, i::Int, j::Int) = m.data[i, j]
function DskitCopulas._observed_factor(m::FactorProbeMatrix, observed)
    factor = DskitCopulas._observed_factor(m.data, observed)
    push!(m.factors, WeakRef(factor.factors))
    GC.gc()
    m.live[] = max(m.live[], count(r -> r.value !== nothing, m.factors))
    return factor
end

@testset "origin scoring retains at most one pattern group of factors" begin
    rng = Xoshiro(73)
    pits = rand(rng, 24, 16)
    for i in axes(pits, 1), j in axes(pits, 2)
        rand(rng) < 0.25 && (pits[i,j] = NaN)
    end
    matrix = FactorProbeMatrix(Matrix{Float64}(I, 16, 16), WeakRef[], Ref(0))
    got = DskitCopulas._origin_terms(pits, collect(1:24), [(1,2)], matrix, Inf, 1e-6, collect(1:16))
    @test [r.origin for r in got] == collect(1:24)
    @test matrix.live[] <= 2  # previous RHS value may still be live at assignment
    @test length(matrix.factors) == length(unique([findall(!isnan, row) for row in eachrow(pits)]))
end

@testset "NearestCorrelation: Higham's projection instead of the uniform shrink" begin
    # Higham (2002), section 4: the nearest correlation matrix to [1 1 0; 1 1 1; 0 1 1].
    raw = [1.0 1 0; 1 1 1; 0 1 1]
    near, iterations, change = DskitCopulas._repair(NearestCorrelation(), raw, 0.0, 1e-10)
    @test near ≈ [1 .7607 .1573; .7607 1 .7607; .1573 .7607 1] atol=1e-4
    @test all(near[j, j] == 1.0 for j in 1:3)
    @test iterations >= 1
    @test change ≈ maximum(abs.(near .- raw))
    # A valid matrix after the nominal shrinkage is left exactly as the shrink made it.
    valid = [1.0 .5 .2; .5 1 .3; .2 .3 1]
    kept, none, unchanged = DskitCopulas._repair(NearestCorrelation(), valid, .1, .05)
    @test kept == [j == k ? 1.0 : .9 * valid[j, k] for j in 1:3, k in 1:3]
    @test (none, unchanged) == (0, 0.0)
    # Non-convergence within the declared iterations refuses.
    @test_throws ArgumentError DskitCopulas._repair(NearestCorrelation(; max_iterations=1, tolerance=1e-14),
                                                    raw, 0.0, 1e-10)
    @test_throws ArgumentError NearestCorrelation(; tolerance=0)
    @test_throws ArgumentError NearestCorrelation(; max_iterations=0)
end

@testset "NearestCorrelation in a fit: the nominal shrinkage is the effective one" begin
    labels = ["A", "B", "C"]
    pits = [.2 .2 missing; .8 .8 missing; .2 missing .2; .8 missing .8;
            missing .2 .8; missing .8 .2]
    options = (shrinkage=0, eigen_floor=.2, score_pairs=[(1, 2), (1, 3), (2, 3)])
    uniform = fit(observations(pits, labels), 8, labels; options...)
    @test uniform.diagnostics.repair_method == "uniform_shrink"
    @test uniform.diagnostics.projection_iterations == 0
    nearest = fit(observations(pits, labels), 8, labels; options..., repair=NearestCorrelation())
    d = nearest.model.dispersion
    @test nearest.diagnostics.repair_method == "nearest_correlation"
    @test nearest.diagnostics.raw_eigenmin ≈ -1
    @test nearest.diagnostics.effective_shrinkage == 0
    @test nearest.diagnostics.projection_iterations >= 1
    @test all(d[j, j] == 1.0 for j in 1:3)
    @test eigmin(Symmetric(d)) >= .2 - 1e-8
    @test nearest.model.factor * nearest.model.factor' ≈ d
    # The projection moves the matrix no further than the uniform shrink did (Frobenius).
    raw = [1 1 1; 1 1 -1; 1 -1 1]
    @test sum(abs2, d .- raw) <= sum(abs2, uniform.model.dispersion .- raw) + 1e-12
    # The default stays the ADR-0331 uniform shrink, unchanged.
    @test uniform.model.dispersion ≈ [1 .4 .4; .4 1 -.4; .4 -.4 1]
end
