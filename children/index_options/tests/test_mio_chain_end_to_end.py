"""The child's chain end to end on a fixed synthetic calendar (ADR-0334 addendum 1, U5d acceptance 3 to 5).

Python writes the quarter files through `ChainBoundary` from a `SyntheticSource`; the launcher
(`JuliaRun`) checks the config and starts MioChain, which runs the declared update with no solve.
The dates 2019-12-26..2020-01-07 are labels on synthetic numbers: nothing here opens a data
file. Skipped without julia on the PATH. Every file is written under pytest's basetemp.
"""

import hashlib
import json
import shutil
from pathlib import Path

import pyarrow as pa
import pytest

from dskit.pipeline.libs.boundary_writer import ChainBoundary
from dskit.pipeline.libs.jump import JuliaRun
from index_options.mio_chain import QuoteFile
from test_mio_chain import CONFIGS, SESSIONS, SYNTHETIC, Counting, forecast_builder, forecast_row, quote_rows, table_of

JULIA = shutil.which("julia")
needs_julia = pytest.mark.skipif(JULIA is None, reason="julia is not on the PATH")

CHILD = CONFIGS.parent
QUARTERS = ("2019Q4", "2020Q1")
LATER, EARLIER = "2020-04-01", "2020-01-01"
#: Cell A's forecasts by origin: (level, scale, centre, width); origin 5 has no outcome.
FORECASTS_A = {1: (100, .10, 0, 1), 2: (110, .20, .5, 2), 3: (120, .10, -.5, 1), 4: (130, .05, 0, .5),
               5: (100, .10, 0, 1)}
OUTCOMES = {(1, "A:1"): 91.9282, (2, "A:1"): 109.8528, (3, "A:1"): 112.7221, (4, "A:1"): 131.7155,
            (2, "B:1"): 50.0}
RAW_PITS = (.2, .4, .45, .7)
#: w of origin 4 by hand: map version 4 holds one settled PIT (.2), so at the threshold .7 it is (1 + 2 x .7) / 3.
CORRECTED_PITS = (.2, .4, .45, .8)
SETTLE_LAG = 2  # the settlement session is the origin plus two sessions


def session(index):
    return SESSIONS[index - 1]


def source_rows():
    """The synthetic frames: forecasts of A at origins 1 to 5, the held (2, B) and five outcomes."""
    forecasts = [forecast_row(session(a), "A:1", session(a + SETTLE_LAG), ([1.0], [float(c)], [float(w)]),
                              level=float(level), scale=float(scale))
                 for a, (level, scale, c, w) in FORECASTS_A.items()]
    forecasts.append(forecast_row(session(2), "B:1", session(2 + SETTLE_LAG)))
    settlements = [{"origin_date": session(a), "cell": cell, "outcome": y, "settle_date": session(a + SETTLE_LAG)}
                   for (a, cell), y in OUTCOMES.items()]
    return list(SESSIONS), forecasts, settlements, {"quotes": quote_rows(SESSIONS)}


def source():
    return Counting(*source_rows(), QUARTERS)


def run_config(tmp_path, read_bound, name="run.json"):
    """The committed synthetic config with no solve, absolute paths and the output root under tmp_path."""
    doc = json.loads(SYNTHETIC.read_text())
    doc["boundary"]["read_bound"] = read_bound
    doc["chain"]["solve_every"] = doc["chain"]["solve_offset"] = None
    doc["julia"]["project"] = str((SYNTHETIC.parent / doc["julia"]["project"]).resolve())
    doc["declaration"]["path"] = str(CONFIGS / doc["declaration"]["path"])
    doc["outputs"]["root"] = str(tmp_path / name.replace(".json", "-out"))
    path = tmp_path / name
    path.write_text(json.dumps(doc))
    return path


def list_files(path, manifests):
    """List `manifests` (name => manifest path) under boundary.files of the config at `path`."""
    doc = json.loads(path.read_text())
    doc["boundary"]["files"] = {name: {"path": str(p), "sha256": hashlib.sha256(Path(p).read_bytes()).hexdigest()}
                                for name, p in manifests.items()}
    path.write_text(json.dumps(doc))


def write(path, quarters, out):
    writer = ChainBoundary.from_run_config(path, source(), forecast_builder(), {"quotes": QuoteFile})
    return writer, {q: writer.write_quarter(q, out) for q in quarters}


def manifests_of(results):
    return {f"{table}_{q}": p for q, r in results.items() for table, p in r["manifests"].items()}


def arrow_rows(path):
    with pa.memory_map(str(path)) as f:
        return pa.ipc.open_file(f).read_all().to_pylist()


def outputs(path):
    root = Path(json.loads(path.read_text())["outputs"]["root"])
    receipt = json.loads((root / "receipt.json").read_text())
    launch = json.loads((root / "launch.json").read_text())
    index = json.loads((root / "record" / "index.json").read_text())
    rows = [r for seg in index["segments"] for r in arrow_rows(root / "record" / seg["file"])]
    return root, receipt, launch, index, rows


def state_by_cell(root, state_id):
    """One state array of the latest checkpoint as a list per cell (Julia writes it column-major)."""
    latest = max((root / "checkpoints").iterdir(), key=lambda p: int(p.name.split("-")[1]))
    (saved,) = arrow_rows(latest / f"{state_id}.arrow")
    cells, values = saved["dims"][0], saved["values"]
    return [values[g::cells] for g in range(cells)]


# -- acceptance 5: the mixture-only refusal --------------------------------------------------------


def test_a_quantile_average_refuses_before_any_file(tmp_path):
    counted = source()
    with pytest.raises(Exception, match="quantile_average"):
        ChainBoundary.from_run_config(run_config(tmp_path, LATER), counted, forecast_builder("quantile_average"),
                                      {"quotes": QuoteFile})
    assert counted.calls == [] and not (tmp_path / "files").exists()


# -- acceptance 3: the full run ----------------------------------------------------------------------


@needs_julia
def test_the_full_run(tmp_path):
    path = run_config(tmp_path, LATER)
    writer, results = write(path, QUARTERS, tmp_path / "files")
    m4, s4 = table_of(results["2019Q4"]["manifests"]["settlements"])
    m1, s1 = table_of(results["2020Q1"]["manifests"]["settlements"])
    assert len(s4) == 1 and m4["carried_forward"] == 2 and len(s1) == 4
    list_files(path, manifests_of(results))
    launcher = JuliaRun(path, executable=JULIA)
    assert launcher.run(timeout=1800) == 0

    root, receipt, launch, index, rows = outputs(path)
    assert [(r["a"], r["g"], r["appended_at"]) for r in rows] == [(1, 1, 4), (2, 1, 5), (3, 1, 6), (4, 1, 7)]
    assert [r["u"] for r in rows] == pytest.approx(RAW_PITS, abs=1e-4)
    assert [r["w"] for r in rows] == pytest.approx(CORRECTED_PITS, abs=1e-4)

    thresholds = json.loads(path.read_text())["settings"]["thresholds"]
    hits = [sum(u <= b for u in RAW_PITS) for b in thresholds]
    assert state_by_cell(root, "M") == [[4], [0]]
    assert state_by_cell(root, "A")[0] == hits
    last_map = index["map_segments"][-1]
    final = [r for r in arrow_rows(root / "record" / last_map["file"]) if r["cell"] == 1][0]["values"]
    assert final == pytest.approx([(a + 2 * b) / 6 for a, b in zip(hits, thresholds)])

    result = receipt["result"]
    assert result["settled"] == 4 and result["skipped_unissued"] == {"no_inputs": 1}
    assert result["pending_at_end"] == 1
    assert receipt["hash"] == launcher.identity() == launch["hash"]
    assert receipt["declaration_sha256"] == hashlib.sha256((CONFIGS / "mio-chain.json").read_bytes()).hexdigest()
    assert index["read_bound"] == LATER and index["date_range"]["max"] == "2020-01-07"
    assert len(index["sessions"]) == 8
    assert writer.read_bound == launch["read_bound"] == receipt["read_bound"] == LATER
    assert {json.loads(Path(p).read_text())["read_bound"] for p in manifests_of(results).values()} == {LATER}


# -- acceptance 4: the bounded run ---------------------------------------------------------------------


@needs_julia
def test_the_bounded_run(tmp_path):
    path = run_config(tmp_path, EARLIER)
    writer = ChainBoundary.from_run_config(path, source(), forecast_builder(), {"quotes": QuoteFile})
    with pytest.raises(ValueError, match="read_bound"):
        writer.write_quarter("2020Q1", tmp_path / "files")
    result = writer.write_quarter("2019Q4", tmp_path / "files")
    manifest, settled = table_of(result["manifests"]["settlements"])
    assert len(settled) == 1
    assert (manifest["deferred_past_bound"], manifest["carried_forward"]) == (2, 0)
    assert table_of(result["manifests"]["forecasts"])[0]["planned_past_bound"] == 2
    assert [r["session"] for r in table_of(result["manifests"]["sessions"])[1]] == [1, 2, 3, 4]
    list_files(path, manifests_of({"2019Q4": result}))
    assert JuliaRun(path, executable=JULIA).run(timeout=1800) == 0

    root, receipt, _, index, rows = outputs(path)
    assert [(r["a"], r["g"]) for r in rows] == [(1, 1)]
    assert rows[0]["u"] == pytest.approx(.2, abs=1e-4) and rows[0]["w"] == pytest.approx(.2, abs=1e-4)
    assert state_by_cell(root, "M") == [[1], [0]]
    assert receipt["result"]["settled"] == 1 and receipt["result"]["skipped_unissued"] == {}
    assert receipt["result"]["pending_at_end"] == 4
    assert index["read_bound"] == EARLIER and index["date_range"]["max"] == "2019-12-31"

    # The 2020Q1 files written under the later bound: the launcher refuses and starts nothing.
    later = run_config(tmp_path, LATER, "later.json")
    _, results = write(later, QUARTERS, tmp_path / "later-files")
    stale = run_config(tmp_path, EARLIER, "stale.json")
    list_files(stale, manifests_of({"2020Q1": results["2020Q1"]}))
    refused = JuliaRun(stale, executable=JULIA)
    assert [p for p in refused.problems() if LATER in p and "read_bound" in p]
    assert refused.run(timeout=60) == 3
    stale_root = Path(json.loads(stale.read_text())["outputs"]["root"])
    assert not (stale_root / "launch.json").exists() and not (stale_root / "record").exists()
