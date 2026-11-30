"""The volatility-correction zoo's stage evaluator (ADR-0335 Stage 0): stored forecasts through the one scorer.

Synthetic only: every panel, forecast file, grid source, regime file and listed-strike archive is written here
in ``tmp_path``; no real evidence is read. Expected values are restated here (the centre-neutral formula, the
convex pool), never read back from the module under test. Each test proves one contract: authority before any
open, footer refusal before any decode, bounds IN the read call, the roster join, the curves, the reference
inventory, the frozen roster, atomic publication and the restatement stop.
"""

import builtins
import copy
import hashlib
import json
import os
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pd = pytest.importorskip("pandas")
pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")
from scipy.stats import norm  # noqa: E402

from dskit.pipeline.base import value_hash  # noqa: E402

import index_options.volatility_zoo_scores as vzs  # noqa: E402
from index_options.volatility_zoo_scores import ScoreDocument, ZooScoreRefusal, ZooStageScores  # noqa: E402

CONFIGS = Path(__file__).resolve().parents[1] / "configs" / "volatility-correction-zoo"
KNOTS = [-3.0, -2.5, -2.0, -1.5, -1.0, -0.5, 0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0]
LABELS = ["zm3", "zm2.5", "zm2", "zm1.5", "zm1", "zm0.5", "zp0", "zp0.5", "zp1", "zp1.5", "zp2", "zp2.5", "zp3"]
GRID = {"z_grid": KNOTS, "score_weights": [0.25, 1, 1, 1, 1, 1, 0.25, 1, 1, 1, 1, 1, 0.25], "tail": 4.0,
        "levels": 199, "batch_rows": 4096}
SYMBOLS = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF"]
STRAY = "ZZZ"  # in the panel and the forecast files, never in the document's list
YEARS = ["2020", "2021", "2022", "2023"]
SCORED_DATES = [f"{y}-{m}-{d}" for y in YEARS for m in ("02", "08") for d in ("10", "11")]
WARMUP_DATES = ["2019-10-14", "2019-10-15"]
UNSETTLED_DATE = "2023-12-28"  # expiry 2024-01-04: quoted inside the window, settles past the bound
POISON = 1.0e9
FORECASTERS = ("model", "market", "baseline", "pooled")
REGIMES = {"S2020": ["2020-01-01", "2020-12-31"], "S2021": ["2021-01-01", "2021-12-31"],
           "S2022": ["2022-01-01", "2022-12-31"], "S2023": ["2023-01-01", "2023-12-31"]}
SHIFT = {"fl21": 0.10, "wide": -0.05}
SCALE = {"fl21": 1.0, "wide": 0.9, "market": 1.0, "baseline": 1.2, "pooled": 1.1}


def plus_days(day, n):
    import datetime

    return (datetime.date.fromisoformat(day) + datetime.timedelta(days=n)).isoformat()


def compact_hash(names):
    """Restated: the ADR's name-list hash, sha256 of the sorted compact JSON list."""
    return hashlib.sha256(json.dumps(sorted(names), separators=(",", ":")).encode()).hexdigest()


def identities(include_unsettled=True, include_stray=True):
    rows = []
    symbols = SYMBOLS + ([STRAY] if include_stray else [])
    for fold, day in [(1, d) for d in WARMUP_DATES] + [(YEARS.index(d[:4]) + 2, d) for d in SCORED_DATES]:
        for s in symbols:
            rows.append((s, day, plus_days(day, 7), fold))
    if include_unsettled:
        rows += [(s, UNSETTLED_DATE, plus_days(UNSETTLED_DATE, 7), 5) for s in symbols]
    return rows


def write_panel(root, drop=(), ineligible=()):
    rows = [r for r in identities() if (r[0], r[1]) not in drop]
    frame = pd.DataFrame({"symbol": [r[0] for r in rows], "quote_date": [r[1] for r in rows],
                          "expiry": [r[2] for r in rows], "settlement_date": [r[2] for r in rows],
                          "sessions_to_expiry": [5] * len(rows),
                          "rn_proxy_eligible": [0 if (r[0], r[1]) in ineligible else 1 for r in rows],
                          "terminal_return": [POISON] * len(rows)})
    path = root / "panel" / "frame.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path, index=False)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    (root / "panel" / "frame.sha256").write_text(digest + "\n")
    return path, digest


def curve(knots, shift, scale):
    return norm.cdf((np.asarray(knots)[None, :] - shift) / scale)


def write_rows(root, name, ineligible=(), extra_quote=None, nan=None, row_group_size=40):
    """One candidate's rows file with the StrikeRegionScores schema (four forecasters, val and fit bands)."""
    nan = nan or {}
    rng = np.random.default_rng(0)  # one outcome per row, the same in every candidate's file
    ids = identities()
    if extra_quote:
        ids = ids + [("AAA", extra_quote, plus_days(extra_quote, 7), 5)]
    records = []
    for s, day, expiry, fold in ids:
        unsettled = day == UNSETTLED_DATE or extra_quote == day
        records.append({"arm": "context_chain", "candidate": name, "fold": fold, "band": "val", "symbol": s,
                        "quote_date": day, "expiry": expiry, "settlement_date": expiry,
                        "actual_calendar_dte": 7, "y": POISON if unsettled else float(rng.normal(0, 1.0)),
                        "market_eligible": (s, day) not in ineligible, "spot": 100.0, "reference_scale": 0.05})
    for s in SYMBOLS:  # fit-band rows: never read
        records.append({"arm": "context_chain", "candidate": name, "fold": 2, "band": "fit", "symbol": s,
                        "quote_date": "2020-02-10", "expiry": "2020-02-17", "settlement_date": "2020-02-17",
                        "actual_calendar_dte": 7, "y": POISON, "market_eligible": True, "spot": 100.0,
                        "reference_scale": 0.05})
    frame = pd.DataFrame(records).sort_values(["quote_date", "symbol", "band"]).reset_index(drop=True)
    for who in FORECASTERS:
        shift = SHIFT[name] if who == "model" else 0.0
        scale = SCALE[name] if who == "model" else SCALE[who]
        values = curve(KNOTS, shift, scale).repeat(len(frame), axis=0)
        for year, forecaster in nan.items():
            if forecaster == who:
                values[frame["quote_date"].str[:4].to_numpy() == year] = np.nan
        for j, label in enumerate(LABELS):
            frame[f"{who}_cdf_{label}"] = values[:, j]
    frame["market_neutral_cdf_zp0"] = POISON  # a decoy: the neutral market is derived, never read
    path = root / "scores" / name / "rows.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pandas(frame, preserve_index=False), path, row_group_size=row_group_size)
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


ZOO_GATES = [
    {"name": "G1", "conditions": [{"metric": "W_lower_gain", "reference": "market_neutral", "at_least": 0.0}]},
    {"name": "G2", "conditions": [{"metric": "B_brier_mean", "at_most_reference": "market_neutral"}]},
    {"name": "G3", "conditions": [{"metric": "T_below_0.05", "between": [0.035, 0.065]},
                                  {"metric": "T_below_0.01", "between": [0.005, 0.02]},
                                  {"metric": "T_above_0.95", "between": [0.035, 0.065]}]},
    {"name": "G4", "conditions": [{"metric": "C_coverage_0.5", "between": [0.47, 0.53]},
                                  {"metric": "C_coverage_0.8", "between": [0.77, 0.83]}]},
    {"name": "G5", "conditions": [{"metric": "V1", "between": [0.85, 1.2]}]},
]


def parts(path, digest):
    out = [{"label": "2019Q4", "role": "warmup", "fold": 1, "path": str(path), "sha256": digest}]
    out += [{"label": y, "role": "scored", "fold": i + 2, "path": str(path), "sha256": digest}
            for i, y in enumerate(YEARS)]
    return out


def rows_source(path, digest, name):
    return {"kind": "rows", "prefix": "model_cdf_", "filters": {"arm": "context_chain", "candidate": name},
            "parts": parts(path, digest)}


def build(tmp_path, panel_drop=(), panel_ineligible=(), rows_ineligible=(), extra_quote=None, nan=None):
    """Write the synthetic world and return its score document."""
    root = tmp_path / "evidence"
    panel, panel_sha = write_panel(root, panel_drop, panel_ineligible)
    files = {n: write_rows(root, n, rows_ineligible, extra_quote if n == "fl21" else None,
                           (nan or {}) if n == "fl21" else None) for n in ("fl21", "wide")}
    configs = root / "configs"
    configs.mkdir(parents=True, exist_ok=True)
    (configs / "run.json").write_text(json.dumps({"grid": GRID}))
    (configs / "regimes.json").write_text(json.dumps({"pipeline": {"scores": {"params": {"sub_periods": REGIMES}}}}))
    return {
        "schema": vzs.DOCUMENT_SCHEMA,
        "name": "synthetic-stage0",
        "notes": "synthetic",
        "diagnostic_only": False,
        "authority": {"allow_roots": [str(tmp_path)], "deny_fragments": ["sealed"],
                      "deny_patterns": ["(?<![0-9])202[4-9]Q[1-4]"]},
        "grid": {"source": {"path": str(configs / "run.json"), "block": "grid"}, "value_hash": value_hash(GRID),
                 "block": copy.deepcopy(GRID), "labels": list(LABELS)},
        "publication": {"centre": 0.0, "probability": 0.5, "raw_suffix": "__raw"},
        "roster": {"panel": {"path": str(panel), "sha256": panel_sha, "sha256_file": str(root / "panel" / "frame.sha256")},
                   "symbols": list(SYMBOLS), "symbols_sha256": compact_hash(SYMBOLS),
                   "quote_end_before": "2024-01-01", "settlement_end_before": "2024-01-01",
                   "columns": {"symbol": "symbol", "quote_date": "quote_date", "expiry": "expiry",
                               "settlement_date": "settlement_date", "horizon": "sessions_to_expiry",
                               "eligible": "rn_proxy_eligible"},
                   "min_share_of_base_rows": 0.5, "min_roster_share": 0.5},
        "rows": {"columns": {"symbol": "symbol", "quote_date": "quote_date", "expiry": "expiry",
                             "settlement_date": "settlement_date", "fold": "fold", "band": "band",
                             "outcome": "y", "market_eligible": "market_eligible"},
                 "band_value": "val", "outcome_tolerance": 1e-12, "cdf_bound_tolerance": 1e-6},
        "units": {"unit_table": [{"name": y, "first": f"{y}-01-01", "last": f"{y}-12-31"} for y in YEARS],
                  "regime_table": [{"name": k, "first": v[0], "last": v[1]} for k, v in REGIMES.items()],
                  "regime_pin": {"path": str(configs / "regimes.json"),
                                 "pointer": ["pipeline", "scores", "params", "sub_periods"],
                                 "value_hash": value_hash(REGIMES)}},
        "candidates": [
            {"name": "fl21", "identifier": 1, "inputs": 21, "source": rows_source(*files["fl21"], "fl21")},
            {"name": "wide", "identifier": 2, "inputs": 72, "source": rows_source(*files["wide"], "wide")},
            {"name": "fl21_pool50", "identifier": 3, "inputs": 21,
             "source": {"kind": "pool", "of": "fl21", "market_weight": 0.5}},
            {"name": "market_only", "identifier": 4, "inputs": 0, "source": {"kind": "market_only"}},
        ],
        "references": {"source": "fl21", "compare_across_candidates": True,
                       "required": {"market_neutral": {"neutral_of": "market"}, "market": {"prefix": "market_cdf_"},
                                    "baseline": {"prefix": "baseline_cdf_"}},
                       "optional": {"pooled_baseline": {"prefix": "pooled_cdf_"},
                                    "recalibrated_market": {"absent": "not built for this synthetic set"}}},
        "contexts": {"source": "absent", "reason": "no listed-strike archive in this synthetic set"},
        "metrics": {"market_reference": "market", "tail_levels": {"lower": [0.01, 0.05], "upper": [0.95]},
                    "mass_beyond": 3.0, "coverage_levels": [0.5, 0.8], "pit_bins": 10, "level": 0.95,
                    "max_condition_number": 1e10,
                    "bootstrap": {"replicates": 40, "level": 0.95, "seed": 11, "min_finite_share": 0.9},
                    "strata": ["unit"]},
        "gates": copy.deepcopy(ZOO_GATES),
        "skill_gate": {"score": "D_crps", "references": ["market_neutral", "market", "baseline"], "min_units": 3},
        "eligibility_gate": {"score": "P", "references": ["market_neutral", "market", "baseline", "pooled_baseline",
                                                          "recalibrated_market"],
                             "min_units": 3, "min_regimes": 3, "reading": "joint"},
        "primary": {"metric": "P_gain", "reference": "market_neutral"},
        "selection": {"rule": "one_standard_error", "min_eligible": 1},
        "null": {"draws": 40, "seed": 11},
        "restatement": {"control": "fl21", "stop_on_cross": True,
                        "items": [{"metric": "V1", "quoted": None, "gate": "G5"},
                                  {"metric": "T_below_0.01", "quoted": None, "gate": "G3"},
                                  {"metric": "T_mass_below_-3", "quoted": None, "gate": None}]},
        "disclosures": ["2020 to 2023 is a selection sample, not a test.", "Not an MIO handoff."],
        "input_hashing": {"forecast_files": "full", "panel": "pinned"},
        "output": {"root": str(tmp_path / "out" / "stage0")},
    }


def run(document):
    return ZooStageScores(document).run()


def output(document, name):
    path = Path(document["output"]["root"]) / name
    return json.loads(path.read_text()) if name.endswith(".json") else pd.read_parquet(path)


class Spy:
    """Record every DateBoundedParquet construction and read call (columns, bounds, extra predicate)."""

    def __init__(self, monkeypatch):
        import dskit.pipeline.libs.parquet as parquet

        self.calls = []
        real = parquet.DateBoundedParquet
        spy = self

        class Recording(real):
            def batches(self, where=None, batch_size=65536, order_by=None):
                spy.calls.append({"path": str(self.path), "columns": list(self.columns),
                                  "bounds": copy.deepcopy(self.bounds), "where": None if where is None else str(where)})
                return super().batches(where=where, batch_size=batch_size, order_by=order_by)

            def read(self):
                spy.calls.append({"path": str(self.path), "columns": list(self.columns),
                                  "bounds": copy.deepcopy(self.bounds), "where": None})
                return super().read()

        monkeypatch.setattr(parquet, "DateBoundedParquet", Recording)


# ------------------------------------------------------------------------------------------- authority


def test_a_denied_path_refuses_before_any_file_is_opened(tmp_path, monkeypatch):
    document = build(tmp_path)
    sealed = tmp_path / "evidence" / "sealed" / "rows.parquet"
    document["candidates"][1]["source"]["parts"][2]["path"] = str(sealed)

    def never(*args, **kwargs):
        raise AssertionError(f"a file was opened before the authority check: {args[:1]}")

    import pyarrow.dataset as ds

    monkeypatch.setattr(builtins, "open", never)
    monkeypatch.setattr(pq, "ParquetFile", never)
    monkeypatch.setattr(ds, "dataset", never)
    with pytest.raises(ZooScoreRefusal, match="denied"):
        ZooStageScores(document).plan()
    with pytest.raises(ZooScoreRefusal, match="denied"):
        ZooStageScores(document).run()


def test_a_path_outside_every_allowed_root_refuses(tmp_path):
    document = build(tmp_path)
    document["roster"]["panel"]["path"] = "/elsewhere/frame.parquet"
    with pytest.raises(ZooScoreRefusal, match="allowed root"):
        ZooStageScores(document).plan()
    quarter = build(tmp_path)
    quarter["candidates"][0]["source"]["parts"][1]["path"] = str(tmp_path / "scores" / "2024Q1" / "rows.parquet")
    with pytest.raises(ZooScoreRefusal, match="denied"):
        ZooStageScores(quarter).plan()


# ------------------------------------------------------------------------------------------- bounded reads


def test_footer_max_on_or_after_the_bound_refuses_without_decoding(tmp_path, monkeypatch):
    document = build(tmp_path, extra_quote="2024-01-02")
    spy = Spy(monkeypatch)
    with pytest.raises(ZooScoreRefusal, match="footer"):
        run(document)
    assert spy.calls == []  # no bounded reader was even built: nothing decoded
    assert not Path(document["output"]["root"]).exists()


def test_bounded_read_carries_both_clocks_and_poison_rows_never_score(tmp_path, monkeypatch):
    document = build(tmp_path)
    meta = pq.ParquetFile(document["candidates"][0]["source"]["parts"][0]["path"]).metadata
    column = [meta.schema.column(i).name for i in range(meta.num_columns)].index("settlement_date")
    spans = [meta.row_group(g).column(column).statistics for g in range(meta.num_row_groups)]
    assert any(s.min < "2024-01-01" <= s.max for s in spans)  # one row group straddles the settlement bound
    spy = Spy(monkeypatch)
    summary = run(document)
    assert summary["status"] in ("selected", "stopped_for_owner")
    forecast = [c for c in spy.calls if c["path"].endswith("rows.parquet") and "y" in c["columns"]]
    assert forecast, "the forecast rows were not read through DateBoundedParquet"
    for call in forecast:
        assert call["bounds"]["quote_date"]["end_before"] == "2024-01-01"
        assert call["bounds"]["settlement_date"]["end_before"] == "2024-01-01"
        assert "band" in call["where"] and "fold" in call["where"]
    panel = [c for c in spy.calls if c["path"].endswith("frame.parquet")]
    assert panel and all(c["bounds"]["settlement_date"]["end_before"] == "2024-01-01" for c in panel)
    assert all("terminal_return" not in c["columns"] for c in panel)  # never an outcome from the panel
    rows = output(document, "rows.parquet")
    assert UNSETTLED_DATE not in set(rows["quote_date"])
    p = rows["fl21.P"].dropna()
    assert len(p) and p.max() < 100  # a poison y of 1e9 would give a score of order 1e9


def test_unsettled_in_window_is_a_difference_of_two_counts_and_never_scored(tmp_path, monkeypatch):
    document = build(tmp_path)
    spy = Spy(monkeypatch)
    run(document)
    census = output(document, "census.json")
    part = census["candidates"]["fl21"]["parts"]["2023"]
    assert part["unsettled_in_window"] == len(SYMBOLS)
    counts = [c for c in spy.calls if c["columns"] == ["quote_date"] and c["path"].endswith("rows.parquet")]
    assert counts and all("y" not in c["columns"] for c in counts)  # count-only reads decode no outcome
    assert any("settlement_date" not in c["bounds"] for c in counts)
    assert any("settlement_date" in c["bounds"] for c in counts)
    roster = output(document, "roster-keys.parquet")
    assert UNSETTLED_DATE not in set(roster["quote_date"])


def test_symbol_filter_is_in_the_read_call(tmp_path, monkeypatch):
    document = build(tmp_path)
    spy = Spy(monkeypatch)
    run(document)
    for call in spy.calls:
        assert call["where"] is not None and "is_in" in call["where"] and STRAY not in call["where"]
    census = output(document, "census.json")
    assert census["candidates"]["fl21"]["parts"]["2020"]["rows_read"] == 4 * len(SYMBOLS)
    assert STRAY not in set(output(document, "roster-keys.parquet")["symbol"])


def test_a_forecast_row_absent_from_the_roster_refuses_the_whole_set(tmp_path):
    document = build(tmp_path, panel_drop={("BBB", "2021-08-10")})
    with pytest.raises(ZooScoreRefusal, match="absent from the roster"):
        run(document)
    assert not Path(document["output"]["root"]).exists()


def test_ineligible_validation_rows_are_counted_and_excluded(tmp_path):
    key = ("CCC", "2022-02-10")
    document = build(tmp_path, panel_ineligible={key}, rows_ineligible={key})
    run(document)
    census = output(document, "census.json")
    assert census["candidates"]["fl21"]["parts"]["2022"]["ineligible_excluded"] == 1
    roster = output(document, "roster-keys.parquet")
    assert not ((roster["symbol"] == key[0]) & (roster["quote_date"] == key[1])).any()


def test_disagreeing_eligibility_between_forecast_and_panel_refuses(tmp_path):
    document = build(tmp_path, panel_ineligible={("CCC", "2022-02-10")})
    with pytest.raises(ZooScoreRefusal, match="eligib"):
        run(document)


# ------------------------------------------------------------------------------------------- curves


def restated_neutral(cdf, centre_index, q):
    p = cdf[:, centre_index:centre_index + 1]
    below = q * cdf / p
    above = q + (1 - q) * (cdf - p) / (1 - p)
    out = np.where(np.arange(cdf.shape[1])[None, :] < centre_index, below, above)
    return out


def test_published_curve_is_one_half_at_the_centre_and_keeps_both_sides():
    cdf = curve(KNOTS, 0.3, 1.1).repeat(3, axis=0) * np.array([[1.0], [0.98], [0.99]])
    published = vzs.CurveBuilder.published(KNOTS, cdf, 0.0, 0.5)
    assert np.allclose(published[:, KNOTS.index(0.0)], 0.5, atol=0, rtol=0)
    assert np.allclose(published, restated_neutral(cdf, KNOTS.index(0.0), 0.5))
    nan = cdf.copy()
    nan[1] = np.nan
    mapped = vzs.CurveBuilder.published(KNOTS, nan, 0.0, 0.5)
    assert np.isnan(mapped[1]).all() and np.allclose(mapped[[0, 2]], published[[0, 2]])
    undefined = cdf.copy()
    undefined[0, : KNOTS.index(0.0) + 1] = 0.0
    with pytest.raises(ZooScoreRefusal, match="undefined"):
        vzs.CurveBuilder.published(KNOTS, undefined, 0.0, 0.5)


def test_raw_and_published_candidates_are_both_scored(tmp_path):
    document = build(tmp_path)
    run(document)
    table = pd.DataFrame(output(document, "metric-table.json"))
    raw = pd.DataFrame(output(document, "raw-metric-table.json"))
    assert {"fl21", "wide", "fl21_pool50", "market_only"} <= set(table["curve"].dropna())
    assert {"fl21__raw", "wide__raw"} <= set(raw["curve"].dropna())
    assert not {"fl21__raw", "wide__raw"} & set(table["curve"].dropna())  # raw curves are never ranked
    p = lambda t, c: float(t[(t.metric == "P_mean") & (t.curve == c) & (t.stratum == "all")]["value"].iloc[0])  # noqa: E731
    assert p(table, "fl21") != p(raw, "fl21__raw")


def test_the_neutral_market_is_derived_never_read(tmp_path, monkeypatch):
    document = build(tmp_path)
    spy = Spy(monkeypatch)
    run(document)
    assert all(not c.startswith("market_neutral") for call in spy.calls for c in call["columns"])
    read = copy.deepcopy(document)
    read["references"]["required"]["market_neutral"] = {"prefix": "market_neutral_cdf_"}
    with pytest.raises(ZooScoreRefusal, match="derived"):
        ScoreDocument(read)


def test_the_pool_is_the_fixed_convex_combination_and_learns_nothing(monkeypatch):
    import dskit.pipeline.libs.predictive_cdf as predictive

    seen = []
    real = predictive.ConvexCurve

    class Recording(real):
        def __init__(self, left, right, weight):
            seen.append(weight)
            super().__init__(left, right, weight)

    monkeypatch.setattr(predictive, "ConvexCurve", Recording)
    left = vzs.CurveBuilder.published(KNOTS, curve(KNOTS, 0.2, 0.9).repeat(4, axis=0), 0.0, 0.5)
    right = vzs.CurveBuilder.published(KNOTS, curve(KNOTS, 0.0, 1.3).repeat(4, axis=0), 0.0, 0.5)
    pooled = vzs.CurveBuilder.pool(KNOTS, 4.0, left, right, 0.25)
    assert np.allclose(pooled, 0.75 * left + 0.25 * right, atol=1e-15, rtol=0)
    assert seen == [0.25]
    import inspect

    assert set(inspect.signature(vzs.CurveBuilder.pool).parameters) == {"knots", "tail", "left", "right",
                                                                        "market_weight"}  # no outcome in


# ------------------------------------------------------------------------------------------- inventory


def test_an_optional_reference_missing_in_one_unit_is_indeterminate(tmp_path):
    document = build(tmp_path, nan={"2021": "pooled"})
    run(document)
    roster = output(document, "roster.json")
    assert "2021" not in roster["inventory"]["available"]["pooled_baseline"]
    assert roster["inventory"]["available"]["recalibrated_market"] == []
    gates = output(document, "gates.json")
    indeterminate = gates["candidates"]["fl21"]["eligibility_gate"]["indeterminate"]
    assert set(indeterminate) == {"pooled_baseline", "recalibrated_market"}
    assert gates["candidates"]["fl21"]["eligibility_gate"]["status"] in ("pass", "fail")


def test_a_required_reference_missing_in_a_unit_makes_the_sign_gates_unavailable(tmp_path):
    document = build(tmp_path, nan={"2022": "baseline"})
    run(document)
    gates = output(document, "gates.json")
    record = gates["candidates"]["fl21"]
    assert record["skill_gate"]["status"] == "unavailable"
    assert record["eligibility_gate"]["status"] == "unavailable"
    assert record["eligible"] is False


def test_contexts_absent_says_g2_cannot_pass(tmp_path):
    document = build(tmp_path)
    run(document)
    gates = output(document, "gates.json")
    assert "G2 cannot pass" in gates["contexts"]["consequence"]
    g2 = [g for g in gates["candidates"]["fl21"]["gates"] if g["name"] == "G2"][0]
    assert g2["status"] == "unavailable"


def write_archive(root):
    """A legacy-directory chain archive (date, expiration, strike, bid, ask) per symbol and year."""
    for s in SYMBOLS:
        for year in ["2019"] + YEARS:
            days = [d for d in WARMUP_DATES + SCORED_DATES if d[:4] == year]
            records = [{"date": d, "expiration": plus_days(d, 7), "strike": 100.0 * float(np.exp(z * 0.05)),
                        "bid": 1.0, "ask": 1.1} for d in days for z in (-1.5, -0.5, 0.5, 1.5)]
            path = root / s.lower() / f"options_{year}.parquet"
            path.parent.mkdir(parents=True, exist_ok=True)
            pd.DataFrame(records, columns=["date", "expiration", "strike", "bid", "ask"]).to_parquet(path)


def test_archive_contexts_give_listed_brier_and_g2_is_judged(tmp_path):
    document = build(tmp_path)
    archive = tmp_path / "evidence" / "archive"
    write_archive(archive)
    document["contexts"] = {"source": "archive",
                            "listed_strikes": {"source": "archive", "archive_root": str(archive), "data_root": None,
                                               "min_valid_strikes": 2},
                            "columns": {"spot": "spot", "reference_scale": "reference_scale"}}
    run(document)
    table = pd.DataFrame(output(document, "metric-table.json"))
    assert ((table.metric == "B_brier_mean") & (table.curve == "fl21")).any()
    g2 = [g for g in output(document, "gates.json")["candidates"]["fl21"]["gates"] if g["name"] == "G2"][0]
    assert g2["status"] in ("pass", "fail")


# ------------------------------------------------------------------------------------------- roster and outputs


def test_the_frozen_roster_record_is_written_before_scoring_and_verified(tmp_path, monkeypatch):
    from dskit.pipeline.libs import cdf_metrics

    document = build(tmp_path)
    seen = {}
    real = cdf_metrics.StageEvaluation.evaluate

    def evaluate(self, roster, digest, *args, **kwargs):
        pending = [p for p in (tmp_path / "out").iterdir() if p.name.startswith("stage0.pending-")]
        assert len(pending) == 1
        record = json.loads((pending[0] / "roster.json").read_text())
        seen.update(digest=digest, recorded=record["roster"]["digest"], frozen=roster.digest)
        assert (pending[0] / "roster-keys.parquet").exists()
        assert not (pending[0] / "metric-table.json").exists()
        return real(self, roster, digest, *args, **kwargs)

    monkeypatch.setattr(cdf_metrics.StageEvaluation, "evaluate", evaluate)
    run(document)
    assert seen["digest"] == seen["recorded"] == seen["frozen"]
    board = pd.DataFrame(output(document, "leaderboard.json"))
    assert set(board["roster_digest"]) == {seen["recorded"]}


def test_a_roster_record_that_does_not_read_back_to_its_digest_refuses(tmp_path, monkeypatch):
    document = build(tmp_path)
    real = ZooStageScores._roster_record

    def tampered(self, roster):
        record = real(self, roster)
        record["roster"]["base_rows"] += 1
        return record

    monkeypatch.setattr(ZooStageScores, "_roster_record", tampered)
    with pytest.raises(ZooScoreRefusal, match="digest"):
        run(document)
    assert not Path(document["output"]["root"]).exists()


def test_a_grid_hash_mismatch_refuses(tmp_path):
    document = build(tmp_path)
    document["grid"]["value_hash"] = "0" * 64
    with pytest.raises(ZooScoreRefusal, match="value_hash"):
        ScoreDocument(document)
    drifted = build(tmp_path)
    source = Path(drifted["grid"]["source"]["path"])
    source.write_text(json.dumps({"grid": {**GRID, "tail": 5.0}}))
    with pytest.raises(ZooScoreRefusal, match="grid"):
        run(drifted)


def test_an_existing_non_empty_output_root_refuses(tmp_path):
    document = build(tmp_path)
    root = Path(document["output"]["root"])
    root.mkdir(parents=True)
    (root / "something").write_text("x")
    with pytest.raises(ZooScoreRefusal, match="output root"):
        run(document)


def test_a_failed_run_leaves_no_success_receipt(tmp_path, monkeypatch):
    from dskit.pipeline.libs import cdf_metrics

    document = build(tmp_path)

    def boom(self, *args, **kwargs):
        raise RuntimeError("scoring failed")

    monkeypatch.setattr(cdf_metrics.StageEvaluation, "evaluate", boom)
    with pytest.raises(RuntimeError, match="scoring failed"):
        run(document)
    assert not Path(document["output"]["root"]).exists()
    assert not list(tmp_path.rglob("receipt.json"))
    failures = list(tmp_path.rglob("failure.json"))
    assert len(failures) == 1 and "scoring failed" in failures[0].read_text()


def test_the_warmup_fold_is_scored_apart_and_never_ranked(tmp_path):
    document = build(tmp_path)
    run(document)
    roster = output(document, "roster-keys.parquet")
    assert not set(roster["quote_date"]) & set(WARMUP_DATES)
    warm = pd.DataFrame(output(document, "warmup-metric-table.json"))
    assert {"fl21", "wide"} <= set(warm["curve"].dropna())
    warm_rows = output(document, "warmup-rows.parquet")
    assert set(warm_rows["quote_date"]) == set(WARMUP_DATES)
    board = pd.DataFrame(output(document, "leaderboard.json"))
    assert sorted(board["candidate"]) == ["fl21", "fl21_pool50", "market_only", "wide"]
    assert output(document, "census.json")["warmup"]["label"].startswith("diagnostic")


def test_restating_the_control_across_a_gate_bound_stops_for_the_owner(tmp_path):
    document = build(tmp_path)
    document["gates"][4]["conditions"][0]["between"] = [0.0, 100.0]
    document["restatement"]["items"][0]["quoted"] = 500.0  # quoted outside G5, restated inside
    summary = run(document)
    assert summary["status"] == "stopped_for_owner"
    block = output(document, "restatement.json")
    v1 = [i for i in block["items"] if i["metric"] == "V1"][0]
    assert v1["inside_restated"] is True and v1["inside_quoted"] is False and v1["crossed"] is True
    assert "restatement" in output(document, "receipt.json")["status_reason"]
    calm = build(tmp_path / "calm")
    calm["restatement"]["stop_on_cross"] = False
    calm["gates"][4]["conditions"][0]["between"] = [0.0, 100.0]
    calm["restatement"]["items"][0]["quoted"] = 500.0
    assert run(calm)["status"] != "stopped_for_owner" or "restatement" not in \
        output(calm, "receipt.json")["status_reason"]


def test_check_accepts_a_good_output_and_rejects_a_tampered_one(tmp_path):
    document = build(tmp_path)
    run(document)
    root = document["output"]["root"]
    assert ZooStageScores.check(root)["status"] == "ok"
    assert vzs.main(["check", root]) == 0
    board = Path(root) / "leaderboard.csv"
    board.write_text(board.read_text() + "\n")
    result = ZooStageScores.check(root)
    assert result["status"] == "failed" and "leaderboard.csv" in json.dumps(result)
    assert vzs.main(["check", root]) == 3


def test_the_receipt_records_inputs_code_and_disclosures(tmp_path):
    document = build(tmp_path)
    run(document)
    receipt = output(document, "receipt.json")
    assert receipt["document_sha256"] == value_hash(document)
    assert receipt["document"] == json.loads(json.dumps(document))
    inputs = {i["path"]: i for i in receipt["inputs"]}
    fl21 = document["candidates"][0]["source"]["parts"][0]
    assert inputs[fl21["path"]]["sha256"] == fl21["sha256"] and inputs[fl21["path"]]["verification"] == "hashed"
    panel = inputs[document["roster"]["panel"]["path"]]
    assert panel["verification"] == "pinned" and panel["sha256"] == document["roster"]["panel"]["sha256"]
    assert {"index_options/volatility_zoo_scores.py", "dskit/pipeline/libs/cdf_metrics.py"} <= set(receipt["code"])
    assert "2020 to 2023 is a selection sample, not a test." in receipt["disclosures"]


def test_verify_inputs_hashes_the_panel_in_full_and_refuses_a_drift(tmp_path):
    document = build(tmp_path)
    report = ZooStageScores(document).verify_inputs()
    panel = [i for i in report["inputs"] if i["role"] == "panel"][0]
    assert report["status"] == "ok" and panel["verification"] == "hashed"
    assert not Path(document["output"]["root"]).exists()
    Path(document["roster"]["panel"]["path"]).write_bytes(b"drifted")
    with pytest.raises(ZooScoreRefusal, match="panel has sha256"):
        ZooStageScores(document).verify_inputs()


def test_a_pinned_forecast_file_that_differs_refuses(tmp_path):
    document = build(tmp_path)
    document["candidates"][1]["source"]["parts"][0]["sha256"] = "f" * 64
    for part in document["candidates"][1]["source"]["parts"]:
        part["sha256"] = "f" * 64
    with pytest.raises(ZooScoreRefusal, match="sha256"):
        run(document)


# ------------------------------------------------------------------------------------------- stored values


def rewrite(document, name, mutate):
    """Read one candidate's rows file, let ``mutate`` change the frame, rewrite it and re-pin it in the document."""
    candidate = next(c for c in document["candidates"] if c["name"] == name)
    path = Path(candidate["source"]["parts"][0]["path"])
    frame = mutate(pd.read_parquet(path))
    pq.write_table(pa.Table.from_pandas(frame, preserve_index=False), path, row_group_size=40)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    for part in candidate["source"]["parts"]:
        part["sha256"] = digest


def val_row(frame, day, symbol="AAA"):
    """Return the label of one validation-band row of ``frame``."""
    return frame.index[(frame["quote_date"] == day) & (frame["symbol"] == symbol) & (frame["band"] == "val")][0]


def spy_published(monkeypatch):
    """Record a copy of every stored array handed to the centre-neutral map."""
    seen = []
    real = vzs.CurveBuilder.published

    def recording(knots, cdf, centre, probability):
        seen.append(np.array(cdf, dtype=float))
        return real(knots, cdf, centre, probability)

    monkeypatch.setattr(vzs.CurveBuilder, "published", staticmethod(recording))
    return seen


def test_float_noise_at_the_bounds_is_clipped_counted_and_stays_monotone(tmp_path, monkeypatch):
    document = build(tmp_path)

    def noise(frame):
        a, b, c = (val_row(frame, d) for d in ("2021-02-10", "2021-02-11", "2022-02-10"))
        frame.loc[a, ["model_cdf_zp2.5", "model_cdf_zp3"]] = 1.0000000131  # two values above one, one row
        frame.loc[b, "model_cdf_zm3"] = -1e-9  # below zero at the first knot
        frame.loc[c, "market_cdf_zp3"] = 1.0 + 1e-7  # a reference is treated like a candidate
        return frame

    rewrite(document, "fl21", noise)
    seen = spy_published(monkeypatch)
    run(document)
    assert seen and all(((a >= 0.0) & (a <= 1.0)).all() and (np.diff(a, axis=1) >= 0.0).all() for a in seen)
    assert max(a.max() for a in seen) == 1.0 and min(a.min() for a in seen) == 0.0  # moved to the bound, exactly
    clipped = output(document, "census.json")["candidates"]
    assert clipped["fl21"]["clipped"]["fl21"] == {"values": 3, "rows": 2}
    assert clipped["fl21"]["clipped"]["market"] == {"values": 1, "rows": 1}
    assert all(v == {"values": 0, "rows": 0} for n, v in clipped["fl21"]["clipped"].items()
               if n not in ("fl21", "market"))
    assert all(v == {"values": 0, "rows": 0} for v in clipped["wide"]["clipped"].values())


@pytest.mark.parametrize("value, column, tolerance",
                         [(1.0000000131, "model_cdf_zp3", 0), (-1e-9, "model_cdf_zm3", 0),
                          (1.01, "model_cdf_zp3", 1e-6), (-0.01, "model_cdf_zm3", 1e-6),
                          (1.0 + 2e-6, "market_cdf_zp3", 1e-6)])
def test_a_value_beyond_the_tolerance_still_refuses_and_tolerance_zero_is_todays_behaviour(
        tmp_path, value, column, tolerance):
    document = build(tmp_path)
    document["rows"]["cdf_bound_tolerance"] = tolerance

    def put(frame):
        frame.loc[val_row(frame, "2021-02-10"), column] = value
        return frame

    rewrite(document, "fl21", put)
    with pytest.raises(ZooScoreRefusal, match=r"lie in \[0, 1\]"):
        run(document)


@pytest.mark.parametrize("bad", [-1e-9, float("nan"), float("inf"), "1e-6", None, True])
def test_the_cdf_bound_tolerance_is_a_required_finite_nonnegative_number(tmp_path, bad):
    document = build(tmp_path)
    document["rows"]["cdf_bound_tolerance"] = bad
    with pytest.raises(ZooScoreRefusal, match="cdf_bound_tolerance"):
        ScoreDocument(document)
    del document["rows"]["cdf_bound_tolerance"]
    with pytest.raises(ZooScoreRefusal, match="missing"):
        ScoreDocument(document)


# ------------------------------------------------------------------------------------------- the join

WEIGHT = 0.25


def own_neutral(f):
    """Restated centre-neutral map for the synthetic grid: centre at index 6, probability one half."""
    f = np.asarray(f, dtype=float)
    p, q, out = f[6], 0.5, f.copy()
    out[:6] = q * f[:6] / p
    out[6:] = q + (1 - q) * (f[6:] - p) / (1 - p)
    return out


def key_seed(tag, key):
    return int(hashlib.sha256((tag + "|".join(key)).encode()).hexdigest()[:8], 16)


def row_curve(tag, key):
    """A curve that differs per row, per forecaster and asymmetrically, so a wrong join or a column swap shows."""
    mu = np.random.default_rng(key_seed(tag, key)).normal(0, 0.6)
    sigma = 0.6 + (key_seed(tag + "s", key) % 100) / 100
    knots = np.asarray(KNOTS)
    return 0.7 * norm.cdf((knots - mu) / sigma) + 0.3 * norm.cdf((knots - mu - 1.2) / (0.5 * sigma))


def row_outcome(key):
    return float(np.random.default_rng(key_seed("y", key)).normal(0, 1.2))


def write_join_rows(root, name, drop, seed):
    """One candidate's rows file: row-specific curves and outcomes, its own dropped subset, a shuffled order."""
    ids = [i for i in identities() if i[0] != STRAY and i[1] != UNSETTLED_DATE]
    keep = np.random.default_rng(seed).random(len(ids)) >= drop
    records = []
    for (s, day, expiry, fold), kept in zip(ids, keep):
        if not kept:
            continue
        key = (s, day, expiry)
        record = {"arm": "context_chain", "candidate": name, "fold": fold, "band": "val", "symbol": s,
                  "quote_date": day, "expiry": expiry, "settlement_date": expiry, "actual_calendar_dte": 7,
                  "y": row_outcome(key), "market_eligible": True, "spot": 100.0, "reference_scale": 0.05}
        for who, tag in (("model", "model" + name), ("market", "market"), ("baseline", "baseline"),
                         ("pooled", "pooled")):
            for label, value in zip(LABELS, row_curve(tag, key)):
                record[f"{who}_cdf_{label}"] = float(value)
        records.append(record)
    frame = pd.DataFrame(records).sample(frac=1.0, random_state=seed).reset_index(drop=True)
    path = root / "scores" / name / "rows.parquet"
    pq.write_table(pa.Table.from_pandas(frame, preserve_index=False), path, row_group_size=37)
    return path, hashlib.sha256(path.read_bytes()).hexdigest(), frame.set_index(["symbol", "quote_date", "expiry"])


def join_world(tmp_path):
    document = build(tmp_path)
    frames = {}
    for name, drop, seed in (("fl21", 0.05, 1), ("wide", 0.15, 2)):
        path, digest, frames[name] = write_join_rows(tmp_path / "evidence", name, drop, seed)
        next(c for c in document["candidates"] if c["name"] == name)["source"] = rows_source(path, digest, name)
    next(c for c in document["candidates"] if c["name"] == "fl21_pool50")["source"]["market_weight"] = WEIGHT
    return document, frames


def test_every_curve_and_outcome_belongs_to_its_row_identity_across_orders_and_dropped_subsets(tmp_path, monkeypatch):
    import dskit.pipeline.libs.cdf_metrics as metrics

    document, frames = join_world(tmp_path)
    seen = {}
    real = metrics.StageEvaluation.evaluate

    def spy(self, roster, digest, frame, curves, candidates, contexts=None):
        seen.update(roster=roster, frame=frame.copy(), curves={k: np.array(v) for k, v in curves.items()})
        return real(self, roster, digest, frame, curves, candidates, contexts)

    monkeypatch.setattr(metrics.StageEvaluation, "evaluate", spy)
    run(document)
    frame, curves, roster = seen["frame"], seen["curves"], seen["roster"]
    keys = list(zip(frame["symbol"], frame["quote_date"], frame["expiry"]))
    fl, wd = frames["fl21"], frames["wide"]
    scored = lambda f: {k for k in f.index if k[1] not in WARMUP_DATES}  # noqa: E731
    both = scored(fl) & scored(wd)
    assert len(scored(fl)) != len(scored(wd)) and len(both) < len(scored(wd))  # coverage differs by candidate
    assert list(fl.index[:20]) != list(wd.index[:20])  # and so do the row orders
    assert set(keys) == both == set(roster.keys) and len(keys) == len(both)  # the roster is the intersection
    pick = lambda f, k, who: f.loc[k, [f"{who}_cdf_{lab}" for lab in LABELS]].to_numpy(dtype=float)  # noqa: E731
    for i, k in enumerate(keys):
        market = own_neutral(pick(fl, k, "market"))
        expected = {"fl21": own_neutral(pick(fl, k, "model")), "wide": own_neutral(pick(wd, k, "model")),
                    "market_neutral": market, "market": pick(fl, k, "market"), "baseline": pick(fl, k, "baseline"),
                    "pooled_baseline": pick(fl, k, "pooled"), "market_only": market}
        expected["fl21_pool50"] = (1 - WEIGHT) * expected["fl21"] + WEIGHT * market  # w is the document's, not 0.5
        for name, value in expected.items():
            assert np.allclose(curves[name][i], value, rtol=0, atol=1e-12), (name, k)
        assert frame["outcome"].iloc[i] == fl.loc[k, "y"] == wd.loc[k, "y"]


def test_a_duplicate_identity_a_disagreeing_outcome_and_a_row_outside_every_unit_refuse(tmp_path):
    document, _ = join_world(tmp_path / "dup")
    rewrite(document, "wide", lambda f: pd.concat([f, f.iloc[[5]]], ignore_index=True))
    with pytest.raises(ZooScoreRefusal, match="twice"):
        run(document)
    document, _ = join_world(tmp_path / "outcome")

    def nudge(frame):
        frame.loc[frame.index[3], "y"] += 1e-6  # beyond the 1e-12 tolerance
        return frame

    rewrite(document, "wide", nudge)
    with pytest.raises(ZooScoreRefusal, match="outcome"):
        run(document)
    document, _ = join_world(tmp_path / "unit")
    document["units"]["unit_table"] = [u for u in document["units"]["unit_table"] if u["name"] != "2023"]
    with pytest.raises(ZooScoreRefusal, match="outside every declared unit"):
        run(document)


# ------------------------------------------------------------------------------------------- document


def test_unknown_keys_and_placeholders_refuse(tmp_path):
    document = build(tmp_path)
    with pytest.raises(ZooScoreRefusal, match="unknown"):
        ScoreDocument({**document, "typo": 1})
    nested = copy.deepcopy(document)
    nested["roster"]["typo"] = 1
    with pytest.raises(ZooScoreRefusal, match="unknown"):
        ScoreDocument(nested)
    held = copy.deepcopy(document)
    held["candidates"][0]["inputs"] = "PLACEHOLDER: input count"
    assert ZooStageScores(held).plan(schema_only=True)["placeholders"]
    with pytest.raises(ZooScoreRefusal, match="PLACEHOLDER"):
        ZooStageScores(held).plan()


def test_plan_lists_reads_writes_and_checks_without_reading(tmp_path, monkeypatch):
    document = build(tmp_path)
    spy = Spy(monkeypatch)
    plan = ZooStageScores(document).plan()
    assert spy.calls == []
    assert document["roster"]["panel"]["path"] in json.dumps(plan["reads"])
    assert plan["writes"]["root"] == document["output"]["root"] and "receipt.json" in plan["writes"]["files"]
    assert any("footer" in c for c in plan["checks"])
    assert not Path(document["output"]["root"]).exists()


COMMITTED = ["score-stage0-zoo2019.json", "score-stage0-quarterly-fl21.json"]


@pytest.mark.parametrize("name", COMMITTED)
def test_the_committed_score_documents_validate_schema_only(name, monkeypatch):
    document = json.loads((CONFIGS / name).read_text())

    def never(*args, **kwargs):
        raise AssertionError("schema-only validation opened a file")

    monkeypatch.setattr(pq, "ParquetFile", never)
    plan = ZooStageScores(document).plan(schema_only=True)
    assert plan["schema"] == "valid"
    assert document["grid"]["value_hash"] == value_hash(document["grid"]["block"])
    assert document["roster"]["symbols_sha256"] == compact_hash(document["roster"]["symbols"])


@pytest.mark.parametrize("name", COMMITTED)
def test_the_committed_documents_pin_the_published_grid_and_regimes(name):
    document = json.loads((CONFIGS / name).read_text())
    run_file = json.loads((CONFIGS.parent / "quarterly-forecasts-run.json").read_text())
    assert document["grid"]["block"] == run_file["grid"]
    regimes = json.loads((CONFIGS.parent / "run-strike-region-scores-wf-l3.json").read_text())
    pinned = regimes["pipeline"]["scores"]["params"]["sub_periods"]
    if document["units"]["regime_pin"] is not None:
        assert {r["name"]: [r["first"], r["last"]] for r in document["units"]["regime_table"]} == pinned
        assert document["units"]["regime_pin"]["value_hash"] == value_hash(pinned)
    assert document["roster"]["symbols_sha256"] == "9bef86e1dccea56209fddf3abcad0e3a0e30f86af300a018afeca4502db6ef01"
    resolved = ZooStageScores(document, base_dir=str(CONFIGS)).spec.document
    assert all(os.path.isabs(r) for r in resolved["authority"]["allow_roots"])
    assert resolved["grid"]["source"]["path"] == str(CONFIGS.parent / "quarterly-forecasts-run.json")
    with pytest.raises(ZooScoreRefusal, match="relative"):
        ZooStageScores(document).plan()  # without the document's directory a relative path refuses


def test_a_part_that_reads_no_rows_refuses(tmp_path):
    document = build(tmp_path)
    document["candidates"][1]["source"]["filters"]["candidate"] = "no_such_candidate"
    with pytest.raises(ZooScoreRefusal, match="no rows"):
        run(document)


def test_code_hashes_name_this_module_when_it_runs_as_main():
    # Run as `python -m index_options.volatility_zoo_scores`, the module's __name__ is "__main__"; the receipt's code
    # hashes must still label it by its package path instead of failing after every score is computed.
    import sys
    from unittest import mock

    stages = mock.Mock(spec=ZooStageScores)
    stages.d = {"contexts": {"source": "absent"}}
    module = sys.modules["index_options.volatility_zoo_scores"]
    with mock.patch.object(module, "__name__", "__main__"):
        hashes = ZooStageScores._code_hashes(stages)
    assert any(label.endswith("index_options/volatility_zoo_scores.py") for label in hashes)
