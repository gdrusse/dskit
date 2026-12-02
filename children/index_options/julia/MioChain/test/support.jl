# Test support: a synthetic fixture of the child's declared tables (case 7 of ADR-0334 with the
# held (2, B) row of case 7b and two forecasts of the solve origin), written as Arrow files with
# manifests on the synthetic calendar, and a copy of the committed synthetic run config over it.
# The dates are labels on synthetic numbers. Nothing here reads a data file.

using DskitChain.DskitJuMP.Arrow: Arrow

const DC = DskitChain
const CHILD = normpath(joinpath(@__DIR__, "..", "..", ".."))
const SYNTHETIC_CONFIG = joinpath(CHILD, "configs", "mio-chain-run-synthetic.json")
const TEMPLATE_CONFIG = joinpath(CHILD, "configs", "mio-chain-run-template.json")
const DECLARATION = joinpath(CHILD, "configs", "mio-chain.json")

"""The committed synthetic run config, parsed."""
synthetic_doc() = DskitJuMP.parse_json(read(SYNTHETIC_CONFIG, String))

"""The declared calibration thresholds of the synthetic config (the 11 levels)."""
const THRESHOLDS = Float64.(synthetic_doc()["settings"]["thresholds"])
const ZETA = Float64(synthetic_doc()["settings"]["zeta"])
const ROSTER = String.(synthetic_doc()["chain"]["cells"])
const READ_BOUND = synthetic_doc()["boundary"]["read_bound"]
const SEAL = "2024-01-01"
const NAMES = (counters=:M, hits=:A, map=:Gamma, pending=:pending, record=:H, horizon=:hmax)

"""The run settings by the declared ids the generated references name (zeta, theta)."""
const CONFORMANCE_SETTINGS = (zeta=ZETA, theta=THRESHOLDS)

"""The synthetic calendar: sessions 1 to 8, from the config's calendar start."""
const CAL = Date.(["2019-12-26", "2019-12-27", "2019-12-30", "2019-12-31",
                   "2020-01-02", "2020-01-03", "2020-01-06", "2020-01-07"])

"""The solve session of the fixture: the synthetic config's first solve."""
const SOLVE_AT = synthetic_doc()["chain"]["solve_offset"]

"""A forecast of one normal component: (origin, cell, level, scale, centre, width, reason)."""
forecast(origin, cell, level, scale, centre, width; reason="issued") = (; origin, cell, level, scale, centre, width, reason)

"""Case 7's four forecasts of cell 1, the held (2, B) row of case 7b and two forecasts of the solve origin."""
const FORECASTS = [forecast(1, 1, 100, 0.10, 0, 1), forecast(2, 1, 110, 0.20, 0.5, 2),
                   forecast(3, 1, 120, 0.10, -0.5, 1), forecast(4, 1, 130, 0.05, 0, 0.5),
                   forecast(2, 2, 0, 0, 0, 0; reason="no_inputs"),
                   forecast(SOLVE_AT, 1, 100, 0.10, 0, 1), forecast(SOLVE_AT, 2, 100, 0.10, 0, 1)]

"""Case 7's outcomes (origin => expiry price) and the held row's outcome; d* is three sessions after the origin."""
const OUTCOMES = [(1, 1, 91.9282), (2, 1, 109.8528), (3, 1, 112.7221), (4, 1, 131.7155), (2, 2, 50.0)]
const LAG = 3

"""The two quotes of the solve session: a call on cell 1 and a put on cell 2."""
const QUOTES = [(cell=1, kind="call", strike=95.0, bid=1.90, ask=2.00, bid_size=3, ask_size=4, multiplier=100.0),
                (cell=2, kind="put", strike=95.0, bid=0.40, ask=0.50, bid_size=5, ask_size=6, multiplier=100.0)]

"""The boundary spec of the child's chain by id."""
spec(id) = DC.boundary_spec(MioChain.CHAIN, id)

"""Write `stem.arrow` (the table of `columns`) and its manifest `stem.json` under `dir`; returns the manifest path."""
function write_table(dir, stem, id, columns)
    io = IOBuffer()
    Arrow.write(io, columns; file=true)
    data = take!(io)
    write(joinpath(dir, "$(stem).arrow"), data)
    dates = [d for f in spec(id).bounded_date_fields for d in getproperty(columns, f)]
    manifest = Dict{String,Any}("table" => String(id), "file" => "$(stem).arrow",
                                "sha256" => bytes2hex(DC.SHA.sha256(data)), "rows" => length(first(columns)),
                                "date_range" => Dict("min" => string(minimum(dates)), "max" => string(maximum(dates))),
                                "seal" => SEAL, "read_bound" => READ_BOUND, "cells" => ROSTER)
    path = joinpath(dir, "$(stem).json")
    write(path, DskitJuMP.JSON.json(manifest))
    return path
end

"""The forecast columns of `rows`: the declared fields, the expiry four calendar days after the origin."""
function forecast_columns(rows)
    issued(r) = r.reason == "issued"
    expiry = Date[CAL[r.origin] + Day(4) for r in rows]
    return (origin=Int64[r.origin for r in rows], origin_date=Date[CAL[r.origin] for r in rows],
            cell=Int64[r.cell for r in rows], expiry=expiry, settle_date=expiry,
            calendar_days=Int64[4 for r in rows], sessions_to_expiry=Int64[LAG - 1 for r in rows],
            reason=String[r.reason for r in rows],
            weights=Vector{Float64}[issued(r) ? [1.0] : Float64[] for r in rows],
            centres=Vector{Float64}[issued(r) ? [Float64(r.centre)] : Float64[] for r in rows],
            widths=Vector{Float64}[issued(r) ? [Float64(r.width)] : Float64[] for r in rows],
            level=Float64[r.level for r in rows], scale=Float64[r.scale for r in rows])
end

"""The settlement columns of (origin, cell, outcome): settled one session before d* = origin + LAG."""
settlement_columns(rows) = (
    origin=Int64[r[1] for r in rows], cell=Int64[r[2] for r in rows], outcome=Float64[r[3] for r in rows],
    settle_session=Int64[r[1] + LAG - 1 for r in rows], settle_date=Date[CAL[r[1] + LAG - 1] for r in rows],
    known_session=Int64[r[1] + LAG for r in rows], known_date=Date[CAL[r[1] + LAG] for r in rows])

"""The session columns of `sessions`; the quarter flag is true at the first session of each quarter."""
session_columns(sessions) = (session=Int64.(collect(sessions)), session_date=CAL[collect(sessions)],
                             quarter=Bool[s == first(sessions) || quarterofyear(CAL[s]) != quarterofyear(CAL[s - 1])
                                          for s in sessions])

"""The quote columns of the solve session (none in a quarter without it)."""
quote_columns(rows, session) = (
    session=Int64[session for _ in rows], session_date=Date[CAL[session] for _ in rows],
    cell=Int64[q.cell for q in rows], kind=String[q.kind for q in rows], strike=Float64[q.strike for q in rows],
    bid=Float64[q.bid for q in rows], ask=Float64[q.ask for q in rows], bid_size=Int64[q.bid_size for q in rows],
    ask_size=Int64[q.ask_size for q in rows], multiplier=Float64[q.multiplier for q in rows])

"""
    fixture_files(dir)

The fixture in two quarter files (2019Q4: sessions 1 to 4; 2020Q1: sessions 5 to 8): forecasts
by origin quarter, settlements by d* quarter, the quotes in the quarter of the solve. Returns
name => manifest path.
"""
function fixture_files(dir)
    files = Dict{String,String}()
    for (q, keep) in (("2019q4", s -> s <= 4), ("2020q1", s -> s > 4))
        files["forecasts_$q"] = write_table(dir, "forecasts_$q", :forecasts, forecast_columns(filter(r -> keep(r.origin), FORECASTS)))
        files["settlements_$q"] = write_table(dir, "settlements_$q", :settlements,
                                              settlement_columns(filter(r -> keep(r[1] + LAG), OUTCOMES)))
        files["sessions_$q"] = write_table(dir, "sessions_$q", :sessions, session_columns(filter(keep, 1:8)))
        keep(SOLVE_AT) && (files["quotes_$q"] = write_table(dir, "quotes_$q", :quotes, quote_columns(QUOTES, SOLVE_AT)))
    end
    return files
end

"""A file reference {path, sha256} of `path`."""
file_ref(path) = Dict{String,Any}("path" => path, "sha256" => DC.file_sha256(path))

"""
    fixture_config(dir; hash)

The committed synthetic config over the fixture under `dir`: its files listed under
`boundary.files`, the output root `dir/out`, the declaration by absolute path, and the launch
receipt of `hash`. Returns the config path.
"""
function fixture_config(dir; hash="a"^64)
    doc = synthetic_doc()
    out = joinpath(dir, "out")
    mkpath(out)
    doc["boundary"]["files"] = Dict{String,Any}(k => file_ref(v) for (k, v) in fixture_files(dir))
    doc["outputs"]["root"] = out
    doc["declaration"]["path"] = DECLARATION
    path = joinpath(dir, "run.json")
    write(path, DskitJuMP.JSON.json(doc))
    write(joinpath(out, DC.LAUNCH_RECEIPT), DskitJuMP.JSON.json(Dict("hash" => hash, "read_bound" => READ_BOUND, "seal" => SEAL)))
    return path
end

"""
    fixture_run(; stepper, solve)

The fixture through the file layer (the chain task's readers, `check_chain`, `Ticks`) and
`run_chain` with a `ConformanceTrace`, through the kernel seam `stepper`. `solve = false` builds
the ticks without the solve session. Returns `(; receipt, state, trace, ticks, settings)`.
"""
function fixture_run(; stepper=DC.step!, solve=true)
    config = DC.RunConfig(fixture_config(mktempdir()))
    section = DC.setting(config, "chain")
    tables, names = DC.role_tables(section["tables"]), DC.state_names(section["names"])
    boundary = DC.read_tables(MioChain.CHAIN, config, tables; read_bound=Date(READ_BOUND), cells=ROSTER)
    sizes = DC.run_sizes(section["sets"], ROSTER, THRESHOLDS, boundary.forecasts)
    DC.check_chain(MioChain.CHAIN, tables, names, sizes)
    every, offset = solve ? (section["solve_every"], section["solve_offset"]) : (nothing, nothing)
    ticks = DC.Ticks(boundary; periods=DC.chain_periods(MioChain.CHAIN), cells=length(ROSTER),
                     solve_every=every, solve_offset=offset)
    settings = merge((zeta=ZETA, thresholds=THRESHOLDS, names), DC.solve_settings(config, ROSTER))
    state = MioChain.initial_state(merge(MioChain.CHAIN.sizes, sizes))
    trace = ConformanceTrace()
    receipt = run_chain(MioChain.CHAIN, state, ticks; settings, stepper,
                        dispositions=spec(tables.forecasts).dispositions[:reason], DC.callbacks(trace)...)
    return (; receipt, state, trace, ticks, settings)
end

"""
    run_main(path; receipt)

`MioChain.main` on the config at `path` (launch hash "a"^64): returns (exit code, stderr text).
"""
function run_main(path)
    err = tempname()
    code = open(err, "w") do io
        redirect_stderr(() -> MioChain.main([path, "a"^64]), io)
    end
    return code, read(err, String)
end

# --- mutants (begin): a generic function of its own that falls through to the real kernels; it
# adds no method to DskitChain's step function, so it cannot replace a real kernel.

module CountTwice
using DskitChain
"""Every step but the count runs its real kernel."""
kernel(v, view, tick, env) = DskitChain.step!(v, view, tick, env)
"""The count, then one more for every settled cell: each settlement counts twice."""
function kernel(::Val{:count}, view, tick, env)
    DskitChain.count!(view, tick, env)
    counters = DskitChain.writable(view, env.settings.names.counters)
    for row in env.scratch.settled
        counters.values[row.cell] += 1
    end
    return nothing
end
end

# --- mutants (end)
