"""The listed-context panel producer (ADR-0335 R2): synthetic panel and archive only.

A tiny parent panel (two symbols, quote dates in 2022 and 2023, several row groups) and a legacy-directory
chain archive in the layout the archive adapter reads are built in ``tmp_path``. Every expected context comes
from the adapter itself (``strike_region_scores.LISTED_SOURCES["archive"]``), never from a copy of its rules.
"""

import copy
import json
import math
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from dskit.onboarding import file_digest
from dskit.pipeline.base import value_hash
from dskit.pipeline.libs.parquet import DateBoundedParquet
from dskit.pipeline.libs.predictive_cdf import ChronologicalCDFStudy, DecisionRegionScores

from index_options import listed_context as lc
from index_options.datafiles import archive_relpath
from index_options.strike_region_scores import LISTED_SOURCES

CHILD = Path(__file__).resolve().parents[1]
RUN_DOCUMENT = CHILD / "configs/volatility-correction-zoo/run-listed-context-panel.json"
ZOO_SETTINGS = CHILD / "configs/volatility-correction-zoo/settings.json"
TICKERS = ("AAA", "BBB")
SPOTS = {"AAA": 100.0, "BBB": 40.0}
DATES = ("2022-11-01", "2022-11-08", "2022-12-06", "2023-11-07", "2023-12-05", "2023-12-12")
HORIZONS = (7, 14)
SPARSE = ("AAA", "2022-11-08", 7)      # one valid strike: the empty context
STRADDLE = ("BBB", "2023-11-07", 14)   # two valid strikes either side of zero: thresholds, no wings
IDENTITY = ["symbol", "quote_date", "expiry"]
OUTCOMES = ["terminal_price", "terminal_return"]
COLUMN = "listed_context"


def _expiry(date, dte):
    import datetime as dt
    return str(dt.date.fromisoformat(date) + dt.timedelta(days=dte))


def _quotes(symbol, date, expiry, spot, scale, key):
    """Archive rows of one identity: valid strikes, a dead one and a crossed one."""
    levels = ((-2.2, (0., 0.)), (-1.6, (1., 1.2)), (-0.7, (1., 1.2)), (0.4, (1., 1.2)), (1.3, (1., 1.2)),
              (1.9, (1.5, 1.2)))
    rows = []
    for z, (bid, ask) in levels:
        if key == SPARSE and z != 0.4:
            bid = ask = 0.
        if key == STRADDLE and z not in (-0.7, 0.4):
            bid = ask = 0.
        strike = spot * math.exp(z * scale)
        for kind in ("call", "put"):
            rows.append({"date": date, "expiration": expiry, "strike": strike, "type": kind,
                         "bid": bid, "ask": ask})
    return rows


def _panel_rows(seed=7):
    rng = np.random.default_rng(seed)
    rows = []
    for ticker in TICKERS:
        for date in DATES:
            for dte in HORIZONS:
                expiry = _expiry(date, dte)
                scale = float(0.03 + 0.02 * rng.random())
                spot = SPOTS[ticker] * (1 + 0.01 * float(rng.normal()))
                rows.append({"symbol": ticker, "quote_date": date, "expiry": expiry, "settlement_date": expiry,
                             "spot": spot, "reference_scale": scale,
                             "terminal_price": spot * (1 + 0.05 * float(rng.normal())),
                             "terminal_return": float(rng.normal() * scale),
                             "rn_proxy_eligible": int(rng.random() > .3),
                             "feature": float(rng.normal()) if rng.random() > .2 else float("nan"),
                             "count": int(rng.integers(0, 9))})
    return rows


def _write_panel(path, frame, row_group_size=5):
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pandas(frame, preserve_index=False), path, row_group_size=row_group_size)
    (path.parent / "frame.sha256").write_text(file_digest(str(path)) + "\n")


def _write_archive(root, frame):
    quotes = {}
    for row in frame.itertuples():
        key = (row.symbol, row.quote_date, (pd.Timestamp(row.expiry) - pd.Timestamp(row.quote_date)).days)
        quotes.setdefault((row.symbol, row.quote_date[:4]), []).extend(
            _quotes(row.symbol, row.quote_date, row.expiry, row.spot, row.reference_scale, key))
    for (symbol, year), rows in quotes.items():
        # Listings of an expiry the panel never asks for, some past the settlement bound: decoded, discarded.
        rows += [{"date": rows[0]["date"], "expiration": f"{int(year) + 1}-01-19", "strike": 50.0,
                  "type": "call", "bid": 1.0, "ask": 1.1}]
        path = root / archive_relpath(symbol, year)
        path.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.Table.from_pylist(rows), path, row_group_size=7)


def _document(tmp_path, panel, archive):
    names = sorted(TICKERS)
    import hashlib
    return {
        "notes": "test document",
        "name": "listed-context-test",
        "parent": {"path": str(panel), "sha256": file_digest(str(panel)),
                   "sha256_file": str(panel.parent / "frame.sha256")},
        "identity": list(IDENTITY),
        "context_inputs": ["spot", "reference_scale"],
        "outcome_columns": list(OUTCOMES),
        "date_field": "quote_date",
        "end_field": "settlement_date",
        "date_upper_exclusive": "2024-01-01",
        "end_upper_exclusive": "2024-01-01",
        "symbols": {"names": names,
                    "sha256": hashlib.sha256(json.dumps(names, separators=(",", ":")).encode()).hexdigest()},
        "listed_strikes": {"source": "archive", "archive_root": str(archive), "data_root": None,
                           "min_valid_strikes": 2},
        "archive_date_field": "date",
        "denied_path_parts": ["sealed"],
        "column": COLUMN,
        "output_root": str(tmp_path / "derived" / "panel-listed-context" / "v1"),
        "chunk_rows": 1000,
        "compression": "zstd",
        "admission": {"python": sys.executable, "catalog": ["catalog", "plan", "p", "derived", "n", "v1"],
                      "guard": ["guard", "run"], "peak_ram_gib": 1, "output_gib": 1, "scratch_gib": 0},
    }


@pytest.fixture
def world(tmp_path):
    frame = pd.DataFrame(_panel_rows())
    panel = tmp_path / "parent" / "panel" / "frame.parquet"
    _write_panel(panel, frame)
    archive = tmp_path / "archive"
    _write_archive(archive, frame)
    return SimpleNamespace(tmp=tmp_path, frame=frame, panel=panel, archive=archive,
                           document=_document(tmp_path, panel, archive))


def _out(document):
    return Path(document["output_root"])


def _read_output(document):
    return pq.read_table(_out(document) / "panel" / "frame.parquet")


def _adapter_records(document, frame):
    source = LISTED_SOURCES["archive"](document["listed_strikes"])
    return source.contexts(frame[IDENTITY + ["spot", "reference_scale"]].reset_index(drop=True))


def _plain(record):
    return {**record, "identity": list(record["identity"])}


# -- import, schema and pins ------------------------------------------------------------------------------


def test_import_has_no_side_effects(tmp_path):
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    done = subprocess.run([sys.executable, "-c", "import index_options.listed_context"], cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout == "" and list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("where", [(), ("parent",), ("symbols",), ("admission",)])
def test_an_unknown_key_refuses(world, where):
    document = copy.deepcopy(world.document)
    target = document
    for key in where:
        target = target[key]
    target["surprise"] = 1
    with pytest.raises(ValueError, match="surprise"):
        lc.ListedContextPanel(document)


def test_a_missing_key_and_bad_adapter_params_refuse(world):
    document = copy.deepcopy(world.document)
    del document["chunk_rows"]
    with pytest.raises(ValueError, match="chunk_rows"):
        lc.ListedContextPanel(document)
    document = copy.deepcopy(world.document)
    del document["listed_strikes"]["min_valid_strikes"]
    with pytest.raises(ValueError, match="min_valid_strikes"):
        lc.ListedContextPanel(document)


def test_identity_and_inputs_must_be_the_adapters_own(world):
    document = copy.deepcopy(world.document)
    document["identity"] = ["symbol", "expiry", "quote_date"]
    with pytest.raises(ValueError, match="identity"):
        lc.ListedContextPanel(document)
    document = copy.deepcopy(world.document)
    document["context_inputs"] = ["spot", "reference_scale", "terminal_return"]
    with pytest.raises(ValueError, match="context_inputs"):
        lc.ListedContextPanel(document)


def test_an_outcome_column_in_the_context_read_refuses(world):
    document = copy.deepcopy(world.document)
    document["outcome_columns"] = ["spot"]
    with pytest.raises(ValueError, match="outcome"):
        lc.ListedContextPanel(document)


@pytest.mark.parametrize("change", ["pin", "recorded", "bytes", "symbols"])
def test_a_pin_mismatch_refuses_before_writing(world, change):
    document = copy.deepcopy(world.document)
    if change == "pin":
        document["parent"]["sha256"] = "0" * 64
    elif change == "recorded":
        Path(document["parent"]["sha256_file"]).write_text("1" * 64 + "\n")
    elif change == "bytes":
        frame = world.frame.copy()
        frame.loc[0, "feature"] = 99.0
        pq.write_table(pa.Table.from_pandas(frame, preserve_index=False), world.panel, row_group_size=5)
    else:
        document["symbols"]["sha256"] = "2" * 64
    with pytest.raises(ValueError, match="sha256|hash"):
        lc.ListedContextPanel(document).run()
    assert not _out(document).exists()
    assert not _out(document).with_name(_out(document).name + lc.PARTIAL_SUFFIX).exists()


def test_a_symbol_outside_the_list_refuses(world):
    document = copy.deepcopy(world.document)
    names = ["AAA"]
    import hashlib
    document["symbols"] = {"names": names,
                           "sha256": hashlib.sha256(json.dumps(names, separators=(",", ":")).encode()).hexdigest()}
    with pytest.raises(ValueError, match="every parent row"):
        lc.ListedContextPanel(document).run()
    assert not _out(document).exists()


@pytest.mark.parametrize("case", ["absent_parent", "sealed_parent", "sealed_archive", "absent_archive_file"])
def test_a_denied_or_absent_input_refuses_before_writing(world, case):
    document = copy.deepcopy(world.document)
    if case == "absent_parent":
        world.panel.unlink()
    elif case == "sealed_parent":
        sealed = world.tmp / "sealed" / "frame.parquet"
        sealed.parent.mkdir()
        sealed.write_bytes(world.panel.read_bytes())
        (sealed.parent / "frame.sha256").write_text(document["parent"]["sha256"] + "\n")
        document["parent"].update(path=str(sealed), sha256_file=str(sealed.parent / "frame.sha256"))
    elif case == "sealed_archive":
        target = world.tmp / "sealed"
        world.archive.rename(target)
        document["listed_strikes"]["archive_root"] = str(target)
    else:
        (world.archive / archive_relpath("BBB", 2023)).unlink()
    with pytest.raises((ValueError, FileNotFoundError, OSError)):
        lc.ListedContextPanel(document).run()
    assert not _out(document).exists()
    assert not _out(document).with_name(_out(document).name + lc.PARTIAL_SUFFIX).exists()


def test_a_symlinked_parent_resolving_into_a_sealed_directory_refuses(world):
    document = copy.deepcopy(world.document)
    sealed = world.tmp / "sealed" / "cache"
    sealed.mkdir(parents=True)
    target = sealed / "frame.parquet"
    world.panel.rename(target)
    world.panel.symlink_to(target)
    with pytest.raises(ValueError, match="sealed"):
        lc.ListedContextPanel(document).run()


# -- the output: parent columns unchanged, contexts the adapter's -----------------------------------------


def test_every_parent_column_is_unchanged_and_row_order_is_preserved(world):
    receipt = lc.ListedContextPanel(world.document).run()
    parent, out = pq.read_table(world.panel), _read_output(world.document)
    assert out.schema.names == parent.schema.names + [COLUMN]
    assert out.schema.field(COLUMN).type == pa.string()
    for name in parent.schema.names:
        assert out.schema.field(name).type == parent.schema.field(name).type
        assert out.column(name).combine_chunks().equals(parent.column(name).combine_chunks()), name
    proof = receipt["identity_proof"]
    assert proof["all_equal"] is True and set(proof["parent_columns"]) == set(parent.schema.names)
    assert receipt["output"]["rows"] == parent.num_rows == len(world.frame)
    assert receipt["output"]["columns"] == parent.num_columns + 1


def test_the_context_cells_are_the_adapters_own_records(world):
    lc.ListedContextPanel(world.document).run()
    out = _read_output(world.document).to_pandas()
    expected = _adapter_records(world.document, world.frame)
    assert [json.loads(cell) for cell in out[COLUMN]] == [_plain(r) for r in expected]
    assert any(r["thresholds"] for r in expected)


def test_each_cell_binds_through_the_study_rules_in_the_study_identity_order(world):
    lc.ListedContextPanel(world.document).run()
    out = _read_output(world.document).to_pandas()
    study = SimpleNamespace(config={"decision_context": COLUMN, "identity": IDENTITY})
    records = ChronologicalCDFStudy._decision_context_rows(study, out)
    DecisionRegionScores(records)  # the inventory rules accept every record, empty ones included
    assert len(records) == len(out)
    swapped = out.copy()
    swapped[COLUMN] = list(swapped[COLUMN].iloc[1:]) + [swapped[COLUMN].iloc[0]]
    with pytest.raises(ValueError, match="identity mismatch"):
        ChronologicalCDFStudy._decision_context_rows(study, swapped)


def test_the_committed_identity_order_is_the_zoo_studys():
    for path in sorted(RUN_DOCUMENT.parent.glob("fit-*.json")):
        study = json.loads(path.read_text())["study"]
        assert study["identity"] == list(lc.ADAPTER_IDENTITY)
        assert [study["date"], study["end"]] == ["quote_date", "settlement_date"]


def test_empty_contexts_are_written_as_the_adapters_empty_record_and_counted(world):
    receipt = lc.ListedContextPanel(world.document).run()
    out = _read_output(world.document).to_pandas()
    sparse = out[(out.symbol == SPARSE[0]) & (out.quote_date == SPARSE[1])
                 & (out.expiry == _expiry(SPARSE[1], SPARSE[2]))]
    record = json.loads(sparse[COLUMN].iloc[0])
    assert record == _plain(LISTED_SOURCES["archive"].empty(tuple(sparse[IDENTITY].iloc[0])))
    census = receipt["contexts"]
    assert census["empty_by_year"] == {"2022": 1}
    assert census["empty"] == 1
    assert census["thresholds_without_wings_by_year"] == {"2023": 1}
    assert census["rows_by_year"] == {"2022": 12, "2023": 12}
    straddle = out[(out.symbol == STRADDLE[0]) & (out.quote_date == STRADDLE[1])
                   & (out.expiry == _expiry(STRADDLE[1], STRADDLE[2]))]
    record = json.loads(straddle[COLUMN].iloc[0])
    assert len(record["thresholds"]) == 2 and record["intervals"] == []
    # A record with thresholds and no wings is a legal row: it has no wing segment (ADR-0335, first-review fix).
    DecisionRegionScores([record]).segment_arrays()


# -- outcome blindness and the bounded reads ---------------------------------------------------------------


def test_outcome_columns_never_reach_the_context_builder(world, monkeypatch):
    seen, projections = [], []
    adapter = LISTED_SOURCES["archive"]
    original = adapter.contexts

    def spy(self, frame):
        seen.append(list(frame.columns))
        return original(self, frame)

    monkeypatch.setattr(adapter, "contexts", spy)
    init = DateBoundedParquet.__init__

    def record(self, path, columns, bounds):
        projections.append((Path(path).name, list(columns), copy.deepcopy(bounds)))
        init(self, path, columns, bounds)

    monkeypatch.setattr(DateBoundedParquet, "__init__", record)
    lc.ListedContextPanel(world.document).run()
    assert seen and all(set(cols) == set(lc.ADAPTER_IDENTITY + lc.ADAPTER_INPUTS) for cols in seen)
    bounds = {"quote_date": {"end_before": "2024-01-01"}, "settlement_date": {"end_before": "2024-01-01"}}
    assert projections and all(b == bounds for _, _, b in projections)
    context_reads = [cols for _, cols, _ in projections if not set(cols) & set(OUTCOMES)]
    # (DateBoundedParquet re-instantiates itself once per scan to re-check its arguments.)
    assert {tuple(cols) for cols in context_reads} == {tuple(IDENTITY + ["spot", "reference_scale"])}


def test_poisoned_outcomes_leave_every_context_unchanged(world, tmp_path):
    lc.ListedContextPanel(world.document).run()
    clean = _read_output(world.document).column(COLUMN).to_pylist()
    poisoned = world.frame.copy()
    poisoned["terminal_price"] = -1e300
    poisoned["terminal_return"] = float("nan")
    panel = tmp_path / "poisoned" / "panel" / "frame.parquet"
    _write_panel(panel, poisoned)
    document = _document(tmp_path / "second", panel, world.archive)
    lc.ListedContextPanel(document).run()
    assert _read_output(document).column(COLUMN).to_pylist() == clean


def _no_decoding(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("data decoded")

    monkeypatch.setattr(DateBoundedParquet, "batches", refuse)
    monkeypatch.setattr(DateBoundedParquet, "read", refuse)
    monkeypatch.setattr(pq.ParquetFile, "iter_batches", refuse)
    monkeypatch.setattr(pq.ParquetFile, "read", refuse)


@pytest.mark.parametrize("field", ["quote_date", "settlement_date"])
def test_a_parent_whose_footer_reaches_the_bound_refuses_without_decoding(world, tmp_path, monkeypatch, field):
    frame = world.frame.copy()
    # Only the last row: the last row group straddles the bound (rows before and on/after it).
    frame.loc[len(frame) - 1, field] = "2024-01-02"
    if field == "quote_date":
        frame.loc[len(frame) - 1, ["expiry", "settlement_date"]] = "2024-01-09"
    panel = tmp_path / "late" / "panel" / "frame.parquet"
    _write_panel(panel, frame)
    document = _document(tmp_path / "late-run", panel, world.archive)
    _no_decoding(monkeypatch)
    with pytest.raises(ValueError, match=f"footer.*{field}"):
        lc.ListedContextPanel(document).run()
    assert not _out(document).exists()


def test_an_archive_file_whose_footer_reaches_the_bound_refuses_without_decoding(world, monkeypatch):
    # One row quoted after the bound at the end of the 2023 file: its last row group straddles the bound.
    late = {"date": "2024-01-02", "expiration": "2024-01-05", "strike": 1.0, "type": "call", "bid": 1.0,
            "ask": 1.0}
    path = world.archive / archive_relpath("AAA", 2023)
    pq.write_table(pa.Table.from_pylist(pq.read_table(path).to_pylist() + [late]), path, row_group_size=7)
    adapter = LISTED_SOURCES["archive"]

    def refuse(self, frame):
        raise AssertionError("archive decoded")

    monkeypatch.setattr(adapter, "_read", refuse)
    with pytest.raises(ValueError, match="footer.*date"):
        lc.ListedContextPanel(world.document).run()
    assert not _out(world.document).exists()


def test_a_multi_row_group_parent_streams_in_order_through_the_bounded_reader(world, tmp_path):
    frame = world.frame.sample(frac=1.0, random_state=3).reset_index(drop=True)  # no sort order to lean on
    panel = tmp_path / "shuffled" / "panel" / "frame.parquet"
    _write_panel(panel, frame, row_group_size=3)
    document = _document(tmp_path / "shuffled-run", panel, world.archive)
    document["chunk_rows"] = 2
    lc.ListedContextPanel(document).run()
    out = _read_output(document).to_pandas()
    assert out[IDENTITY].values.tolist() == frame[IDENTITY].values.tolist()
    assert [json.loads(c) for c in out[COLUMN]] == [_plain(r) for r in _adapter_records(document, frame)]


def test_the_bounded_memory_path_reads_each_archive_file_once(world, monkeypatch):
    reads = []
    original = pq.ParquetFile.iter_batches

    def count(self, *args, **kwargs):
        reads.append(1)
        return original(self, *args, **kwargs)

    big = copy.deepcopy(world.document)
    lc.ListedContextPanel(big).run()
    expected = _read_output(big)
    small = copy.deepcopy(world.document)
    small["output_root"] = str(world.tmp / "small" / "v1")
    small["chunk_rows"] = 3
    monkeypatch.setattr(pq.ParquetFile, "iter_batches", count)
    receipt = lc.ListedContextPanel(small).run()
    out = _read_output(small)
    assert out.equals(expected)
    assert pq.ParquetFile(_out(small) / "panel" / "frame.parquet").metadata.num_row_groups >= 8
    files = len(receipt["archive"]["files"])
    assert files == len(TICKERS) * 2 and len(reads) == files
    assert receipt["identity_proof"] == lc.ListedContextPanel(big).check()["identity_proof"]


# -- output root, atomicity and check -----------------------------------------------------------------------


def test_an_existing_nonempty_output_root_refuses_and_an_empty_one_is_used(world):
    out = _out(world.document)
    out.mkdir(parents=True)
    lc.ListedContextPanel(world.document).run()
    assert (out / "receipt.json").exists()
    with pytest.raises(ValueError, match="exists"):
        lc.ListedContextPanel(world.document).run()


def test_a_stale_partial_refuses(world):
    partial = _out(world.document).with_name(_out(world.document).name + lc.PARTIAL_SUFFIX)
    partial.mkdir(parents=True)
    with pytest.raises(ValueError, match="partial"):
        lc.ListedContextPanel(world.document).run()
    assert not _out(world.document).exists()


def test_a_failed_run_leaves_no_output_root_and_no_receipt(world, monkeypatch):
    adapter = LISTED_SOURCES["archive"]
    original, calls = adapter.contexts, []

    def flaky(self, frame):
        calls.append(1)
        if len(calls) > len(TICKERS) * 2 + 1:  # past the prefetch, in the middle of the copy
            raise RuntimeError("boom")
        return original(self, frame)

    monkeypatch.setattr(adapter, "contexts", flaky)
    document = copy.deepcopy(world.document)
    document["chunk_rows"] = 4
    with pytest.raises(RuntimeError, match="boom"):
        lc.ListedContextPanel(document).run()
    out = _out(document)
    assert not out.exists()
    assert not out.with_name(out.name + lc.PARTIAL_SUFFIX).exists()


def test_the_receipt_records_the_run(world):
    receipt = lc.ListedContextPanel(world.document).run()
    stored = json.loads((_out(world.document) / "receipt.json").read_text())
    assert stored == receipt
    assert receipt["document"] == world.document
    assert receipt["document_hash"] == value_hash(world.document)
    assert receipt["parent"]["sha256"] == world.document["parent"]["sha256"]
    frame = _out(world.document) / "panel" / "frame.parquet"
    assert receipt["output"]["sha256"] == file_digest(str(frame))
    assert (_out(world.document) / "panel" / "frame.sha256").read_text().split() == [receipt["output"]["sha256"]]
    labels = sorted(f["label"] for f in receipt["archive"]["files"])
    assert labels == sorted(str(world.archive / archive_relpath(t, y)) for t in TICKERS for y in (2022, 2023))
    for entry in receipt["archive"]["files"]:
        assert entry["sha256"] == file_digest(entry["label"]) and entry["footer_max"] < "2024-01-01"
    assert "probability-threshold metadata only" in receipt["statement"]
    assert "caller" in receipt["admission"]
    assert set(receipt["code_sha256"]) >= {"index_options.listed_context", "index_options.strike_region_scores"}


def test_check_accepts_a_good_output(world):
    lc.ListedContextPanel(world.document).run()
    report = lc.ListedContextPanel(world.document).check()
    assert report["passed"] is True, report["problems"]


def _rewrite(document, change):
    """Rewrite the output frame with ``change`` applied, and re-pin it so only the content checks can see it."""
    out = _out(document)
    frame_path = out / "panel" / "frame.parquet"
    table = pq.read_table(frame_path).to_pandas()
    change(table)
    pq.write_table(pa.Table.from_pandas(table, preserve_index=False), frame_path)
    digest = file_digest(str(frame_path))
    (out / "panel" / "frame.sha256").write_text(digest + "\n")
    receipt = json.loads((out / "receipt.json").read_text())
    receipt["output"]["sha256"] = digest
    (out / "receipt.json").write_text(json.dumps(receipt))


def test_check_rejects_a_tampered_cell(world):
    lc.ListedContextPanel(world.document).run()

    def tamper(table):
        record = json.loads(table.loc[0, COLUMN])
        record["thresholds"][0] -= 0.5
        table.loc[0, COLUMN] = json.dumps(record)

    _rewrite(world.document, tamper)
    report = lc.ListedContextPanel(world.document).check()
    assert report["passed"] is False and any(COLUMN in p for p in report["problems"])


def test_check_rejects_a_cell_bound_to_another_row(world):
    lc.ListedContextPanel(world.document).run()

    def swap(table):
        table.loc[0, COLUMN], table.loc[1, COLUMN] = table.loc[1, COLUMN], table.loc[0, COLUMN]

    _rewrite(world.document, swap)
    report = lc.ListedContextPanel(world.document).check()
    assert report["passed"] is False and any("identity" in p for p in report["problems"])


def test_check_rejects_a_changed_parent_column(world):
    lc.ListedContextPanel(world.document).run()

    def change(table):
        table.loc[3, "feature"] = 1234.5

    _rewrite(world.document, change)
    report = lc.ListedContextPanel(world.document).check()
    assert report["passed"] is False and any("feature" in p for p in report["problems"])


def test_check_rejects_a_frame_that_is_not_its_recorded_hash(world):
    lc.ListedContextPanel(world.document).run()
    (_out(world.document) / "panel" / "frame.sha256").write_text("3" * 64 + "\n")
    report = lc.ListedContextPanel(world.document).check()
    assert report["passed"] is False and any("sha256" in p for p in report["problems"])


# -- the committed run document and the CLI ----------------------------------------------------------------


def test_the_committed_run_document_plans_without_touching_data(monkeypatch):
    document = json.loads(RUN_DOCUMENT.read_text())

    def refuse(*args, **kwargs):
        raise AssertionError("plan touched the filesystem")

    monkeypatch.setattr(lc, "file_digest", refuse, raising=False)
    monkeypatch.setattr(pq, "ParquetFile", refuse)
    plan = lc.ListedContextPanel(document).plan()
    settings = json.loads(ZOO_SETTINGS.read_text())
    listed = settings["listed_context"]
    assert document["column"] == listed["column"]
    assert plan["writes"]["frame"] == listed["planned_panel"]
    assert document["parent"]["path"] == settings["panel"]["path"]
    assert document["parent"]["sha256"] == settings["panel"]["sha256"]
    assert document["symbols"]["sha256"] == settings["panel"]["tickers_sha256"]
    assert document["date_upper_exclusive"] >= settings["date_upper_exclusive"]  # the panel covers the zoo window and the later retrains
    assert document["end_upper_exclusive"] >= settings["end_upper_exclusive"]
    assert len(document["symbols"]["names"]) == 32
    assert plan["catalog"] == document["admission"]["catalog"]
    assert plan["catalog"][-4:] == ["index_options", "derived", "panel-listed-context", "v20261129"]
    assert plan["placeholders"] == []


def test_a_placeholder_makes_plan_and_run_refuse(world):
    document = copy.deepcopy(world.document)
    document["listed_strikes"]["data_root"] = "PLACEHOLDER: the archive store root"
    with pytest.raises(ValueError, match="PLACEHOLDER"):
        lc.ListedContextPanel(document).plan()
    with pytest.raises(ValueError, match="PLACEHOLDER"):
        lc.ListedContextPanel(document).run()


def test_the_cli_runs_plan_run_and_check(world, tmp_path, capsys):
    path = tmp_path / "run.json"
    path.write_text(json.dumps(world.document))
    assert lc.main(["plan", str(path)]) == 0
    assert lc.main(["run", str(path)]) == 0
    assert lc.main(["check", str(path)]) == 0
    assert lc.main(["run", str(path)]) == 1  # the output root now exists
    assert lc.main(["bogus", str(path)]) == 1
    assert lc.main([]) == 1
    capsys.readouterr()
