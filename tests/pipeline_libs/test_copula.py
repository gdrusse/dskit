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
