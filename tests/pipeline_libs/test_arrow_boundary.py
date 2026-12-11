"""The generic boundary writers (ADR-0334 D3, addendum 1 item 5), on the tiny example's declared tables.

Synthetic rows only. The d* hand table: sessions 1 to 8 dated 2019-12-26 .. 2020-01-07 (labels on
synthetic numbers), forecasts at origins 1 to 4 for cell A and a held (2, B), settlement session a + 2,
lag 1, so d* = a + 3.
"""

import datetime
import hashlib
import json
import os
from pathlib import Path

import pyarrow as pa
import pytest

from dskit.pipeline.formulation import load_declaration
from dskit.pipeline.libs import boundary_writer as bw
from dskit.pipeline.libs import parquet as pq_lib
from dskit.pipeline.libs.boundary_writer import (AvailabilityRule, BookFile, BoundaryFrames, BoundaryWindow,
                                                 ChainBoundary, MixtureForecastFile, RealDataAuthorisation,
                                                 SessionCalendar, SessionFile, SettlementFile, SyntheticSource)
from dskit.pipeline.libs.parquet import ArrowBoundaryFile, write_arrow_file
from dskit.pipeline.method_blocks import DEVELOPMENT_SEAL

ROOT = Path(__file__).resolve().parents[2]
TINY = load_declaration(ROOT / "examples/pipeline/formulation-chain-tiny.json")
SPECS = {entry["id"]: entry for entry in TINY.boundary}
CELLS = ["A:1", "B:1"]
SESSIONS = ["2019-12-26", "2019-12-27", "2019-12-30", "2019-12-31", "2020-01-02", "2020-01-03", "2020-01-06",
            "2020-01-07"]
BOUND = "2021-07-01"


def day_after(day, days=1):
    return (datetime.date.fromisoformat(day) + datetime.timedelta(days=days)).isoformat()


def forecast_columns(origins=(1, 2, 3), origin_dates=None, settle=None):
    n = len(origins)
    return {"origin": list(origins), "origin_date": origin_dates or ["2021-06-24", "2021-06-25", "2021-06-28"][:n],
            "cell": [1] * n, "settle_date": settle or ["2021-06-30"] * n, "reason": ["issued"] * n,
            "weights": [[1.0]] * n, "centres": [[0.0]] * n, "widths": [[1.0]] * n, "level": [100.0] * n,
            "scale": [0.1] * n}


# -- write_arrow_file and ArrowBoundaryFile (acceptance 2) ------------------------------------------


def test_a_table_round_trips_with_its_declared_types_and_manifest(tmp_path):
    target = tmp_path / "forecasts.arrow"
    manifest = ArrowBoundaryFile(SPECS["forecasts"], BOUND, CELLS).write(str(target), forecast_columns(),
                                                                         {"fit_sha256": "f" * 64})
    with pa.memory_map(str(target)) as source:
        table = pa.ipc.open_file(source).read_all()
    assert table.num_rows == 3
    assert table.schema.field("origin_date").type == pa.date32()
    assert table.schema.field("weights").type == pa.list_(pa.field("item", pa.float64(), nullable=False))
    assert not any(f.nullable for f in table.schema)
    assert manifest["sha256"] == hashlib.sha256(target.read_bytes()).hexdigest()
    assert manifest["rows"] == 3 and manifest["seal"] == DEVELOPMENT_SEAL and manifest["read_bound"] == BOUND
    assert manifest["date_range"] == {"min": "2021-06-24", "max": "2021-06-28"}
    assert manifest["file"] == "forecasts.arrow" and manifest["cells"] == CELLS and manifest["fit_sha256"] == "f" * 64
    assert json.loads((tmp_path / "forecasts.json").read_text()) == manifest


def test_read_bound_is_required_and_capped_by_the_seal():
    with pytest.raises(TypeError):
        ArrowBoundaryFile(SPECS["forecasts"], cells=CELLS)
    with pytest.raises(ValueError, match="DEVELOPMENT_SEAL"):
        ArrowBoundaryFile(SPECS["forecasts"], day_after(DEVELOPMENT_SEAL), CELLS)
    assert ArrowBoundaryFile(SPECS["forecasts"], DEVELOPMENT_SEAL, CELLS).read_bound == DEVELOPMENT_SEAL


def _bad_columns():
    extra = {**forecast_columns(), "model_crps": [0.1] * 3}
    missing = {k: v for k, v in forecast_columns().items() if k != "scale"}
    text = {**forecast_columns(), "level": ["100"] * 3}
    other = {**forecast_columns(), "reason": ["issued", "other", "issued"]}
    repeated = forecast_columns(origins=(1, 1, 2))
    at_bound = forecast_columns(origin_dates=["2021-06-24", "2021-06-25", BOUND])
    return {"undeclared": (extra, "undeclared"), "missing": (missing, "missing"), "string": (text, "float64"),
            "other": (other, "declared values"), "repeat": (repeated, "repeats"),
            "bound": (at_bound, "at or past read_bound")}


@pytest.mark.parametrize("case", sorted(_bad_columns()))
def test_each_refusal_leaves_nothing_at_the_target(tmp_path, case):
    columns, message = _bad_columns()[case]
    with pytest.raises(ValueError, match=message):
        ArrowBoundaryFile(SPECS["forecasts"], BOUND, CELLS).write(str(tmp_path / "f.arrow"), columns)
    assert list(tmp_path.iterdir()) == []


def test_an_interrupted_write_leaves_nothing(tmp_path, monkeypatch):
    def broken(src, dst):
        raise OSError("disk full")
    monkeypatch.setattr(os, "replace", broken)
    with pytest.raises(OSError):
        ArrowBoundaryFile(SPECS["forecasts"], BOUND, CELLS).write(str(tmp_path / "f.arrow"), forecast_columns())
    assert list(tmp_path.iterdir()) == []


def test_a_failed_manifest_removes_the_table(tmp_path, monkeypatch):
    def broken(path, data):
        raise OSError("no space")
    monkeypatch.setattr(pq_lib, "atomic_write", broken)
    with pytest.raises(OSError):
        ArrowBoundaryFile(SPECS["forecasts"], BOUND, CELLS).write(str(tmp_path / "f.arrow"), forecast_columns())
    assert list(tmp_path.iterdir()) == []


def test_a_planned_settlement_past_the_bound_is_written_and_counted(tmp_path):
    class Plain(MixtureForecastFile):
        def parameters(self, row):
            return row["mixture"]
    rows = [{"origin": 3, "origin_date": "2021-06-28", "cell": 1, "settle_date": "2021-07-16", "level": 100.0,
             "scale": 0.1, "mixture": ([1.0], [0.0], [1.0])}]
    manifest = Plain(SPECS["forecasts"], BOUND, CELLS).write(str(tmp_path / "f.arrow"), rows)
    assert manifest["planned_past_bound"] == 1 and manifest["rows"] == 1


def test_write_arrow_file_is_the_one_writer_of_the_jump_handoff():
    import inspect

    from dskit.pipeline.libs import jump
    assert "write_arrow_file(" in inspect.getsource(jump._ArrowHandoff._write)
    assert "new_file" not in inspect.getsource(jump._ArrowHandoff._write)


def test_write_arrow_file_returns_the_files_sha256(tmp_path):
    target = tmp_path / "x.arrow"
    digest = write_arrow_file(str(target), pa.table({"values": pa.array([1.0, 2.0])}))
    assert digest == hashlib.sha256(target.read_bytes()).hexdigest()


# -- windows, calendar, rule, authorisation ----------------------------------------------------------


def test_calendar_quarter_windows():
    assert BoundaryWindow.quarter_bounds(2019, 3) == ("2019-07-01", "2019-10-01")
    assert BoundaryWindow.quarter_bounds(2019, 4) == ("2019-10-01", "2020-01-01")
    window = BoundaryWindow.calendar_quarter("2019Q3")
    assert (window.start, window.end_before, window.last_day) == ("2019-07-01", "2019-10-01", "2019-09-30")
    for bad in ("2019Q5", "19Q3", "2019q3"):
        with pytest.raises(ValueError):
            BoundaryWindow.calendar_quarter(bad)
    assert BoundaryWindow.quarter_name("2019-12-31") == "2019Q4" and BoundaryWindow.quarter_name("2020-01-02") == "2020Q1"


def test_the_session_calendar_dates_only_under_its_bound():
    calendar = SessionCalendar(SESSIONS[:4], "2020-01-01")
    assert calendar.date_of(4) == "2019-12-31" and calendar.date_of(5) is None and calendar.date_of(0) is None
    assert calendar.last_session == 4 and calendar.session_of("2019-12-30") == 3
    with pytest.raises(ValueError, match="2020-01-02"):
        SessionCalendar(SESSIONS, "2020-01-01")
    with pytest.raises(ValueError, match="increase"):
        SessionCalendar([SESSIONS[0], SESSIONS[0]], "2020-01-01")
    with pytest.raises(ValueError, match="increase"):
        SessionCalendar([SESSIONS[1], SESSIONS[0]], "2020-01-01")
    with pytest.raises(ValueError, match="not a session"):
        calendar.session_of("2019-12-28")


def test_the_availability_rule():
    assert AvailabilityRule(1).known_at(6) == 7 and AvailabilityRule(1).settled_at(7) == 6
    for bad in (-1, 1.0, None):
        with pytest.raises(ValueError):
            AvailabilityRule(bad)


AUTH = {"granted_by": "owner", "granted_on": "2026-11-29", "reference": "memo", "quarters": ["2021Q2"],
        "read_bound": BOUND}


@pytest.mark.parametrize("missing", RealDataAuthorisation.FIELDS)
def test_a_partial_authorisation_refuses(missing):
    assert RealDataAuthorisation.from_config(None) is None
    with pytest.raises(ValueError):
        RealDataAuthorisation.from_config({k: v for k, v in AUTH.items() if k != missing})
    with pytest.raises(ValueError):
        RealDataAuthorisation.from_config({**AUTH, missing: None})


def test_authorisation_problems():
    auth = RealDataAuthorisation.from_config(AUTH)
    assert auth.problems("2021Q2", BOUND) == []
    assert auth.problems("2020Q1", BOUND) and auth.problems("2021Q2", "2020-01-01")
    assert auth.problems(None, BOUND) == []


# -- the d* hand table through ChainBoundary (acceptance 5) ------------------------------------------


class PlainForecastFile(MixtureForecastFile):
    """The tiny example's forecasts: a row's mixture as given."""

    def parameters(self, row):
        return row["mixture"]


def hand_rows():
    forecasts = [{"origin_date": SESSIONS[a - 1], "cell": "A:1", "settle_date": SESSIONS[a + 1], "level": 100.0,
                  "scale": 0.1, "mixture": ([1.0], [0.0], [1.0])} for a in (1, 2, 3, 4)]
    forecasts.append({"origin_date": SESSIONS[1], "cell": "B:1", "settle_date": SESSIONS[3], "level": 100.0,
                      "scale": 0.1, "mixture": None})
    settlements = [{"origin_date": SESSIONS[a - 1], "cell": "A:1", "outcome": 100.0 + a,
                    "settle_date": SESSIONS[a + 1]} for a in (1, 2, 3, 4)]
    settlements.append({"origin_date": SESSIONS[1], "cell": "B:1", "outcome": 50.0, "settle_date": SESSIONS[3]})
    offers = [{"session_date": d, "cell": "A:1", "cost": 1.0, "size": 3} for d in SESSIONS]
    return forecasts, settlements, {"offers": offers}


class Counting(SyntheticSource):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.calls = []

    def calendar(self, read_bound):
        self.calls.append(("calendar", read_bound))
        return super().calendar(read_bound)

    def frames(self, window, read_bound, settled_from):
        self.calls.append(("frames", read_bound, settled_from))
        return super().frames(window, read_bound, settled_from)


def hand_source(cls=Counting, names=("2019Q4", "2020Q1")):
    forecasts, settlements, books = hand_rows()
    return cls(SESSIONS, forecasts, settlements, books, {"offers": "session_date"}, names)


def boundary(source, read_bound, cls=ChainBoundary):
    files = {"forecasts": PlainForecastFile(SPECS["forecasts"], read_bound, CELLS),
             "settlements": SettlementFile(SPECS["settlements"], read_bound, CELLS),
             "sessions": SessionFile(SPECS["sessions"], read_bound, CELLS),
             "books": [BookFile(SPECS["offers"], read_bound, CELLS)]}
    return cls(source, files, AvailabilityRule(1), read_bound, None, CELLS)


def table_of(manifest_path):
    manifest = json.loads(Path(manifest_path).read_text())
    with pa.memory_map(str(Path(manifest_path).parent / manifest["file"])) as source:
        return manifest, pa.ipc.open_file(source).read_all().to_pylist()


def test_2019q4_under_2020_04_01_files_one_settlement_and_carries_two(tmp_path):
    source = hand_source()
    result = boundary(source, "2020-04-01").write_quarter("2019Q4", tmp_path)
    assert source.calls == [("calendar", "2020-04-01"), ("frames", "2020-04-01", "2019-10-01")]
    assert result["settled_from"] == "2019-10-01"
    manifest, rows = table_of(result["manifests"]["settlements"])
    assert [(r["origin"], r["cell"], r["known_session"], r["known_date"].isoformat()) for r in rows] == \
        [(1, 1, 4, "2019-12-31")]
    assert manifest["deferred_past_bound"] == 0 and manifest["carried_forward"] == 2
    _, sessions = table_of(result["manifests"]["sessions"])
    assert [(r["session"], r["quarter"]) for r in sessions] == [(1, True), (2, False), (3, False), (4, False)]


def test_2020q1_under_2020_04_01_picks_up_the_carried_rows(tmp_path):
    source = hand_source()
    result = boundary(source, "2020-04-01").write_quarter("2020Q1", tmp_path)
    assert source.calls[-1] == ("frames", "2020-04-01", "2019-12-31")
    manifest, rows = table_of(result["manifests"]["settlements"])
    assert [(r["origin"], r["cell"], r["known_session"]) for r in rows] == [(2, 1, 5), (3, 1, 6), (4, 1, 7), (2, 2, 5)]
    assert [r["outcome"] for r in rows if r["cell"] == 2] == [50.0]
    assert manifest["date_range"]["min"] == "2019-12-31"
    assert manifest["deferred_past_bound"] == 0 and manifest["carried_forward"] == 0
    _, sessions = table_of(result["manifests"]["sessions"])
    assert [(r["session"], r["quarter"]) for r in sessions] == [(5, True), (6, False), (7, False), (8, False)]
    assert result["empty"] == ["forecasts"]


def test_2019q4_under_2020_01_01_defers_two_and_not_four(tmp_path):
    source = hand_source()
    writer = boundary(source, "2020-01-01")
    result = writer.write_quarter("2019Q4", tmp_path)
    manifest, rows = table_of(result["manifests"]["settlements"])
    assert len(rows) == 1 and manifest["deferred_past_bound"] == 2 and manifest["carried_forward"] == 0
    forecasts, frows = table_of(result["manifests"]["forecasts"])
    assert forecasts["planned_past_bound"] == 2
    assert [r["reason"] for r in frows] == ["issued", "issued", "issued", "issued", "no_inputs"]
    with pytest.raises(ValueError, match="read_bound"):
        writer.write_quarter("2020Q1", tmp_path / "later")
    assert not (tmp_path / "later").exists()


class TripwireSource(bw.BoundarySource):
    """The full eight-session data; any request for a date at or past ``bound`` raises."""

    def __init__(self, bound):
        self._inner, self._bound = hand_source(SyntheticSource), bound

    def window(self, name):
        return self._inner.window(name)

    def calendar(self, read_bound):
        if read_bound != self._bound:
            raise AssertionError(f"calendar asked for read_bound {read_bound}")
        return self._inner.calendar(read_bound)

    def frames(self, window, read_bound, settled_from):
        if read_bound != self._bound or settled_from >= self._bound or window.start >= self._bound:
            raise AssertionError("frames reached the bound")
        return self._inner.frames(window, read_bound, settled_from)

    def authorisation_problems(self, authorisation, window, read_bound):
        return []

    def __getattr__(self, name):
        raise AssertionError(f"the tripwire source has no {name}")


def test_the_tripwire_write_completes_with_the_same_counts(tmp_path):
    result = boundary(TripwireSource("2020-01-01"), "2020-01-01").write_quarter("2019Q4", tmp_path)
    assert result["deferred_past_bound"] == 2 and result["carried_forward"] == 0
    _, rows = table_of(result["manifests"]["settlements"])
    assert len(rows) == 1


def test_the_tripwire_fires_on_a_writer_that_dates_d_star_past_the_bound(tmp_path):
    class Peeking(ChainBoundary):
        def known_date(self, calendar, known_session):
            return self.source.calendar("2020-04-01").date_of(known_session)
    with pytest.raises(AssertionError):
        boundary(TripwireSource("2020-01-01"), "2020-01-01", Peeking).write_quarter("2019Q4", tmp_path)


def test_a_source_that_returns_a_row_past_the_bound_refuses_the_window(tmp_path):
    class Leaky(SyntheticSource):
        def frames(self, window, read_bound, settled_from):
            out = super().frames(window, read_bound, settled_from)
            late = next(r for r in self.settlements if r["settle_date"] == SESSIONS[4])
            return BoundaryFrames(out.forecasts, (*out.settlements, late), out.books)
    with pytest.raises(ValueError, match="a bounded date at or past read_bound"):
        boundary(hand_source(Leaky), "2020-01-01").write_quarter("2019Q4", tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_settlement_file_refuses_an_undated_or_late_known_date(tmp_path):
    good = {"origin": 1, "cell": 1, "outcome": 101.0, "settle_session": 3, "settle_date": SESSIONS[2],
            "known_session": 4, "known_date": SESSIONS[3]}
    file = SettlementFile(SPECS["settlements"], "2020-01-01", CELLS)
    with pytest.raises(ValueError, match="at or past read_bound"):
        file.write(str(tmp_path / "s.arrow"), [{**good, "known_session": 5, "known_date": SESSIONS[4]}], 0, 0)
    with pytest.raises(ValueError, match="known_date"):
        file.write(str(tmp_path / "s.arrow"), [{**good, "known_date": None}], 0, 0)
    assert list(tmp_path.iterdir()) == []
    assert file.write(str(tmp_path / "s.arrow"), [good], 2, 0)["deferred_past_bound"] == 2


def test_a_window_on_or_past_the_bound_refuses_before_any_read(tmp_path):
    source = hand_source(names=("2019Q4", "2020Q1", "2021Q3"))
    with pytest.raises(ValueError, match="2020-01-01"):
        boundary(source, "2020-01-01").write_quarter("2020Q1", tmp_path)
    assert source.calls == [] and list(tmp_path.iterdir()) == []
    with pytest.raises(ValueError, match="does not serve"):
        boundary(source, "2020-04-01").write_quarter("2019Q3", tmp_path)


def test_a_cell_outside_the_roster_refuses(tmp_path):
    forecasts, settlements, books = hand_rows()
    forecasts[0] = {**forecasts[0], "cell": "C:1"}
    source = SyntheticSource(SESSIONS, forecasts, settlements, books, {"offers": "session_date"}, ("2019Q4",))
    with pytest.raises(ValueError, match="roster"):
        boundary(source, "2020-04-01").write_quarter("2019Q4", tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_a_written_file_is_never_overwritten(tmp_path):
    boundary(hand_source(), "2020-04-01").write_quarter("2019Q4", tmp_path)
    before = sorted(os.listdir(tmp_path))
    with pytest.raises(ValueError, match="written once"):
        boundary(hand_source(), "2020-04-01").write_quarter("2019Q4", tmp_path)
    assert sorted(os.listdir(tmp_path)) == before


def test_sealed_day_is_iso_day_refused_past_the_development_seal():
    assert bw.sealed_day(DEVELOPMENT_SEAL, "x") == DEVELOPMENT_SEAL
    assert bw.sealed_day(datetime.date(2020, 3, 2), "x") == "2020-03-02"
    after = (datetime.date.fromisoformat(DEVELOPMENT_SEAL) + datetime.timedelta(days=1)).isoformat()
    with pytest.raises(ValueError, match=f"x {after} is past the development seal {DEVELOPMENT_SEAL}"):
        bw.sealed_day(after, "x")
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        bw.sealed_day("2020-3-2", "x")
