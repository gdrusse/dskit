# The copula tasks of ADR-0331 amendments 1 and 2: `copula_terms` refits a copula per fold and
# candidate on a chain's joint record and writes per-origin log densities with a dated manifest;
# `copula_study` does the same on a seeded synthetic panel and reports the refit share of the
# block-sum variance; `copula_scenarios` fits one candidate on a joint record at a cutoff and
# writes its dispersion and seeded draws. All start through the launcher (ADR-0328 amendment 2).
# The record readers read only through `read_record` under the config's read_bound (ADR-0334 D9).

"""The task that writes per-origin copula terms from a chain's joint record."""
struct CopulaTerms <: RunTask end

"""The task that writes per-origin copula terms from a seeded synthetic panel."""
struct CopulaStudy <: RunTask end

"""The task that fits one candidate on a joint record at a cutoff and writes its dispersion and draws (ADR-0331 amendment 2)."""
struct CopulaScenarios <: RunTask end

const COPULA_TERMS_KEYS = ("record", "sessions", "cells", "folds", "candidates", "exceedance")
const COPULA_SCENARIOS_KEYS = ("record", "cutoff", "cells", "candidate", "scenarios")
const COPULA_STUDY_KEYS = ("seed", "geometry", "truth", "candidates")
const CANDIDATE_KEYS = ("id", "family", "min_overlap", "shrinkage", "eigen_floor", "overlap_pseudocount",
                        "df_grid", "epsilon", "score_pairs")
"""A candidate's optional key: its dispersion repair (absent = `uniform_shrink`, ADR-0331 amendment 3)."""
const CANDIDATE_REPAIR_KEY = "repair"

"""The terms table and the study's terms table, written beside their manifests."""
const TERMS_TABLE = "copula_terms"
const STUDY_TABLE = "copula_study_terms"

"""The fitted dispersion and the scenario uniforms of `copula_scenarios`, each beside its manifest."""
const DISPERSION_TABLE = "copula_dispersion"
const DRAWS_TABLE = "copula_draws"

"""`value` after checking it is a JSON object with exactly `keys` (plus `notes`); refuses (`bad_config`) naming `what`."""
function object_with(what::AbstractString, value, keys)
    value isa Dict{String,Any} || refuse("bad_config", "$(what) must be an object")
    for key in sort!(collect(Base.keys(value)))
        (key in keys || key == NOTES_KEY) || refuse("bad_config", "unknown key $(what).$(key)")
    end
    for key in keys
        haskey(value, key) || refuse("bad_config", "$(what) has no $(key)")
    end
    return value
end

"""`value` as an integer of at least `minimum`; refuses (`bad_config`) naming `what`."""
function int_at(what::AbstractString, value, minimum::Int)
    (value isa Int && value >= minimum) || refuse("bad_config", "$(what) must be an integer of at least $(minimum)")
    return value
end

"""`value` as a finite number; refuses (`bad_config`) naming `what`."""
function number_at(what::AbstractString, value)
    (value isa Real && !(value isa Bool) && isfinite(value)) || refuse("bad_config", "$(what) must be a finite number")
    return Float64(value)
end

# --- families: config ids to DskitCopulas families ---------------------------------------------

"""One family or dispersion repair a config may name: the keys its spec holds and its constructor from the spec."""
struct FamilyEntry{F}
    keys::Tuple{Vararg{String}}
    build::F
end

"""The families a config names by `family.id` (ADR-0331 amendment 1; U5a reuses this registry)."""
const FAMILIES = Dict{String,FamilyEntry}(
    "selected" => FamilyEntry(("id",), spec -> DskitCopulas.SelectedDf()),
    "fixed" => FamilyEntry(("id", "df"), spec -> DskitCopulas.FixedDf(number_at("family.df", spec["df"]))),
    "gaussian" => FamilyEntry(("id",), spec -> DskitCopulas.FixedDf(Inf)),
    "independence" => FamilyEntry(("id",), spec -> DskitCopulas.Independence()))

"""The dispersion repairs a candidate names by `repair.id` (ADR-0331 amendment 3)."""
const REPAIRS = Dict{String,FamilyEntry}(
    "uniform_shrink" => FamilyEntry(("id",), spec -> DskitCopulas.UniformShrink()),
    "nearest_correlation" => FamilyEntry(("id",), spec -> DskitCopulas.NearestCorrelation()))

"""
    repair_from(spec)

The DskitCopulas dispersion repair of a config spec `{id}`: `uniform_shrink` or
`nearest_correlation`. Refuses (`bad_config`) an unknown id or an extra key.
"""
function repair_from(spec)
    spec isa Dict{String,Any} && get(spec, "id", nothing) isa String ||
        refuse("bad_config", "a repair is an object {id}")
    entry = get(REPAIRS, spec["id"], nothing)
    entry === nothing && refuse("bad_config", "unknown repair $(repr(spec["id"])); known: $(sort!(collect(keys(REPAIRS))))")
    object_with("repair $(spec["id"])", spec, entry.keys)
    return entry.build(spec)
end

"""
    family_from(spec)

The DskitCopulas family of a config spec `{id, ...}`: `selected`, `fixed` {df}, `gaussian` or
`independence`. Refuses (`bad_config`) an unknown id, a missing or extra key, or a df the family
does not take.
"""
function family_from(spec)
    spec isa Dict{String,Any} && get(spec, "id", nothing) isa String ||
        refuse("bad_config", "a family is an object {id, ...}")
    entry = get(FAMILIES, spec["id"], nothing)
    entry === nothing && refuse("bad_config", "unknown family $(repr(spec["id"])); known: $(sort!(collect(keys(FAMILIES))))")
    object_with("family $(spec["id"])", spec, entry.keys)
    return try
        entry.build(spec)
    catch err
        err isa ArgumentError || rethrow()
        refuse("bad_config", "family $(spec["id"]): $(err.msg)")
    end
end

"""
    Candidate

One candidate's fit settings: its id, family and the keywords `fit_copula` takes (score pairs
as index tuples over `cells`).
"""
struct Candidate
    id::String
    family::DskitCopulas.CopulaFamily
    options::NamedTuple
end

"""
    candidate_from(doc, cells, what)

One candidate's settings from the object `doc` over the coordinate IDs `cells` (score pairs as
index tuples over `cells`); refuses (`bad_config`) a malformed one, naming `what`.
"""
function candidate_from(doc, cells::Vector{String}, what::AbstractString)
    doc isa Dict{String,Any} || refuse("bad_config", "$(what) must be an object")
    object_with(what, filter(kv -> kv.first != CANDIDATE_REPAIR_KEY, doc), CANDIDATE_KEYS)
    doc["id"] isa String || refuse("bad_config", "$(what).id must be a name")
    grid = doc["df_grid"]
    (grid isa Vector{Any} && all(x -> x isa Real && !(x isa Bool), grid)) ||
        refuse("bad_config", "$(what).df_grid must be a list of numbers")
    pairs = doc["score_pairs"]
    (pairs isa Vector{Any} && all(p -> p isa Vector{Any} && length(p) == 2 && all(x -> x isa String, p), pairs)) ||
        refuse("bad_config", "$(what).score_pairs must be a list of two cell names each")
    function index(name)
        j = findfirst(==(name), cells)
        j === nothing && refuse("bad_config", "$(what).score_pairs names $(repr(name)), not one of the cells")
        return j
    end
    options = (score_pairs=[(index(p[1]), index(p[2])) for p in pairs],
               min_overlap=int_at("$(what).min_overlap", doc["min_overlap"], 2),
               shrinkage=number_at("$(what).shrinkage", doc["shrinkage"]),
               eigen_floor=number_at("$(what).eigen_floor", doc["eigen_floor"]),
               overlap_pseudocount=number_at("$(what).overlap_pseudocount", doc["overlap_pseudocount"]),
               df_grid=Float64.(grid), epsilon=number_at("$(what).epsilon", doc["epsilon"]),
               repair=haskey(doc, CANDIDATE_REPAIR_KEY) ? repair_from(doc[CANDIDATE_REPAIR_KEY]) :
                      DskitCopulas.UniformShrink())
    return Candidate(doc["id"], family_from(doc["family"]), options)
end

"""The candidates of `docs` over the coordinate IDs `cells`; refuses (`bad_config`) a malformed one."""
function candidates_from(docs, cells::Vector{String})
    (docs isa Vector{Any} && !isempty(docs)) || refuse("bad_config", "settings.candidates must be a non-empty list")
    found = [candidate_from(doc, cells, "settings.candidates[$(i)]") for (i, doc) in enumerate(docs)]
    allunique(c.id for c in found) || refuse("bad_config", "settings.candidates ids must be distinct")
    return found
end

"""
    copula_call(f, at, candidate)

`f()`, with an `ArgumentError` of DskitCopulas (thin support, a numerical failure) turned into a
refusal (`copula`) naming `at` (a fold number, or the text of where the fit ran) and the
candidate: a fit the data cannot support is a result.
"""
function copula_call(f, at::AbstractString, candidate::Candidate)
    return try
        f()
    catch err
        err isa ArgumentError || rethrow()
        refuse("copula", "$(at), candidate $(candidate.id): $(err.msg)")
    end
end

copula_call(f, fold::Integer, candidate::Candidate) = copula_call(f, "fold $(fold)", candidate)

"""A number for JSON: `nothing` for a non-finite value (an Inf df is the Gaussian, a NaN share has no origins)."""
json_number(x::Real) = isfinite(x) ? x : nothing

"""The fields that name one candidate's fit: its id, df and dispersion repair (`fits.json` and the scenario manifests)."""
fit_fields(candidate::Candidate, fitted) = Dict{String,Any}(
    "candidate" => candidate.id, "df" => json_number(fitted.model.df),
    "raw_eigenmin" => fitted.diagnostics.raw_eigenmin, "effective_shrinkage" => fitted.diagnostics.effective_shrinkage,
    "repair_method" => fitted.diagnostics.repair_method,
    "projection_iterations" => fitted.diagnostics.projection_iterations,
    "projection_change" => fitted.diagnostics.projection_change)

"""The fit diagnostics `fits.json` carries for one fold and candidate."""
function fit_doc(fold, candidate::Candidate, fitted, exceedance)
    d = fitted.diagnostics
    return merge(fit_fields(candidate, fitted), Dict{String,Any}(
        "fold" => fold,
        "prior_only_pairs" => d.prior_only_pairs, "coverage" => d.coverage, "terms" => d.terms,
        "clipped_pits" => d.clipped_pits,
        "side_counts" => Dict{String,Any}("lower" => d.side_counts.lower, "upper" => d.side_counts.upper,
                                          "ties" => d.side_counts.ties),
        "candidate_scores" => [Dict{String,Any}("df" => json_number(c.df), "score" => c.score) for c in d.candidate_scores],
        "exceedance" => [Dict{String,Any}("pair" => collect(r.pair), "level" => r.level, "terms" => r.terms,
                                          "observed_low" => json_number(r.observed_low),
                                          "observed_high" => json_number(r.observed_high),
                                          "simulated_low" => r.simulated_low, "simulated_high" => r.simulated_high)
                         for r in exceedance]))
end

"""The terms rows of one fold and candidate: one per scored origin, `date` mapping an origin to its date (or `nothing`)."""
terms_rows(fold, candidate::Candidate, scored) =
    [(fold=Int64(fold), candidate=candidate.id, origin=Int64(t.origin), cells=Int64(t.cells), full=t.full,
      pair=t.pair, pair_terms=Int64(t.pair_terms)) for t in scored.origin_terms]

"""The columns of terms rows, with `origin_date` from `dates` when given."""
function terms_columns(rows, dates)
    base = (fold=Int64[r.fold for r in rows], candidate=String[r.candidate for r in rows],
            origin=Int64[r.origin for r in rows])
    dated = dates === nothing ? base : merge(base, (origin_date=Date[dates[r.origin] for r in rows],))
    return merge(dated, (cells=Int64[r.cells for r in rows], full=Float64[r.full for r in rows],
                         pair=Float64[r.pair for r in rows], pair_terms=Int64[r.pair_terms for r in rows]))
end

"""
    write_table(dir, table, columns, manifest)

Write `<table>.arrow` (the Arrow IPC file of `columns`) and its manifest `<table>.json` under
`dir`, both atomically; the manifest is `manifest` plus `table`, `file`, `sha256` and `rows`.
Returns the Arrow file's sha256.
"""
function write_table(dir::AbstractString, table::AbstractString, columns::NamedTuple, manifest::AbstractDict)
    mkpath(dir)
    file = "$(table).arrow"
    sha = write_atomic(joinpath(dir, file), arrow_bytes(columns))
    write_json_atomic(joinpath(dir, "$(table).json"),
                      merge(Dict{String,Any}(manifest), Dict{String,Any}("table" => table, "file" => file,
                                                                         "sha256" => sha, "rows" => length(first(columns)))))
    return sha
end

"""
    write_terms(dir, rows, index, config; index_sha256, read_bound, cells)

The terms file of `copula_terms` and its manifest (ADR-0331 amendment 1, decision 6): each row
dated by the record's session table; the manifest carries the record index sha256, the config's
read_bound, the index's seal, the cells and the date range over `origin_date`.
"""
function write_terms(dir::AbstractString, rows, index::RecordIndex; index_sha256::AbstractString,
                     read_bound::Date, cells::Vector{String})
    dates = Dict(index.sessions)
    columns = terms_columns(rows, dates)
    span = columns.origin_date
    return write_table(dir, TERMS_TABLE, columns, Dict{String,Any}(
        "record_index_sha256" => index_sha256, "read_bound" => string(read_bound), "seal" => string(index.seal),
        "cells" => cells, "date_range" => Dict{String,Any}("min" => string(minimum(span)), "max" => string(maximum(span)))))
end

"""
    records_from(rows, roster, known_at = r -> r.appended_at)

The joint-record rows as copula records (origin, coordinate, known_at, pit): the coordinate is
the row's roster name and `known_at(row)` its known time (by default the appending cutoff a read
record carries; the solve-time copula step passes its own cutoff, as every row in the carried
record is known by then).
"""
records_from(rows, roster::Vector{String}, known_at=r -> r.appended_at) =
    [(origin=Int(r.a), coordinate=roster[r.g], known_at=Int(known_at(r)), pit=r.w) for r in rows]

"""
    listed_record(config, ref)

The record index's path after checking that the reference `ref` (`settings.record`) appears
under `boundary.files` with the same path and sha256 (else refuse `record_not_listed`): the
launcher has then applied its manifest rules to the index before Julia started.
"""
function listed_record(config::RunConfig, ref)
    files = setting(config, "boundary", "files")
    files isa Dict{String,Any} || refuse("bad_config", "boundary.files must be an object of file references")
    (ref isa Dict{String,Any} && get(ref, "path", nothing) isa String && get(ref, "sha256", nothing) isa String) ||
        refuse("bad_config", "settings.record is a file reference {path, sha256}")
    target = config_path(config, ref["path"])
    listed = any(r -> r isa Dict{String,Any} && get(r, "path", nothing) isa String &&
                      config_path(config, r["path"]) == target && get(r, "sha256", nothing) == ref["sha256"],
                 values(files))
    listed || refuse("record_not_listed", "settings.record $(target) is not listed under boundary.files with " *
                                          "sha256 $(ref["sha256"]): the launcher checks a record only there")
    path = verified_path(config, ref)
    basename(path) == RECORD_INDEX || refuse("bad_config", "settings.record must name a record's $(RECORD_INDEX)")
    return path
end

"""The folds of `docs`: (id, fit_cutoff, score_cutoff), fit before score and score within `known_through`."""
function folds_from(docs, known_through::Int)
    (docs isa Vector{Any} && !isempty(docs)) || refuse("bad_config", "settings.folds must be a non-empty list")
    folds = map(enumerate(docs)) do (i, doc)
        what = "settings.folds[$(i)]"
        object_with(what, doc, ("id", "fit_cutoff", "score_cutoff"))
        fold = (id=int_at("$(what).id", doc["id"], 0), fit=int_at("$(what).fit_cutoff", doc["fit_cutoff"], 1),
                score=int_at("$(what).score_cutoff", doc["score_cutoff"], 1))
        fold.fit < fold.score || refuse("bad_config", "$(what): fit_cutoff $(fold.fit) must precede score_cutoff $(fold.score)")
        fold.score <= known_through ||
            refuse("bad_config", "$(what): score_cutoff $(fold.score) is past settings.sessions.known_through $(known_through)")
        fold
    end
    allunique(f.id for f in folds) || refuse("bad_config", "settings.folds ids must be distinct")
    return folds
end

"""The exceedance settings {levels, draws, seed}."""
function exceedance_from(doc)
    object_with("settings.exceedance", doc, ("levels", "draws", "seed"))
    levels = doc["levels"]
    (levels isa Vector{Any} && !isempty(levels)) || refuse("bad_config", "settings.exceedance.levels must be a non-empty list")
    return (levels=[number_at("settings.exceedance.levels", q) for q in levels],
            draws=int_at("settings.exceedance.draws", doc["draws"], 1),
            seed=int_at("settings.exceedance.seed", doc["seed"], 0))
end

"""
    run_task(::CopulaTerms, config, launch)

Settings (default deny): `record` {path, sha256} (the record's index, also listed under
`boundary.files`), `sessions` {origin_before, known_through}, `cells` (coordinate IDs among the
record's roster), `folds` [{id, fit_cutoff, score_cutoff}], `candidates` [{id, family,
min_overlap, shrinkage, eigen_floor, overlap_pseudocount, df_grid, epsilon, score_pairs}] and
`exceedance` {levels, draws, seed}. In this order: the settings, `listed_record`, then
`read_record` under `boundary.read_bound` through `known_through` (the session bound only
chooses folds; the date bound is `read_record`'s). Each fold and candidate is fit at
`fit_cutoff` and scored at `score_cutoff` with per-origin terms over `cells`; `fits.json` holds
the diagnostics and the exceedance rows (each from `Xoshiro(seed)`). Writes the terms file and
its manifest under the output root and returns the row count and the sha256s.
"""
function run_task(::CopulaTerms, config::RunConfig, launch)
    settings = owned_section(config, "settings", COPULA_TERMS_KEYS)
    owned_section(config, "boundary", BOUNDARY_KEYS)
    read_bound = parse_date("boundary.read_bound", setting(config, "boundary", "read_bound"))
    sessions = object_with("settings.sessions", settings["sessions"], ("origin_before", "known_through"))
    origin_before = int_at("settings.sessions.origin_before", sessions["origin_before"], 1)
    known_through = int_at("settings.sessions.known_through", sessions["known_through"], 1)
    cells = string_list("settings.cells", settings["cells"])
    folds = folds_from(settings["folds"], known_through)
    candidates = candidates_from(settings["candidates"], cells)
    exceedance = exceedance_from(settings["exceedance"])
    path = listed_record(config, settings["record"])
    rows = read_record(dirname(path); sha256=settings["record"]["sha256"], read_bound, through=known_through)
    index = read_index(dirname(path); sha256=settings["record"]["sha256"])
    missing_cells = setdiff(cells, index.cells)
    isempty(missing_cells) || refuse("bad_config", "settings.cells $(missing_cells) are not in the record's roster $(index.cells)")
    records = [r for r in records_from(rows, index.cells) if r.origin < origin_before]
    terms, fits = NamedTuple[], Dict{String,Any}[]
    for fold in folds, candidate in candidates
        fitted = copula_call(fold.id, candidate) do
            DskitCopulas.fit_copula(records, fold.fit, cells; family=candidate.family, candidate.options...)
        end
        scored = copula_call(fold.id, candidate) do
            DskitCopulas.score_copula(fitted.model, records, fold.score; origin_terms=true, cells)
        end
        report = copula_call(fold.id, candidate) do
            DskitCopulas.exceedance_diagnostics(Random.Xoshiro(exceedance.seed), fitted.model, records, fold.score;
                                                levels=exceedance.levels, draws=exceedance.draws)
        end
        append!(terms, terms_rows(fold.id, candidate, scored))
        push!(fits, fit_doc(fold.id, candidate, fitted, report))
    end
    root = output_root(config)
    sha = write_terms(root, terms, index; index_sha256=settings["record"]["sha256"], read_bound, cells)
    fits_sha = write_json_atomic(joinpath(root, "fits.json"), Dict{String,Any}("fits" => fits))
    return Dict{String,Any}("rows" => length(terms), "terms_sha256" => sha, "fits_sha256" => fits_sha,
                            "record_index_sha256" => settings["record"]["sha256"])
end

# --- copula_scenarios (ADR-0331 amendment 2, decision 2) -------------------------------------

"""
    scenario_cutoff(value, index)

The fit cutoff of `settings.cutoff`: an integer of at least 2 and at most one past the record
index's last dated session (that session is undated and holds no segment); refuses (`bad_config`).
"""
function scenario_cutoff(value, index::RecordIndex)
    cutoff = int_at("settings.cutoff", value, 2)
    isempty(index.sessions) && refuse("bad_config", "settings.cutoff: the record dates no session")
    last_session = first(last(index.sessions))
    cutoff <= last_session + 1 ||
        refuse("bad_config", "settings.cutoff $(cutoff) is past the record's last dated session $(last_session) + 1")
    return cutoff
end

"""The versions a scenario manifest records: `chain_versions` plus DskitCopulas and Distributions."""
function copula_versions()
    versions = chain_versions()
    for m in (DskitCopulas, Distributions)
        versions["packages"][string(nameof(m))] = string(pkgversion(m))
    end
    return versions
end

"""The rows of matrix `m` as (coordinate, list) columns named `coordinate` and `field`, over `cells`."""
matrix_columns(cells::Vector{String}, m::AbstractMatrix, field::Symbol) =
    NamedTuple{(:coordinate, field)}((copy(cells), Vector{Float64}[Vector{Float64}(m[i, :]) for i in axes(m, 1)]))

"""
    run_task(::CopulaScenarios, config, launch)

Settings (default deny, every key required): `record` {path, sha256} (the record's index, also
listed under `boundary.files`), `cutoff` (the fit session), `cells` (coordinate IDs among the
record's roster), `candidate` (one object of `CANDIDATE_KEYS`) and `scenarios` {count, seed}. In
this order: the settings, `listed_record`, the index (`cutoff` at least 2 and at most one past its
last dated session), `read_record` under `boundary.read_bound` through `cutoff`, `records_from`,
then `fit_copula` at `cutoff` and `sample_copula` on `cutoff_rng(seed, cutoff)`, each inside
`copula_call`. Writes `copula_dispersion` (coordinate, values) and `copula_draws` (coordinate,
uniforms of length count) under the output root, each manifest carrying the record index
sha256, read_bound, seal, cells, cutoff, seed, count, the candidate's family, its requested
`options` (every parsed option but score_pairs, which the config hash in the launch receipt
names) and `fit_fields`, and the versions. Nothing is written before every refusal has passed.
"""
function run_task(::CopulaScenarios, config::RunConfig, launch)
    settings = object_with("settings", setting(config, "settings"), COPULA_SCENARIOS_KEYS)
    owned_section(config, "boundary", BOUNDARY_KEYS)
    read_bound = parse_date("boundary.read_bound", setting(config, "boundary", "read_bound"))
    cells = string_list("settings.cells", settings["cells"])
    candidate = candidate_from(settings["candidate"], cells, "settings.candidate")
    draws = object_with("settings.scenarios", settings["scenarios"], ("count", "seed"))
    count = int_at("settings.scenarios.count", draws["count"], 1)
    seed = int_at("settings.scenarios.seed", draws["seed"], 0)
    path = listed_record(config, settings["record"])
    sha = settings["record"]["sha256"]
    index = read_index(dirname(path); sha256=sha)
    cutoff = scenario_cutoff(settings["cutoff"], index)
    missing_cells = setdiff(cells, index.cells)
    isempty(missing_cells) || refuse("bad_config", "settings.cells $(missing_cells) are not in the record's roster $(index.cells)")
    rows = read_record(dirname(path); sha256=sha, read_bound, through=cutoff)
    records = records_from(rows, index.cells)
    at = "cutoff $(cutoff)"
    fitted = copula_call(at, candidate) do
        DskitCopulas.fit_copula(records, cutoff, cells; family=candidate.family, candidate.options...)
    end
    uniforms = copula_call(at, candidate) do
        DskitCopulas.sample_copula(cutoff_rng(seed, cutoff), fitted.model, count)
    end
    manifest = merge(fit_fields(candidate, fitted), Dict{String,Any}(
        "record_index_sha256" => sha, "read_bound" => string(read_bound), "seal" => string(index.seal),
        "cells" => cells, "cutoff" => cutoff, "seed" => seed, "count" => count,
        "family" => settings["candidate"]["family"], "versions" => copula_versions(),
        "options" => Dict{String,Any}(string(k) => v for (k, v) in pairs(candidate.options)
                                      if k ∉ (:score_pairs, :repair))))  # the repair is repair_method
    root = output_root(config)
    order = fitted.model.coordinates  # the rows of the dispersion and of the draws
    dispersion_sha = write_table(root, DISPERSION_TABLE, matrix_columns(order, fitted.model.dispersion, :values), manifest)
    draws_sha = write_table(root, DRAWS_TABLE, matrix_columns(order, uniforms, :uniforms), manifest)
    return Dict{String,Any}("dispersion_sha256" => dispersion_sha, "draws_sha256" => draws_sha,
                            "record_index_sha256" => sha, "rows" => length(cells))
end

# --- copula_study -----------------------------------------------------------------------------

"""The sample variance of `xs` (0 for fewer than two values)."""
function sample_variance(xs)
    n = length(xs)
    n < 2 && return 0.0
    m = sum(xs) / n
    return sum(x -> (x - m)^2, xs) / (n - 1)
end

"""
    refit_share(refit, frozen)

The refit share of the block-sum variance: with S the block sums of the `full` terms under the
first block's fit held fixed (`frozen`) and D the change when each block is refit (`refit -
frozen`), Var(D) / (Var(D) + Var(S)), in [0, 1] (0 when both variances are 0).
"""
function refit_share(refit::Vector{Float64}, frozen::Vector{Float64})
    change = sample_variance(refit .- frozen)
    total = change + sample_variance(frozen)
    return total == 0 ? 0.0 : change / total
end

"""The study geometry {cells, periods, period_length, warmup, horizon}."""
function geometry_from(doc)
    object_with("settings.geometry", doc, ("cells", "periods", "period_length", "warmup", "horizon"))
    return (cells=string_list("settings.geometry.cells", doc["cells"]),
            periods=int_at("settings.geometry.periods", doc["periods"], 2),
            period_length=int_at("settings.geometry.period_length", doc["period_length"], 1),
            warmup=int_at("settings.geometry.warmup", doc["warmup"], 1),
            horizon=int_at("settings.geometry.horizon", doc["horizon"], 0))
end

"""
    study_panel(seed, geometry, truth, template)

The seeded synthetic records: `warmup + periods * period_length` origins, each a joint draw of
the declared truth (`family` fixed or gaussian, equicorrelation `rho`) over the cells, known
`horizon` sessions after its origin. The truth model takes its score pairs and interior bound
from the candidate `template` (they do not change the draws).
"""
function study_panel(seed::Int, geometry, truth, template::Candidate)
    object_with("settings.truth", truth, ("family", "rho"))
    family = family_from(truth["family"])
    family isa DskitCopulas.FixedDf || refuse("bad_config", "settings.truth.family must be fixed or gaussian")
    rho = number_at("settings.truth.rho", truth["rho"])
    p = length(geometry.cells)
    dispersion = [j == k ? 1.0 : rho for j in 1:p, k in 1:p]
    model = try
        DskitCopulas.copula_model(geometry.cells, dispersion; df=family.df, cutoff=0,
                                  score_pairs=template.options.score_pairs, epsilon=template.options.epsilon)
    catch err
        err isa ArgumentError || rethrow()
        refuse("bad_config", "settings.truth: $(err.msg)")
    end
    n = geometry.warmup + geometry.periods * geometry.period_length
    draws = DskitCopulas.sample_copula(Random.Xoshiro(seed), model, n)
    return [(origin=a, coordinate=geometry.cells[j], known_at=a + geometry.horizon, pit=draws[j, a])
            for a in 1:n for j in 1:p]
end

"""
    run_task(::CopulaStudy, config, launch)

Settings (default deny): `seed`, `geometry` {cells, periods, period_length, warmup, horizon},
`truth` {family, rho} and `candidates` (as for `copula_terms`). Reads no record. Block b's
origins are `warmup + (b - 1) period_length + 1` to `warmup + b period_length`; each block is
refit at its first origin and scored through its last origin (cutoff last origin + `max(horizon, 1)`), and the first block's
fit is also held fixed and scored over every block. Writes the refit terms (`copula_study_terms`,
no dates) and `study.json`; returns the refit share per candidate (`refit_share`).
"""
function run_task(::CopulaStudy, config::RunConfig, launch)
    settings = owned_section(config, "settings", COPULA_STUDY_KEYS)
    owned_section(config, "boundary", BOUNDARY_KEYS)
    seed = int_at("settings.seed", settings["seed"], 0)
    geometry = geometry_from(settings["geometry"])
    candidates = candidates_from(settings["candidates"], geometry.cells)
    records = study_panel(seed, geometry, settings["truth"], first(candidates))
    starts = [geometry.warmup + (b - 1) * geometry.period_length + 1 for b in 1:geometry.periods]
    block_of(a) = (a - geometry.warmup - 1) ÷ geometry.period_length + 1
    # An origin is scored only below the cutoff, so a horizon of 0 still needs the cutoff one past the last origin.
    score_at(b) = starts[b] + geometry.period_length - 1 + max(geometry.horizon, 1)
    block_sums(rows) = [sum((t.full for t in rows if block_of(t.origin) == b); init=0.0) for b in 1:geometry.periods]
    terms, shares, blocks = NamedTuple[], Dict{String,Any}(), Dict{String,Any}()
    for candidate in candidates
        fit_at(b) = copula_call(b, candidate) do
            DskitCopulas.fit_copula(records, starts[b], geometry.cells; family=candidate.family, candidate.options...)
        end
        refit = Float64[]
        for b in 1:geometry.periods
            scored = copula_call(b, candidate) do
                DskitCopulas.score_copula(fit_at(b).model, records, score_at(b); origin_terms=true)
            end
            append!(terms, terms_rows(b, candidate, scored))
            push!(refit, block_sums(scored.origin_terms)[b])
        end
        frozen_scored = copula_call(1, candidate) do
            DskitCopulas.score_copula(fit_at(1).model, records, score_at(geometry.periods); origin_terms=true)
        end
        frozen = block_sums(frozen_scored.origin_terms)
        shares[candidate.id] = refit_share(refit, frozen)
        blocks[candidate.id] = Dict{String,Any}("refit" => refit, "frozen" => frozen)
    end
    root = output_root(config)
    read_bound = setting(config, "boundary", "read_bound")
    sha = write_table(root, STUDY_TABLE, terms_columns(terms, nothing),
                      Dict{String,Any}("seed" => seed, "read_bound" => read_bound, "cells" => geometry.cells))
    study_sha = write_json_atomic(joinpath(root, "study.json"),
                                  Dict{String,Any}("refit_share" => shares, "block_sums" => blocks, "seed" => seed))
    return Dict{String,Any}("refit_share" => shares, "terms_sha256" => sha, "study_sha256" => study_sha,
                            "rows" => length(terms))
end
