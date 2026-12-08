"""ADR-0332 (unit U6b): the copula pack: bounded record and terms readers, the two stage nodes, configs.

Synthetic records in the layout DskitChain writes (ADR-0334 D9), written here with pyarrow on
the calendar of DskitChain's own record tests (sessions 1 to 8 = 2019-12-26 to 2020-01-07), so
the Python reader and Julia's ``check_record`` are held to the same cases. The last test runs
the real Julia ``copula_terms`` task and is skipped without julia.
"""

import copy
import datetime
import hashlib
import json
import math
import os
import pathlib
import shutil

import pytest

pa = pytest.importorskip("pyarrow")

from dskit.pipeline.libs import copula  # noqa: E402
from dskit.pipeline.libs.copula import (ChainRecordFile, CopulaConfirm, CopulaScreen, CopulaTermsFile,  # noqa: E402
                                        band_family, chain_config, terms_config)
from dskit.pipeline.libs.jump import JuliaRun  # noqa: E402
from dskit.pipeline.method_blocks import DEVELOPMENT_SEAL  # noqa: E402
from dskit.pipeline.ordering import average_ranks  # noqa: E402
from dskit.pipeline.node import ConfigError, NodeContext  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHAIN_PACKAGE = ROOT / "julia" / "DskitChain"
FIXTURE = ROOT / "tests/pipeline/fixtures/blocked_comparison/disagreeing_terms.json"
CALENDAR = ["2019-12-26", "2019-12-27", "2019-12-30", "2019-12-31",
            "2020-01-02", "2020-01-03", "2020-01-06", "2020-01-07"]
#: Joint-record rows (a, g, w, appended_at): one row reaches the index at cutoff 4.
ROWS = [(2, 1, 0.3, 4), (2, 2, 0.6, 5), (3, 1, 0.7, 5), (4, 1, 0.2, 6), (4, 2, 0.4, 7), (5, 1, 0.9, 7)]
THRESHOLDS = [0.25, 0.5, 0.75]
LINEAGE = {"recipe_sha256": "c" * 64, "quarters": ["2020Q1", "2020Q2", "2020Q3", "2020Q4", "2021Q1", "2021Q2"],
           "statement": "The recipe was chosen by a zoo that read these quarters; development evidence only."}


def _sha(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def _arrow(path, columns, schema):
    table = pa.table(columns, schema=schema)
    with pa.OSFile(str(path), "wb") as sink, pa.ipc.new_file(sink, table.schema) as writer:
        writer.write_table(table)
    return _sha(path)


RECORD_SCHEMA = pa.schema([("a", pa.int64()), ("g", pa.int64()), ("u", pa.float64()), ("w", pa.float64()),
                           ("appended_at", pa.int64())])
MAP_SCHEMA = pa.schema([("stamped_at", pa.int64()), ("cell", pa.int64()), ("values", pa.list_(pa.float64()))])


def write_record(directory, read_bound="2020-04-01", sessions=range(1, 9), rows=ROWS, calendar=CALENDAR):
    """Write a record directory in the DskitChain layout; return {path, sha256} of its index."""
    directory = pathlib.Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    sessions = list(sessions)
    segments, maps = [], []
    for t in sessions:
        new = [r for r in rows if r[3] == t]
        if new:
            file = f"record-{t}.arrow"
            sha = _arrow(directory / file, {"a": [r[0] for r in new], "g": [r[1] for r in new],
                                            "u": [r[2] for r in new], "w": [r[2] for r in new],
                                            "appended_at": [r[3] for r in new]}, RECORD_SCHEMA)
            segments.append({"session": t, "file": file, "sha256": sha, "rows": len(new)})
        file = f"map-{t}.arrow"
        values = [[0.25, 0.5 + 0.01 * t, 0.75], [0.2, 0.5, 0.8]]
        sha = _arrow(directory / file, {"stamped_at": [t, t], "cell": [1, 2], "values": values}, MAP_SCHEMA)
        maps.append({"session": t, "file": file, "sha256": sha, "rows": 2})
    dates = [calendar[s - 1] for s in sessions]
    index = {"table": "joint_record", "config_hash": "a" * 64, "declaration_hash": "b" * 64,
             "read_bound": read_bound, "seal": DEVELOPMENT_SEAL, "cells": ["A", "B"],
             "date_range": {"min": dates[0], "max": dates[-1]},
             "sessions": [{"session": s, "date": d} for s, d in zip(sessions, dates)],
             "segments": segments, "map_segments": maps}
    path = directory / "index.json"
    path.write_text(json.dumps(index))
    return {"path": str(path), "sha256": _sha(path)}


def edited_copy(source, target, **edits):
    """Copy a record directory and edit its index; return the new reference."""
    shutil.copytree(pathlib.Path(source["path"]).parent, target)
    path = pathlib.Path(target) / "index.json"
    doc = json.loads(path.read_text())
    for key, value in edits.items():
        doc[key] = value(doc[key]) if callable(value) else value
    path.write_text(json.dumps(doc))
    return {"path": str(path), "sha256": _sha(path)}


# 7. Bounds on the record --------------------------------------------------------------------------

def test_a_record_written_under_a_later_bound_refuses_though_every_row_is_earlier(tmp_path):
    a = write_record(tmp_path / "a")
    with pytest.raises(ValueError) as caught:
        ChainRecordFile(a["path"], a["sha256"], read_bound="2020-01-01", through=4)
    assert "2020-04-01" in str(caught.value) and "2020-01-01" in str(caught.value)


def test_an_index_edited_to_the_earlier_bound_reads_to_session_4_and_refuses_session_5(tmp_path):
    a = write_record(tmp_path / "a")
    edited = edited_copy(a, tmp_path / "edited", read_bound="2020-01-01")
    with pytest.raises(ValueError) as caught:
        ChainRecordFile(edited["path"], edited["sha256"], read_bound="2020-01-01", through=5)
    assert "session 5" in str(caught.value) and "2020-01-02" in str(caught.value)
    record = ChainRecordFile(edited["path"], edited["sha256"], read_bound="2020-01-01", through=4)
    rows = record.rows()
    assert len(rows) == 1 and (rows[0]["a"], rows[0]["g"], rows[0]["appended_at"]) == (2, 1, 4)
    assert [m["stamped_at"] for m in record.maps()] == [1, 1, 2, 2, 3, 3, 4, 4]


def test_an_index_without_the_date_of_session_4_refuses_naming_it(tmp_path):
    a = write_record(tmp_path / "a", read_bound="2020-01-01")
    edited = edited_copy(a, tmp_path / "edited",
                         sessions=lambda entries: [e for e in entries if e["session"] != 4])
    with pytest.raises(ValueError, match="session 4"):
        ChainRecordFile(edited["path"], edited["sha256"], read_bound="2020-01-01", through=4)


def test_a_record_written_under_an_earlier_bound_reads_under_both(tmp_path):
    b = write_record(tmp_path / "b", read_bound="2020-01-01", sessions=range(1, 5))
    for bound in ("2020-01-01", "2021-07-01"):
        assert len(ChainRecordFile(b["path"], b["sha256"], read_bound=bound, through=4).rows()) == 1


def test_a_wrong_index_sha256_refuses(tmp_path):
    b = write_record(tmp_path / "b", read_bound="2020-01-01", sessions=range(1, 5))
    with pytest.raises(ValueError, match="sha256"):
        ChainRecordFile(b["path"], "0" * 64, read_bound="2020-01-01", through=4)


def test_a_segment_past_through_is_never_opened(tmp_path):
    a = write_record(tmp_path / "a")
    edited = edited_copy(a, tmp_path / "edited", read_bound="2020-01-01")
    for name in ("record-5.arrow", "record-6.arrow", "map-5.arrow"):
        (tmp_path / "edited" / name).write_bytes(b"not arrow at all")
    assert len(ChainRecordFile(edited["path"], edited["sha256"], read_bound="2020-01-01", through=4).rows()) == 1


def test_a_changed_segment_inside_through_refuses(tmp_path):
    b = write_record(tmp_path / "b", read_bound="2020-01-01", sessions=range(1, 5))
    (tmp_path / "b" / "record-4.arrow").write_bytes(b"changed")
    with pytest.raises(ValueError, match="sha256"):
        ChainRecordFile(b["path"], b["sha256"], read_bound="2020-01-01", through=4).rows()


def test_a_row_naming_an_undated_session_refuses(tmp_path):
    b = write_record(tmp_path / "b", read_bound="2020-01-01", sessions=range(1, 5),
                     rows=[(9, 1, 0.3, 4)])
    with pytest.raises(ValueError, match="session 9"):
        ChainRecordFile(b["path"], b["sha256"], read_bound="2020-01-01", through=4).rows()


def test_read_bound_is_required():
    with pytest.raises(TypeError):
        ChainRecordFile("index.json", "0" * 64, through=4)  # pylint: disable=missing-kwoa


def test_issued_rows_join_each_row_to_the_map_stamped_at_its_origin(tmp_path):
    a = write_record(tmp_path / "a")
    record = ChainRecordFile(a["path"], a["sha256"], read_bound="2020-04-01", through=7)
    issued = record.issued_rows("2019-12-31")
    assert [(r["origin"], r["cell"]) for r in issued] == [(4, 1), (4, 2), (5, 1)]
    assert issued[0]["stamped_at"] == 4 and issued[0]["values"] == pytest.approx([0.25, 0.54, 0.75])
    assert issued[0]["u"] == 0.2


# terms_config and chain_config -------------------------------------------------------------------

def _terms_base(tmp_path):
    return {"julia": {"project": str(CHAIN_PACKAGE), "module": "DskitChain"}, "task": "copula_terms",
            "boundary": {"read_bound": None, "files": {}}, "outputs": {"root": str(tmp_path / "out")},
            "settings": {"record": None}}


def test_terms_config_puts_the_index_under_both_keys(tmp_path):
    b = write_record(tmp_path / "b", read_bound="2020-01-01", sessions=range(1, 5))
    base = _terms_base(tmp_path)
    doc = terms_config(base, b, "2020-01-01")
    assert doc["settings"]["record"] == b and doc["boundary"]["files"]["record"] == b
    assert doc["boundary"]["read_bound"] == "2020-01-01" and base["boundary"]["read_bound"] is None


def test_terms_config_on_a_later_record_is_refused_by_the_launcher(tmp_path):
    a = write_record(tmp_path / "a")
    path = tmp_path / "run.json"
    path.write_text(json.dumps(terms_config(_terms_base(tmp_path), a, "2020-01-01")))
    run = JuliaRun(path, executable=str(tmp_path / "no-julia-here"))
    record = [p for p in run.problems() if p.startswith("boundary.files.record")]
    assert any("written under read_bound 2020-04-01" in p for p in record), run.problems()
    assert run.run() == 3 and not (tmp_path / "out").exists()


@pytest.mark.parametrize("build", [lambda base, ref: terms_config(base, ref, None),
                                   lambda base, ref: chain_config({"settings": {}, "boundary": {}}, 2, None)])
def test_both_builders_refuse_without_a_read_bound(tmp_path, build):
    with pytest.raises(ValueError, match="read_bound"):
        build(_terms_base(tmp_path), {"path": "index.json", "sha256": "0" * 64})
    with pytest.raises(TypeError):
        terms_config(_terms_base(tmp_path), {"path": "index.json", "sha256": "0" * 64})  # pylint: disable=no-value-for-parameter
    with pytest.raises(TypeError):
        chain_config({"settings": {}, "boundary": {}}, 2)  # pylint: disable=no-value-for-parameter


def test_chain_config_sets_zeta_and_the_bound_on_a_copy():
    base = {"settings": {"zeta": None, "thresholds": THRESHOLDS}, "boundary": {"read_bound": None}}
    doc = chain_config(base, 2.0, "2020-01-01")
    assert doc["settings"]["zeta"] == 2.0 and doc["boundary"]["read_bound"] == "2020-01-01"
    assert base["settings"]["zeta"] is None
    with pytest.raises(ValueError, match="zeta"):
        chain_config(base, -1, "2020-01-01")


# CopulaTermsFile ---------------------------------------------------------------------------------

TERMS_SCHEMA = pa.schema([("fold", pa.int64()), ("candidate", pa.string()), ("origin", pa.int64()),
                          ("origin_date", pa.date32()), ("cells", pa.int64()), ("full", pa.float64()),
                          ("pair", pa.float64()), ("pair_terms", pa.int64())])


def write_terms(directory, rows, read_bound):
    """Write a terms file and manifest as DskitChain's copula_terms does; return (file, manifest) paths."""
    directory = pathlib.Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    columns = {name: [r[name] for r in rows] for name in TERMS_SCHEMA.names}
    columns["origin_date"] = [datetime.date.fromisoformat(d) for d in columns["origin_date"]]
    file = directory / "copula_terms.arrow"
    sha = _arrow(file, columns, TERMS_SCHEMA)
    dates = sorted(r["origin_date"] for r in rows)
    manifest = {"table": "copula_terms", "file": file.name, "sha256": sha, "rows": len(rows),
                "record_index_sha256": "a" * 64, "read_bound": read_bound, "seal": DEVELOPMENT_SEAL,
                "cells": ["A", "B"], "date_range": {"min": dates[0], "max": dates[-1]}}
    (directory / "copula_terms.json").write_text(json.dumps(manifest))
    return file, directory / "copula_terms.json"


def _quarter_dates():
    """Four origin dates in each quarter 2020Q1 to 2021Q2: 24 origins."""
    out = []
    for year, month in [(2020, 1), (2020, 4), (2020, 7), (2020, 10), (2021, 1), (2021, 4)]:
        out += [datetime.date(year, month, day).isoformat() for day in (6, 7, 8, 9)]
    return out


def disagreeing_rows():
    """U6a's disagreeing_terms.json laid out as a terms file: independence, Gaussian and three t candidates."""
    doc = json.loads(FIXTURE.read_text())
    dates, rows = _quarter_dates(), []
    for item in doc["rows"]:
        origin = item["origin"]
        base = {"fold": 1, "origin": origin, "origin_date": dates[origin - 1], "cells": 2, "pair_terms": 1}
        rows.append({**base, "candidate": "independence", "full": 0.0, "pair": 0.0})
        rows.append({**base, "candidate": "gaussian", "full": item["full"], "pair": item["pair"]})
        unit = (origin - 1) // 2
        for i, name in enumerate(("t30", "t10", "t5")):
            wobble = (0.03 if unit % 2 else -0.03) + 0.001 * ((unit + i) % 3)
            rows.append({**base, "candidate": name, "full": item["full"] + wobble, "pair": item["pair"] - wobble})
    return rows


def test_the_terms_file_reads_under_its_bound(tmp_path):
    file, manifest = write_terms(tmp_path / "t", disagreeing_rows(), "2021-07-01")
    rows = CopulaTermsFile(file, manifest, read_bound="2021-07-01").rows()
    assert len(rows) == 120 and rows[0]["origin_date"] == "2020-01-06"


def test_the_terms_file_refuses_a_later_bound_a_late_row_and_a_wrong_sha(tmp_path):
    file, manifest = write_terms(tmp_path / "later", disagreeing_rows()[:5], "2020-04-01")
    with pytest.raises(ValueError, match="2020-04-01"):
        CopulaTermsFile(file, manifest, read_bound="2020-01-01")
    late = [{**r, "origin_date": "2020-01-02"} for r in disagreeing_rows()[:1]]
    file, manifest = write_terms(tmp_path / "late", late, "2020-01-01")
    with pytest.raises(ValueError, match="2020-01-02"):
        CopulaTermsFile(file, manifest, read_bound="2020-01-01")
    file, manifest = write_terms(tmp_path / "sha", disagreeing_rows()[:5], "2021-07-01")
    doc = json.loads(manifest.read_text())
    manifest.write_text(json.dumps({**doc, "sha256": "0" * 64}))
    with pytest.raises(ValueError, match="sha256"):
        CopulaTermsFile(file, manifest, read_bound="2021-07-01")
    with pytest.raises(TypeError):
        CopulaTermsFile(file, manifest)  # pylint: disable=missing-kwoa


# 3. The primary term through the stages ------------------------------------------------------------

BLOCKS = {"block_sessions": 2, "gap_sessions": 0, "blocks_per_period": 2}
COMPARISONS = [{"key": "gaussian", "candidate": "gaussian", "control": "independence"},
               {"key": "t30", "candidate": "t30", "control": "gaussian"},
               {"key": "t10", "candidate": "t10", "control": "gaussian"},
               {"key": "t5", "candidate": "t5", "control": "gaussian"}]


def confirm_params(tmp_path, term):
    return {"term": term, "blocks": BLOCKS,
            "ladder": {"n_boot": 1599, "seed": 7, "alpha_family": 0.05, "resolution_factor": 20},
            "comparisons": COMPARISONS, "ledger": {"path": str(tmp_path / "ledger.jsonl"), "family": "copula-c"},
            "lineage_overlap": LINEAGE, "verdict": str(tmp_path / "verdict.json"), "band": 10}


def screen_params(tmp_path, term):
    return {"term": term, "blocks": BLOCKS, "registry": str(tmp_path / "attempts.jsonl"),
            "candidates": [{"id": "independence", "settings": {"family": "independence"}},
                           {"id": "gaussian", "settings": {"family": "gaussian"}}],
            "context": {"window": "2019H2", "epsilon": 1e-6, "band": 10, "zeta": 2, "recipe_sha256": "c" * 64}}


def ctx(tmp_path):
    return NodeContext(name="copula", asof="2021-07-01", run_dir=str(tmp_path))


def _terms(tmp_path):
    file, manifest = write_terms(tmp_path / "terms", disagreeing_rows(), "2021-07-01")
    return CopulaTermsFile(file, manifest, read_bound="2021-07-01").rows()


def test_confirm_on_full_promotes_and_records_the_term(tmp_path):
    out = CopulaConfirm("confirm", confirm_params(tmp_path / "full", "full")).run(ctx(tmp_path), {"terms": _terms(tmp_path)})
    verdict = out["verdict"]
    assert verdict["keys"]["gaussian"]["passes"] and verdict["outcome"] == "promotion on development evidence"
    assert verdict["term"] == "full"
    assert json.loads((tmp_path / "full" / "verdict.json").read_text()) == verdict


def test_confirm_on_pair_keeps_the_control(tmp_path):
    out = CopulaConfirm("confirm", confirm_params(tmp_path / "pair", "pair")).run(ctx(tmp_path), {"terms": _terms(tmp_path)})
    verdict = out["verdict"]
    assert not verdict["keys"]["gaussian"]["passes"] and list(verdict["keys"]) == ["gaussian"]
    assert verdict["outcome"] == "control kept" and verdict["family"] == "independence"
    assert verdict["term"] == "pair"


def test_the_screen_nominates_by_the_declared_term(tmp_path):
    rows = _terms(tmp_path)
    full = CopulaScreen("screen", screen_params(tmp_path / "f", "full")).run(ctx(tmp_path), {"terms": rows})
    pair = CopulaScreen("screen", screen_params(tmp_path / "p", "pair")).run(ctx(tmp_path), {"terms": rows})
    assert full["nomination"]["nominated"] == "gaussian"
    assert pair["nomination"]["nominated"] == "independence"
    attempts = [json.loads(line) for line in (tmp_path / "f" / "attempts.jsonl").read_text().splitlines()]
    assert {a["key"]["term"] for a in attempts} == {"full"} and {a["key"]["block"] for a in attempts} == {2}


@pytest.mark.parametrize("cls,params", [(CopulaConfirm, confirm_params), (CopulaScreen, screen_params)])
def test_a_node_without_term_or_with_an_unknown_param_refuses(tmp_path, cls, params):
    good = params(tmp_path, "full")
    with pytest.raises(ConfigError, match="term"):
        cls("stage", {k: v for k, v in good.items() if k != "term"})
    with pytest.raises(ConfigError, match="extra"):
        cls("stage", {**good, "extra": 1})


def test_the_stage_nodes_share_one_abstract_hook():
    assert copula._CopulaStage.decide.__isabstractmethod__
    with pytest.raises(TypeError):
        copula._CopulaStage("stage", {"term": "full", "blocks": BLOCKS})
    assert "term" in copula._CopulaStage._PARAMS
    assert set(dict(copula.NODE_KINDS)) == {"copula-screen", "copula-confirm"}


# 2. band_family -----------------------------------------------------------------------------------

def test_band_family_inside_and_outside_the_band():
    verdict = {"outcome": "promotion on development evidence", "family": "t10", "control": "gaussian", "band": 10}
    assert band_family(verdict, 10) == "t10" and band_family(verdict, 11) == "gaussian"
    with pytest.raises(ValueError):
        band_family(verdict, -1)


# 9. Real Julia ------------------------------------------------------------------------------------

def _julia():
    found = shutil.which("julia") or os.path.expanduser("~/.local/bin/julia")
    return found if os.path.exists(found) else None


def _seeded_record(directory):
    """61 sessions over 2019Q1 to 2020Q1, two cells, seeded PITs; every row settles the next session."""
    import random
    rng = random.Random(20261129)
    calendar = []
    for start, count in [((2019, 1), 15), ((2019, 4), 15), ((2019, 7), 15), ((2019, 10), 15), ((2020, 1), 1)]:
        first = datetime.date(start[0], start[1], 2)
        calendar += [(first + datetime.timedelta(days=i)).isoformat() for i in range(count)]
    rows = []
    for a in range(1, 61):
        z = rng.gauss(0, 1)
        for g in (1, 2):
            mixed = 0.8 * z + 0.6 * rng.gauss(0, 1)
            pit = min(max(0.5 * (1 + math.erf(mixed / math.sqrt(2))), 1e-4), 1 - 1e-4)
            rows.append((a, g, pit, a + 1))
    return write_record(directory, read_bound="2020-04-01", sessions=range(1, 62), rows=rows, calendar=calendar)


def _terms_run(tmp_path, record, julia):
    base = _terms_base(tmp_path)
    base["settings"] = {
        "record": None, "sessions": {"origin_before": 61, "known_through": 61}, "cells": ["A", "B"],
        "folds": [{"id": 1, "fit_cutoff": 8, "score_cutoff": 61}],
        "candidates": [{"id": cid, "family": {"id": cid}, "min_overlap": 2, "shrinkage": 0.2, "eigen_floor": 0.01,
                        "overlap_pseudocount": 0, "df_grid": [4, 8], "epsilon": 1e-6, "score_pairs": [["A", "B"]]}
                       for cid in ("independence", "gaussian")],
        "exceedance": {"levels": [0.1], "draws": 200, "seed": 11}}
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "terms.json"
    path.write_text(json.dumps(terms_config(base, record, "2020-04-01")))
    assert JuliaRun(path, executable=julia).run(timeout=1800) == 0
    out = tmp_path / "out"
    rows = CopulaTermsFile(out / "copula_terms.arrow", out / "copula_terms.json", read_bound="2020-04-01").rows()
    params = {"term": "full", "blocks": BLOCKS,
              "ladder": {"n_boot": 399, "seed": 7, "alpha_family": 0.05, "resolution_factor": 20},
              "comparisons": [{"key": "gaussian", "candidate": "gaussian", "control": "independence"}],
              "ledger": {"path": str(tmp_path / "ledger.jsonl"), "family": "copula-c"},
              "lineage_overlap": LINEAGE, "verdict": str(tmp_path / "verdict.json"), "band": 10}
    CopulaConfirm("confirm", params).run(ctx(tmp_path), {"terms": rows})
    return (tmp_path / "verdict.json").read_bytes()


@pytest.mark.skipif(_julia() is None, reason="julia is not installed")
def test_a_seeded_record_through_copula_terms_reproduces_its_verdict(tmp_path):
    julia = _julia()
    record = _seeded_record(tmp_path / "record")
    first = _terms_run(tmp_path / "first", record, julia)
    second = _terms_run(tmp_path / "second", record, julia)
    assert first == second
    assert json.loads(first)["term"] == "full"


def test_the_seeded_record_layout_reads_in_python(tmp_path):
    record = _seeded_record(tmp_path / "record")
    rows = ChainRecordFile(record["path"], record["sha256"], read_bound="2020-04-01", through=61).rows()
    assert len(rows) == 120 and copy.deepcopy(rows[0])["appended_at"] == 2


# RankRecord (ADR-0331 amendment 2, decision 1) -----------------------------------------------------

RANK_PARAMS = {"cells": ["A", "B", "C"], "start": "2019-01-01", "train_before": "2019-03-01",
               "score_before": "2019-04-01", "min_history": 5, "session_quorum": 0.5,
               "config_hash": "c" * 64, "declaration_hash": "d" * 64}


def _weekdays(first, last):
    """The weekdays in [first, last], ISO."""
    day, out = datetime.date.fromisoformat(first), []
    while day.isoformat() <= last:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day += datetime.timedelta(days=1)
    return out


DAYS = _weekdays("2019-01-02", "2019-03-29")


def _book(seed=20261208, names=("A", "B", "C"), days=DAYS):
    """Seeded positive closes, one per weekday per name; prices rounded so some returns tie."""
    import random
    rng = random.Random(seed)
    book = {}
    for name in names:
        price, series = 100.0, []
        for day in days:
            price = round(price * math.exp(rng.gauss(0, 0.02)), 1)
            series.append((day, price))
        book[name] = series
    return book


def _rank_record(**edits):
    return copula.RankRecord({**RANK_PARAMS, **edits})


def _segment_rows(result):
    """The decoded rows of every segment of a written record, in index order."""
    index = json.loads(pathlib.Path(result["record"]["path"]).read_text())
    rows = []
    for segment in index["segments"]:
        path = pathlib.Path(result["record"]["path"]).parent / segment["file"]
        rows += pa.ipc.open_file(pa.memory_map(str(path))).read_all().to_pylist()
    return index, rows


def _returns(series):
    """{date: ln(S[t]/S[t-1])} over consecutive entries of one entity's (date, close) list."""
    return {day: math.log(close / prev) for (_, prev), (day, close) in zip(series, series[1:])}


@pytest.mark.parametrize("edits", [
    {"start": "2019-03-01"}, {"train_before": "2019-04-02"}, {"score_before": "2024-01-02",
                                                               "train_before": "2023-12-01"},
    {"start": "2019-13-01"}, {"cells": []}, {"cells": ["A", "A"]}, {"cells": ["A", ""]}, {"cells": "AB"},
    {"session_quorum": 0}, {"session_quorum": 1.5}, {"session_quorum": True}, {"session_quorum": float("nan")},
    {"min_history": 1}, {"min_history": 5.0}, {"min_history": True},
    {"config_hash": "x"}, {"declaration_hash": "D" * 64}, {"extra": 1}])
def test_rank_record_refuses_bad_params(edits):
    with pytest.raises(ValueError):
        _rank_record(**edits)


def test_rank_record_refuses_a_missing_param_and_allows_no_held_out_days():
    with pytest.raises(ValueError, match="min_history"):
        copula.RankRecord({k: v for k, v in RANK_PARAMS.items() if k != "min_history"})
    _rank_record(train_before="2019-04-01")


@pytest.mark.parametrize("mutate,match", [
    (lambda b: {**b, "Z": b["A"]}, "Z"),
    (lambda b: {**b, "A": b["A"][:3] + [b["A"][2]] + b["A"][3:]}, "twice"),
    (lambda b: {**b, "A": [b["A"][1], b["A"][0]] + b["A"][2:]}, "increas"),
    (lambda b: {**b, "A": b["A"][:-1] + [(b["A"][-1][0], float("nan"))]}, "finite"),
    (lambda b: {**b, "A": b["A"][:-1] + [(b["A"][-1][0], float("inf"))]}, "finite"),
    (lambda b: {**b, "A": b["A"][:-1] + [(b["A"][-1][0], 0.0)]}, "positive"),
    (lambda b: {**b, "A": b["A"][:-1] + [(b["A"][-1][0], -3.0)]}, "positive"),
    (lambda b: {**b, "A": b["A"][:-1] + [(b["A"][-1][0], True)]}, "finite"),
    (lambda b: {**b, "A": [("2018-12-31", 99.0)] + b["A"]}, "2018-12-31"),
    (lambda b: {**b, "A": b["A"] + [("2019-04-01", 99.0)]}, "2019-04-01"),
    (lambda b: {**b, "A": b["A"] + [("2019-04-01x", 99.0)]}, "YYYY-MM-DD"),
    (lambda b: {"A": b["A"]}, "fewer than 2"),
    (lambda b: {}, "no session"),
])
def test_rank_record_write_refuses_and_writes_nothing(tmp_path, mutate, match):
    target = tmp_path / "record"
    with pytest.raises(ValueError, match=match):
        _rank_record().write(target, mutate(_book()))
    assert list(tmp_path.iterdir()) == []


def test_rank_record_refuses_an_existing_target_and_leaves_it(tmp_path):
    target = tmp_path / "record"
    target.mkdir()
    (target / "keep.txt").write_text("mine")
    with pytest.raises(ValueError, match="exists"):
        _rank_record().write(target, _book())
    assert [p.name for p in target.iterdir()] == ["keep.txt"] and len(list(tmp_path.iterdir())) == 1


def test_a_crash_mid_write_leaves_nothing(tmp_path, monkeypatch):
    calls = []

    def failing(path, table):
        calls.append(path)
        if len(calls) == 3:
            raise OSError("disk full")
        return real(path, table)

    real = copula.write_arrow_file
    monkeypatch.setattr(copula, "write_arrow_file", failing)
    with pytest.raises(OSError, match="disk full"):
        _rank_record().write(tmp_path / "record", _book())
    assert len(calls) == 3 and list(tmp_path.iterdir()) == []


def test_the_record_reads_in_chain_record_file_and_passes_the_launcher(tmp_path):
    result = _rank_record().write(tmp_path / "record", _book())
    assert set(result) == {"record", "roster", "score_pairs", "absent", "off_calendar", "lost_returns"}
    assert result["roster"] == ["A", "B", "C"] and result["absent"] == {} and result["off_calendar"] == {}
    assert result["score_pairs"] == [["A", "B"], ["A", "C"], ["B", "C"]] and result["lost_returns"] == {}
    index, rows = _segment_rows(result)
    sessions = len(index["sessions"])
    assert [e["date"] for e in index["sessions"]] == DAYS and [e["session"] for e in index["sessions"]] == \
        list(range(1, sessions + 1))
    assert index["read_bound"] == "2019-04-01" and index["seal"] == DEVELOPMENT_SEAL
    assert index["cells"] == ["A", "B", "C"] and index["map_segments"] == []
    assert index["date_range"] == {"min": DAYS[0], "max": DAYS[-1]}
    assert (index["config_hash"], index["declaration_hash"]) == ("c" * 64, "d" * 64)
    assert [s["session"] for s in index["segments"]] == list(range(2, sessions + 1))
    read = ChainRecordFile(result["record"]["path"], result["record"]["sha256"], read_bound="2019-04-01",
                           through=sessions).rows()
    assert read == rows and len(rows) == 3 * (sessions - 1)
    assert all(r["a"] == r["appended_at"] and r["u"] == r["w"] and 0 < r["u"] < 1 and r["g"] in (1, 2, 3)
               for r in rows)
    path = tmp_path / "run.json"
    path.write_text(json.dumps(terms_config(_terms_base(tmp_path), result["record"], "2019-04-01")))
    problems = JuliaRun(path, executable=str(tmp_path / "no-julia-here")).problems()
    assert not [p for p in problems if p.startswith("boundary.files.record")], problems


def test_the_helper_write_record_keeps_the_rank_record_layout(tmp_path):
    result = _rank_record().write(tmp_path / "record", _book())
    index, _ = _segment_rows(result)
    first = pathlib.Path(result["record"]["path"]).parent / index["segments"][0]["file"]
    assert pa.ipc.open_file(pa.memory_map(str(first))).schema == RECORD_SCHEMA
    helper = json.loads(pathlib.Path(write_record(tmp_path / "helper")["path"]).read_text())
    assert set(helper) == set(index)


def test_the_record_file_names_are_dskitchains():
    source = (CHAIN_PACKAGE / "src" / "record.jl").read_text()
    assert f'const RECORD_INDEX = "{copula.RECORD_INDEX}"' in source
    assert f'const RECORD_TABLE = "{copula.RECORD_TABLE}"' in source
    assert '"' + copula.RECORD_SEGMENT.format(session="$(tick.next)") + '"' in source


def _julia_body(source, opener):
    """The text of the Julia function that starts at ``opener``, up to its closing ``end`` line."""
    start = source.index(opener)
    return source[start:source.index("\nend\n", start)]


def test_the_index_keys_and_columns_are_dskitchains(tmp_path):
    import re
    record = (CHAIN_PACKAGE / "src" / "record.jl").read_text()
    result = _rank_record().write(tmp_path / "record", _book())
    index, _ = _segment_rows(result)
    keys = set(re.findall(r'"(\w+)" =>', _julia_body(record, "function index_doc(")))
    assert set(index) == keys - {"min", "max", "session", "date"}
    assert set(index["date_range"]) == {"min", "max"} and set(index["sessions"][0]) == {"session", "date"}
    segment_keys = re.search(r"segment_doc\(s::Segment\) = Dict\{String,Any\}\((.*)\)\n", record).group(1)
    assert set(index["segments"][0]) == set(re.findall(r'"(\w+)" =>', segment_keys))
    update = (CHAIN_PACKAGE / "src" / "steps_update.jl").read_text()
    appended = re.search(r"append!\(writable\(view, names\.record\), \((.*)\)\)\n", update).group(1)
    added = _julia_body(record, "function record_columns(")
    columns = re.findall(r"(\w+)=", appended) + re.findall(r"\((\w+)=fill\(", added)
    first = pathlib.Path(result["record"]["path"]).parent / index["segments"][0]["file"]
    assert pa.ipc.open_file(pa.memory_map(str(first))).schema.names == columns


def test_the_record_directory_mode_follows_the_umask(tmp_path):
    result = _rank_record().write(tmp_path / "record", _book())
    plain = tmp_path / "plain"
    plain.mkdir()
    assert pathlib.Path(result["record"]["path"]).parent.stat().st_mode == plain.stat().st_mode


def test_training_ranks_are_mid_ranks_and_the_odd_median_is_one_half(tmp_path):
    days = _weekdays("2019-01-02", "2019-01-14")  # 9 days: 6 training (5 returns), 3 held out
    steps = [0.01, -0.02, 0.03, 0.005, -0.01, 0.02, -0.03, 0.0]
    closes = [100.0]
    for step in steps:
        closes.append(closes[-1] * math.exp(step))
    book = {name: list(zip(days, closes)) for name in ("A", "B")}
    result = _rank_record(cells=["A", "B"], train_before="2019-01-10", score_before="2019-01-15",
                          min_history=3).write(tmp_path / "record", book)
    _, rows = _segment_rows(result)
    ranks = {r["a"]: r["u"] for r in rows if r["g"] == 1}
    returns = list(_returns(book["A"]).values())
    training = returns[:5]
    expected = [(r - 0.5) / 5 for r in average_ranks(training)]
    assert [ranks[s] for s in range(2, 7)] == pytest.approx(expected)
    assert sorted(ranks[s] for s in range(2, 7))[2] == pytest.approx(0.5)
    for session, y in zip(range(7, 10), returns[5:]):
        assert ranks[session] == pytest.approx((average_ranks(training + [y])[-1] - 0.5) / 6)


def test_tied_zero_returns_sit_mid_block_on_both_sides(tmp_path):
    days = _weekdays("2019-01-02", "2019-01-10")  # 7 days: 6 training (5 returns), 1 held out
    closes = [100.0, 100.0, 100.0, 101.0, 101.0, 101.0, 101.0]
    other = [100.0, 101.0, 99.0, 102.0, 100.0, 98.0, 97.0]
    book = {"A": list(zip(days, closes)), "B": list(zip(days, other))}
    result = _rank_record(cells=["A", "B"], train_before="2019-01-10", score_before="2019-01-11",
                          min_history=3).write(tmp_path / "record", book)
    _, rows = _segment_rows(result)
    ranks = [r["u"] for r in sorted(rows, key=lambda r: r["a"]) if r["g"] == 1]
    # Training: four zeros share ranks 1..4 (mean 2.5), the rise is 5: (2.5-0.5)/5, (5-0.5)/5.
    assert ranks[:5] == pytest.approx([0.4, 0.4, 0.9, 0.4, 0.4])
    # Held out zero: five zeros of six share ranks 1..5 (mean 3): (3-0.5)/6.
    assert ranks[5] == pytest.approx(2.5 / 6)


def test_the_held_out_rank_is_average_ranks_over_training_plus_the_day():
    import random
    rng = random.Random(7)
    for _ in range(200):
        training = [round(rng.gauss(0, 1), 1) for _ in range(rng.randint(1, 30))]
        y = round(rng.gauss(0, 1), 1) if rng.random() < 0.7 else rng.choice(training)
        expected = (average_ranks(training + [y])[-1] - 0.5) / (len(training) + 1)
        assert copula.RankRecord._held_out_rank(sorted(training), y) == pytest.approx(expected)


def test_held_out_ranks_match_average_ranks_on_the_seeded_book(tmp_path):
    book = _book()
    result = _rank_record().write(tmp_path / "record", book)
    index, rows = _segment_rows(result)
    dated = {e["session"]: e["date"] for e in index["sessions"]}
    for g, name in enumerate(result["roster"], 1):
        returns = _returns(book[name])
        training = [r for day, r in returns.items() if day < "2019-03-01"]
        for row in rows:
            if row["g"] != g:
                continue
            y = returns[dated[row["a"]]]
            sample = training if dated[row["a"]] < "2019-03-01" else training + [y]
            ranks = average_ranks(sample)
            position = sample.index(y) if sample is training else len(sample) - 1
            assert row["u"] == pytest.approx((ranks[position] - 0.5) / len(sample))


def test_a_changed_held_out_value_leaves_training_ranks_roster_and_pairs(tmp_path):
    book = _book()
    changed = {**book, "A": book["A"][:-2] + [(book["A"][-2][0], book["A"][-2][1] * 3)] + book["A"][-1:]}
    first = _rank_record().write(tmp_path / "first", book)
    second = _rank_record().write(tmp_path / "second", changed)
    index, rows_first = _segment_rows(first)
    _, rows_second = _segment_rows(second)
    held = min(e["session"] for e in index["sessions"] if e["date"] >= "2019-03-01")
    assert [r for r in rows_first if r["a"] < held] == [r for r in rows_second if r["a"] < held]
    assert rows_first != rows_second
    for key in ("roster", "score_pairs", "absent"):
        assert first[key] == second[key]


def _near_quorum_book():
    """A, B and C every weekday, except that C misses 2019-01-15 (2 of 3 live cells there)."""
    book = _book()
    return {**book, "C": [p for p in book["C"] if p[0] != "2019-01-15"]}


def _training_part(result):
    """The sessions dated before train_before and the rows at those sessions."""
    index, rows = _segment_rows(result)
    dated = [e for e in index["sessions"] if e["date"] < RANK_PARAMS["train_before"]]
    sessions = {e["session"] for e in dated}
    return dated, [r for r in rows if r["a"] in sessions]


def test_a_held_out_only_entity_leaves_training_sessions_rows_and_roster(tmp_path):
    base = _near_quorum_book()
    late = {**base, "D": [p for p in _book(names=("D",))["D"] if p[0] >= RANK_PARAMS["train_before"]]}
    plain = _rank_record(session_quorum=0.6).write(tmp_path / "plain", base)
    added = _rank_record(cells=["A", "B", "C", "D"], session_quorum=0.6).write(tmp_path / "added", late)
    assert "2019-01-15" in [e["date"] for e in _training_part(plain)[0]]
    assert _training_part(added) == _training_part(plain)
    assert added["roster"] == plain["roster"] and added["score_pairs"] == plain["score_pairs"]


def test_a_cell_whose_values_stopped_does_not_count_toward_later_quorums(tmp_path):
    base = _near_quorum_book()
    stale = {**base, "E": _book(names=("E",))["E"][:3]}
    plain = _rank_record(session_quorum=0.6).write(tmp_path / "plain", base)
    result = _rank_record(cells=["A", "B", "C", "E"], session_quorum=0.6).write(tmp_path / "stale", stale)
    assert "2019-01-15" in [e["date"] for e in _segment_rows(result)[0]["sessions"]]
    assert result["roster"] == plain["roster"]


def test_absent_cells_are_listed_with_their_reason(tmp_path):
    book = {**_book(), "E": _book(names=("E",))["E"][:4]}
    result = _rank_record(cells=["A", "B", "C", "D", "E"]).write(tmp_path / "record", book)
    assert result["roster"] == ["A", "B", "C"]
    assert set(result["absent"]) == {"D", "E"}
    assert "no values" in result["absent"]["D"] and "3" in result["absent"]["E"]
    index, rows = _segment_rows(result)
    assert index["cells"] == ["A", "B", "C"] and {r["g"] for r in rows} == {1, 2, 3}


def test_a_stray_single_entity_date_is_dropped_and_costs_no_one_a_return(tmp_path):
    book = _book()
    stray = {**book, "A": book["A"][:3] + [("2019-01-05", 50.0)] + book["A"][3:]}
    plain = _rank_record().write(tmp_path / "plain", book)
    result = _rank_record().write(tmp_path / "stray", stray)
    assert result["off_calendar"] == {"A": ["2019-01-05"]} and result["lost_returns"] == {}
    assert _segment_rows(result)[1] == _segment_rows(plain)[1]


def test_a_gap_costs_its_entity_two_returns_and_nothing_is_filled(tmp_path):
    book = _book()
    gap = {**book, "A": book["A"][:10] + book["A"][11:]}
    result = _rank_record().write(tmp_path / "record", gap)
    assert result["lost_returns"] == {"A": 2}
    index, rows = _segment_rows(result)
    assert len([r for r in rows if r["g"] == 1]) == len(DAYS) - 1 - 2
    missing = {11, 12}  # the sessions of DAYS[10] and DAYS[11]
    assert not [r for r in rows if r["g"] == 1 and r["a"] in missing]
    assert len(index["sessions"]) == len(DAYS)


def test_score_pairs_need_min_history_shared_training_returns(tmp_path):
    book = _book()
    training = [d for d in DAYS if d < "2019-03-01"]
    late = len(training) - 8
    sparse = {**book, "B": book["B"][:9], "C": book["C"][late:]}
    result = _rank_record().write(tmp_path / "record", sparse)
    assert result["roster"] == ["A", "B", "C"]
    assert result["score_pairs"] == [["A", "B"], ["A", "C"]]


def test_the_session_quorum_dates_sessions_and_a_session_without_rows_has_no_segment(tmp_path):
    book = _book()
    # Only A has values on DAYS[2:4], with B and C live: 1 of 3 is below quorum 0.5, so they are not sessions.
    gap = {**book, "B": book["B"][:2] + book["B"][4:], "C": book["C"][:2] + book["C"][4:]}
    result = _rank_record().write(tmp_path / "record", gap)
    assert result["off_calendar"] == {"A": DAYS[2:4]}
    index, _ = _segment_rows(result)
    assert [e["date"] for e in index["sessions"]] == DAYS[:2] + DAYS[4:]
    assert 1 not in [s["session"] for s in index["segments"]]
    # B and C not yet live on the first two days: A alone is all the live cells, so those are sessions.
    late = {**book, "B": book["B"][2:], "C": book["C"][2:]}
    early = _rank_record().write(tmp_path / "late", late)
    assert early["off_calendar"] == {} and _segment_rows(early)[0]["sessions"][0] == {"session": 1, "date": DAYS[0]}


@pytest.mark.skipif(_julia() is None, reason="julia is not installed")
def test_dskitchain_read_record_reads_the_rank_record(tmp_path):
    import subprocess
    result = _rank_record().write(tmp_path / "record", _book())
    index, rows = _segment_rows(result)
    directory = pathlib.Path(result["record"]["path"]).parent
    script = (f'using DskitChain; rows = DskitChain.read_record({json.dumps(str(directory))}; '
              f'sha256={json.dumps(result["record"]["sha256"])}, read_bound="2019-04-01", '
              f'through={len(index["sessions"])}); '
              f'recs = DskitChain.records_from(rows, {json.dumps(index["cells"])}); '
              'println(length(recs)); println(sum(r.pit for r in recs)); '
              'println(join(sort(unique([r.coordinate for r in recs])), ","))')
    out = subprocess.run([_julia(), f"--project={CHAIN_PACKAGE}", "--threads=1", "-e", script],
                         capture_output=True, text=True, timeout=1800, check=True).stdout.split()
    assert int(out[0]) == len(rows)
    assert float(out[1]) == pytest.approx(sum(r["w"] for r in rows), rel=1e-12)
    assert out[2] == "A,B,C"



JULIA_RANK_FIXTURE = CHAIN_PACKAGE / "test" / "fixtures" / "rank_record" / copula.RECORD_INDEX


def _fixture_book(days, seed=20261208):
    """The Julia fixture's closes: B follows A in part so the pair is dependent; C misses day 10."""
    import random
    rng = random.Random(seed)
    names = RANK_PARAMS["cells"]
    book, prices = {name: [] for name in names}, {name: 100.0 for name in names}
    for i, day in enumerate(days):
        common = rng.gauss(0, 0.02)
        steps = {"A": common, "B": 0.7 * common + rng.gauss(0, 0.012), "C": rng.gauss(0, 0.02)}
        for name in names:
            prices[name] = round(prices[name] * math.exp(steps[name]), 2)
            if not (name == "C" and i == 10):
                book[name].append((day, prices[name]))
    return book


def test_the_julia_rank_record_fixture_is_rank_records_output(tmp_path):
    # the Julia tests' fixture: the book over its 33 sessions, held out from 2019-02-01
    pinned, pinned_rows = _segment_rows({"record": {"path": str(JULIA_RANK_FIXTURE)}})
    days = [e["date"] for e in pinned["sessions"]]
    assert days == DAYS[:len(days)]
    result = _rank_record(train_before="2019-02-01", score_before=pinned["read_bound"]).write(
        tmp_path / "record", _fixture_book(days))
    written, rows = _segment_rows(result)
    assert rows == pinned_rows

    def unhashed(index):
        """The index with its segment bytes' sha256 left out (they follow the pyarrow version)."""
        return {**index, "segments": [{k: v for k, v in s.items() if k != "sha256"} for s in index["segments"]]}

    assert unhashed(written) == unhashed(pinned)


# RankRecord.training_ranks and CopulaDrawsFile (ADR-0331 amendment 2, slice 5) ---------------------

def test_training_ranks_is_the_record_s_rank_rule_on_one_sample():
    sample = [0.01, -0.02, 0.0, 0.0, 0.03]
    assert copula.RankRecord.training_ranks(sample) == pytest.approx(
        [(r - 0.5) / len(sample) for r in average_ranks(sample)])
    assert copula.RankRecord.training_ranks([0.0, 1.0, -1.0]) == pytest.approx([0.5, 5 / 6, 1 / 6])
    with pytest.raises(ValueError, match="empty"):
        copula.RankRecord.training_ranks([])


DRAWS_CELLS = ["A", "B", "C"]


def write_scenarios(directory, table="copula_draws", read_bound="2020-01-01", count=4, rows=None, **manifest):
    """Write a scenario table and manifest as DskitChain's copula_scenarios does; return (file, manifest)."""
    directory = pathlib.Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    field = "uniforms" if table == "copula_draws" else "values"
    width = count if table == "copula_draws" else len(DRAWS_CELLS)
    if rows is None:
        rows = [[(i + 1) / (width + 1) for i in range(width)] for _ in DRAWS_CELLS]
        if table == "copula_dispersion":
            rows = [[1.0 if i == j else 0.25 for j in range(width)] for i in range(width)]
    schema = pa.schema([("coordinate", pa.string()), (field, pa.list_(pa.float64()))])
    file = directory / f"{table}.arrow"
    sha = _arrow(file, {"coordinate": manifest.pop("coordinates", DRAWS_CELLS), field: rows}, schema)
    doc = {"table": table, "file": file.name, "sha256": sha, "rows": len(rows), "record_index_sha256": "a" * 64,
           "read_bound": read_bound, "seal": DEVELOPMENT_SEAL, "cells": DRAWS_CELLS, "cutoff": 9, "seed": 1,
           "count": count, "candidate": "t5-s0.1", "df": 5, "family": {"id": "fixed", "df": 5},
           "effective_shrinkage": 0.1, "raw_eigenmin": 0.5, **manifest}
    (directory / f"{table}.json").write_text(json.dumps(doc))
    return file, directory / f"{table}.json"


def _draws(file, manifest, **over):
    args = {"read_bound": "2020-01-01", "candidate": "t5-s0.1", "record_sha256": "a" * 64, **over}
    return copula.CopulaDrawsFile(file, manifest, **args)


@pytest.mark.parametrize("table", ["copula_draws", "copula_dispersion"])
def test_the_draws_file_reads_both_tables_in_cells_order(tmp_path, table):
    file, manifest = write_scenarios(tmp_path, table)
    got = _draws(file, manifest)
    assert got.table == table and got.coordinates == DRAWS_CELLS
    assert got.matrix.shape == ((3, 4) if table == "copula_draws" else (3, 3))
    assert got.by_coordinate()["B"].tolist() == got.matrix[1].tolist()
    assert got.manifest["candidate"] == "t5-s0.1"


def test_the_draws_file_shares_the_terms_file_check(tmp_path):
    file, manifest = write_scenarios(tmp_path / "later", read_bound="2020-04-01")
    with pytest.raises(ValueError, match="2020-04-01"):
        _draws(file, manifest)
    file, manifest = write_scenarios(tmp_path / "sha")
    manifest.write_text(json.dumps({**json.loads(manifest.read_text()), "sha256": "0" * 64}))
    with pytest.raises(ValueError, match="sha256"):
        _draws(file, manifest)
    with pytest.raises(ValueError, match="read_bound"):
        _draws(*write_scenarios(tmp_path / "none"), read_bound=None)


@pytest.mark.parametrize("edit, match", [
    (dict(table="copula_terms"), "table"),
    (dict(rows=[[0.2, 0.4, 0.6, 0.8]] * 2 + [[0.2, 0.4, 0.6]]), "length"),
    (dict(rows=[[0.2, 0.4, 0.6, 1.0]] + [[0.2, 0.4, 0.6, 0.8]] * 2), r"\(0, 1\)"),
    (dict(rows=[[0.2, 0.4, 0.6, 0.0]] + [[0.2, 0.4, 0.6, 0.8]] * 2), r"\(0, 1\)"),
    (dict(rows=[[0.2, 0.4, 0.6, float("nan")]] + [[0.2, 0.4, 0.6, 0.8]] * 2), r"\(0, 1\)"),
    (dict(rows=[[0.2, 0.4, 0.6, None]] + [[0.2, 0.4, 0.6, 0.8]] * 2), "null"),
    (dict(coordinates=["B", "A", "C"]), "cells"),
    (dict(candidate="gaussian-s0.1"), "candidate"),
    (dict(record_index_sha256="b" * 64), "record"),
])
def test_the_draws_file_refuses_every_matrix_row(tmp_path, edit, match):
    table = edit.pop("table", "copula_draws")
    if table == "copula_terms":
        file, manifest = write_scenarios(tmp_path)
        manifest.write_text(json.dumps({**json.loads(manifest.read_text()), "table": table}))
    else:
        file, manifest = write_scenarios(tmp_path, table, **edit)
    with pytest.raises(ValueError, match=match):
        _draws(file, manifest)


def test_a_dispersion_that_is_not_square_or_finite_refuses(tmp_path):
    file, manifest = write_scenarios(tmp_path / "a", "copula_dispersion", rows=[[1.0, 0.2]] * 3)
    with pytest.raises(ValueError, match="length"):
        _draws(file, manifest)
    rows = [[1.0, 0.2, float("inf")], [0.2, 1.0, 0.1], [0.1, 0.1, 1.0]]
    file, manifest = write_scenarios(tmp_path / "b", "copula_dispersion", rows=rows)
    with pytest.raises(ValueError, match="finite"):
        _draws(file, manifest)
