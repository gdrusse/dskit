"""The batch launcher of ADR-0328 amendment 2: identity, the bound rules, plan, run.

Nothing here needs Julia but the last test, which is skipped without it. Every refusal is
checked twice: ``problems()`` names it and ``run`` returns 3 without starting a process (the
executable is a path that would fail loudly if it were ever started). Dates near the seal are
built from the imported ``DEVELOPMENT_SEAL``, never typed.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time

import pytest

from dskit.pipeline.base import config_hash
from dskit.pipeline.document import DOC_NON_IDENTITY_SECTIONS
from dskit.pipeline.libs import jump
from dskit.pipeline.libs.jump import JuliaRun, JuliaWorker
from dskit.pipeline.method_blocks import DEVELOPMENT_SEAL

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHAIN_PACKAGE = ROOT / "julia" / "DskitChain"
REFUSED = 3
ERROR = 1


class _Doc:
    """A plain document in the shape ``config_hash`` reads (the test's own wrapper)."""

    def __init__(self, obj):
        self.obj = obj

    def to_obj(self):
        return json.loads(json.dumps(self.obj))


def _day(text, days):
    return (datetime.date.fromisoformat(text) + datetime.timedelta(days=days)).isoformat()


def _sha(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def _manifest(directory, name, seal, largest, read_bound=None):
    body = {"seal": seal, "date_range": {"min": "2019-01-02", "max": largest}}
    if read_bound is not None:
        body["read_bound"] = read_bound
    path = directory / name
    path.write_text(json.dumps(body))
    return {"path": str(path), "sha256": _sha(path)}


def _config(tmp_path, **edits):
    doc = {
        "julia": {"project": str(CHAIN_PACKAGE), "module": "DskitChain"},
        "task": "describe",
        "boundary": {"read_bound": "2020-01-01", "files": {}},
        "outputs": {"root": str(tmp_path / "out")},
        "settings": {"zeta": 2},
    }
    for key, value in edits.items():
        doc[key] = value
    return doc


def _write(tmp_path, doc, name="run.json"):
    path = tmp_path / name
    path.write_text(json.dumps(doc))
    return path


def _never_started(tmp_path):
    """An executable that records it was started; a refused run must never create its mark."""
    mark = tmp_path / "started"
    script = tmp_path / "never.sh"
    script.write_text(f"#!/bin/sh\ntouch {mark}\n")
    script.chmod(0o755)
    return str(script), mark


def _assert_refused(tmp_path, doc, fragment):
    path = _write(tmp_path, doc)
    executable, mark = _never_started(tmp_path)
    run = JuliaRun(path, executable=executable)
    problems = run.problems()
    assert any(fragment in p for p in problems), problems
    assert run.run(timeout=30) == REFUSED
    assert not mark.exists()
    assert not (tmp_path / "out" / "launch.json").exists()


# --- 1. identity ------------------------------------------------------------------------

def test_identity_is_config_hash_of_the_plain_document(tmp_path):
    doc = _config(tmp_path)
    run = JuliaRun(_write(tmp_path, doc))
    assert run.identity() == config_hash(_Doc(doc), exclude=DOC_NON_IDENTITY_SECTIONS)


def test_notes_and_outputs_do_not_move_the_hash_and_a_setting_does(tmp_path):
    base = JuliaRun(_write(tmp_path, _config(tmp_path), "a.json")).identity()
    noted = _config(tmp_path, notes="why this run")
    noted["settings"]["notes"] = "nested notes too"
    assert JuliaRun(_write(tmp_path, noted, "b.json")).identity() == base
    moved = _config(tmp_path, outputs={"root": str(tmp_path / "elsewhere")})
    assert JuliaRun(_write(tmp_path, moved, "c.json")).identity() == base
    changed = _config(tmp_path, settings={"zeta": 3})
    assert JuliaRun(_write(tmp_path, changed, "d.json")).identity() != base


def test_value_hash_with_exclude_is_config_hash():
    from dskit.pipeline.base import value_hash
    doc = {"a": 1, "outputs": {"root": "x"}, "notes": "n"}
    assert value_hash(doc, exclude=DOC_NON_IDENTITY_SECTIONS) == config_hash(
        _Doc(doc), exclude=DOC_NON_IDENTITY_SECTIONS)
    assert value_hash(doc) == config_hash(_Doc(doc), exclude=())


# --- 2. refusals before any process -----------------------------------------------------

def test_an_unknown_top_level_key_refuses(tmp_path):
    _assert_refused(tmp_path, _config(tmp_path, schedule={}), "schedule")


def test_a_procedure_section_is_allowed_and_is_identity_material(tmp_path):
    base = JuliaRun(_write(tmp_path, _config(tmp_path, procedure={"term": "full"}), "a.json"))
    assert base._shape_problems() == []
    other = JuliaRun(_write(tmp_path, _config(tmp_path, procedure={"term": "pair"}), "b.json"))
    assert other.identity() != base.identity()


def test_a_missing_required_section_refuses(tmp_path):
    doc = _config(tmp_path)
    del doc["task"]
    _assert_refused(tmp_path, doc, "task")


def test_a_reference_whose_bytes_differ_refuses(tmp_path):
    data = tmp_path / "data.bin"
    data.write_bytes(b"one")
    doc = _config(tmp_path, chain={"declaration": {"path": str(data), "sha256": _sha(data)}})
    assert not JuliaRun(_write(tmp_path, doc)).problems()
    data.write_bytes(b"two")
    _assert_refused(tmp_path, doc, "sha256")


def test_a_missing_referenced_file_refuses(tmp_path):
    doc = _config(tmp_path, chain={"x": {"path": str(tmp_path / "absent"), "sha256": "0" * 64}})
    _assert_refused(tmp_path, doc, "absent")


def test_no_read_bound_refuses(tmp_path):
    _assert_refused(tmp_path, _config(tmp_path, boundary={"files": {}}), "read_bound")


def test_a_read_bound_past_the_seal_refuses(tmp_path):
    late = _day(DEVELOPMENT_SEAL, 1)
    _assert_refused(tmp_path, _config(tmp_path, boundary={"read_bound": late, "files": {}}),
                    "DEVELOPMENT_SEAL")


def test_a_read_bound_at_the_seal_passes(tmp_path):
    doc = _config(tmp_path, boundary={"read_bound": DEVELOPMENT_SEAL, "files": {}})
    assert JuliaRun(_write(tmp_path, doc)).problems() == []


def test_a_read_bound_that_is_not_a_date_refuses(tmp_path):
    _assert_refused(tmp_path, _config(tmp_path, boundary={"read_bound": "2020-1-1"}),
                    "read_bound")


def _bounded(tmp_path, run_bound, **manifest):
    ref = _manifest(tmp_path, "m.json", **manifest)
    return _config(tmp_path, boundary={"read_bound": run_bound, "files": {"forecasts": ref}})


def test_a_manifest_seal_past_the_seal_refuses(tmp_path):
    doc = _bounded(tmp_path, "2020-01-01", seal=_day(DEVELOPMENT_SEAL, 1), largest="2019-12-31")
    _assert_refused(tmp_path, doc, "seal")


def test_a_manifest_seal_below_the_read_bound_refuses(tmp_path):
    doc = _bounded(tmp_path, "2021-07-01", seal="2021-06-30", largest="2021-06-29")
    _assert_refused(tmp_path, doc, "seal")


def test_a_manifest_reaching_the_read_bound_refuses(tmp_path):
    doc = _bounded(tmp_path, "2021-07-01", seal="2021-07-01", largest="2021-07-01")
    _assert_refused(tmp_path, doc, "largest bounded date")


def test_a_manifest_written_under_a_later_bound_refuses(tmp_path):
    doc = _bounded(tmp_path, "2020-01-01", seal="2020-04-01", largest="2019-12-31",
                   read_bound="2020-04-01")
    _assert_refused(tmp_path, doc, "written under")


def test_a_manifest_under_the_same_or_an_earlier_bound_passes(tmp_path):
    for own in ("2021-07-01", "2021-04-01", None):
        doc = _bounded(tmp_path, "2021-07-01", seal="2021-07-01", largest="2021-06-30",
                       read_bound=own)
        assert JuliaRun(_write(tmp_path, doc)).problems() == [], own


def test_a_manifest_without_a_largest_date_refuses(tmp_path):
    path = tmp_path / "m.json"
    path.write_text(json.dumps({"seal": "2020-01-01"}))
    doc = _config(tmp_path, boundary={"read_bound": "2020-01-01",
                                      "files": {"t": {"path": str(path), "sha256": _sha(path)}}})
    _assert_refused(tmp_path, doc, "date_range")


def test_a_boundary_file_that_is_not_a_reference_refuses(tmp_path):
    doc = _config(tmp_path, boundary={"read_bound": "2020-01-01", "files": {"t": "m.json"}})
    _assert_refused(tmp_path, doc, "boundary.files.t")


def test_an_output_root_inside_the_repository_refuses(tmp_path):
    doc = _config(tmp_path, outputs={"root": str(ROOT / "runs" / "x")})
    path = _write(tmp_path, doc)
    run = JuliaRun(path, executable=_never_started(tmp_path)[0])
    assert any("inside the repository" in p for p in run.problems())
    assert run.run(timeout=30) == REFUSED
    assert not (ROOT / "runs" / "x").exists()


def test_a_module_name_that_is_not_an_identifier_refuses(tmp_path):
    _assert_refused(tmp_path, _config(tmp_path, julia={"project": str(CHAIN_PACKAGE),
                                                       "module": "a;b"}), "module")


def test_a_config_that_is_not_strict_json_refuses(tmp_path):
    path = tmp_path / "run.json"
    path.write_text('{"task": "a", "task": "b"}')
    assert any("JSON" in p for p in JuliaRun(path).problems())


def test_relative_paths_resolve_against_the_config_directory(tmp_path):
    (tmp_path / "data.bin").write_bytes(b"one")
    doc = _config(tmp_path, outputs={"root": "out"},
                  chain={"x": {"path": "data.bin", "sha256": _sha(tmp_path / "data.bin")}})
    run = JuliaRun(_write(tmp_path, doc))
    assert run.problems() == []
    assert run.output_root() == tmp_path / "out"


# --- 3. plan without Julia --------------------------------------------------------------

def test_plan_needs_no_julia(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", "")
    path = _write(tmp_path, _config(tmp_path))
    plan = JuliaRun(path).plan()
    assert plan["problems"] == []
    assert plan["hash"] == JuliaRun(path).identity()
    command = plan["command"]
    assert command[-2:] == [str(path.resolve()), plan["hash"]]
    assert command[-3] == "--"
    assert command[:2] == [jump.JULIA_EXECUTABLE, "--startup-file=no"]
    assert command[2] == f"--project={CHAIN_PACKAGE}"
    assert command[3:5] == ["-e", "using DskitChain; exit(DskitChain.main())"]


def test_the_worker_and_the_launcher_share_one_command_builder(tmp_path):
    worker = JuliaWorker.default_command()
    run = JuliaRun(_write(tmp_path, _config(tmp_path))).command()
    assert worker[:2] == run[:2]
    assert worker[2].startswith("--project=") and worker[3] == "-e" == run[3]


def test_the_cli_plan_prints_the_hash_and_problems(tmp_path):
    path = _write(tmp_path, _config(tmp_path))
    env = {**os.environ, "PYTHONPATH": str(ROOT), "PATH": ""}
    done = subprocess.run([sys.executable, "-m", "dskit.pipeline.libs.jump", "plan", str(path)],
                          capture_output=True, text=True, env=env, timeout=120)
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out["hash"] == JuliaRun(path).identity() and out["problems"] == []


def test_the_cli_returns_3_on_a_refused_config(tmp_path):
    path = _write(tmp_path, _config(tmp_path, extra=1))
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    for verb in ("plan", "run"):
        done = subprocess.run([sys.executable, "-m", "dskit.pipeline.libs.jump", verb, str(path)],
                              capture_output=True, text=True, env=env, timeout=120)
        assert done.returncode == REFUSED, (verb, done.stderr)


# --- 4. run: the launch receipt and the group kill --------------------------------------

def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:  # a zombie child of an exited leader still answers kill 0
        state = pathlib.Path(f"/proc/{pid}/stat").read_text().split(")")[-1].split()[0]
    except OSError:
        return False
    return state != "Z"


def test_run_kills_the_group_on_timeout_and_writes_the_receipt(tmp_path):
    child = tmp_path / "child.pid"
    script = tmp_path / "fake-julia.sh"
    script.write_text(f"#!/bin/sh\nsleep 300 &\necho $! > {child}\nwait\n")
    script.chmod(0o755)
    path = _write(tmp_path, _config(tmp_path))
    run = JuliaRun(path, executable=str(script))
    started = time.monotonic()
    assert run.run(timeout=2) == ERROR
    assert time.monotonic() - started < 30
    pid = int(child.read_text())
    deadline = time.monotonic() + 5
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not _alive(pid)
    receipt = json.loads((tmp_path / "out" / "launch.json").read_text())
    assert receipt["hash"] == run.identity()
    assert receipt["read_bound"] == "2020-01-01"
    assert receipt["seal"] == DEVELOPMENT_SEAL
    assert receipt["config"] == str(path.resolve())
    assert receipt["command"] == run.command()
    assert not list((tmp_path / "out").glob("*.tmp"))


@pytest.mark.parametrize(("code", "expected"), [(0, 0), (3, REFUSED), (2, ERROR)])
def test_run_passes_the_julia_exit_code_through(tmp_path, code, expected):
    script = tmp_path / "fake-julia.sh"
    script.write_text(f"#!/bin/sh\nexit {code}\n")
    script.chmod(0o755)
    assert JuliaRun(_write(tmp_path, _config(tmp_path)), executable=str(script)).run(30) == expected


def test_the_fake_command_receives_the_config_path_and_the_hash(tmp_path):
    seen = tmp_path / "args"
    script = tmp_path / "fake-julia.sh"
    script.write_text(f'#!/bin/sh\nfor a in "$@"; do echo "$a"; done > {seen}\n')
    script.chmod(0o755)
    path = _write(tmp_path, _config(tmp_path))
    run = JuliaRun(path, executable=str(script))
    assert run.run(timeout=30) == 0
    assert seen.read_text().splitlines()[-2:] == [str(path.resolve()), run.identity()]


# --- 8. the real describe task ----------------------------------------------------------

def _julia():
    found = shutil.which("julia")
    if found:
        return found
    local = pathlib.Path.home() / ".local" / "bin" / "julia"
    return str(local) if local.exists() else None


@pytest.mark.skipif(_julia() is None, reason="julia is not installed")
def test_the_real_describe_task_writes_the_versions(tmp_path):
    path = _write(tmp_path, _config(tmp_path))
    run = JuliaRun(path, executable=_julia())
    assert run.run(timeout=900) == 0
    receipt = json.loads((tmp_path / "out" / "receipt.json").read_text())
    assert receipt["hash"] == run.identity()
    assert receipt["task"] == "describe"
    assert receipt["julia"].count(".") == 2
    assert set(receipt["packages"]) >= {"DskitChain", "DskitJuMP"}
    assert receipt["read_bound"] == "2020-01-01" and receipt["seal"] == DEVELOPMENT_SEAL


# --- ADR-0331 amendment 1 (U4): a copula_terms run over a record index ---------------------

_CALENDAR = ["2019-12-26", "2019-12-27", "2019-12-30", "2019-12-31",
             "2020-01-02", "2020-01-03", "2020-01-06", "2020-01-07"]


def _record_index(directory, read_bound, sessions):
    """A hand-made record index (ADR-0334 D9): the dated manifest a chain run writes."""
    directory.mkdir(parents=True, exist_ok=True)
    dates = [_CALENDAR[s - 1] for s in sessions]
    body = {"table": "joint_record", "config_hash": "a" * 64, "declaration_hash": "b" * 64,
            "read_bound": read_bound, "seal": DEVELOPMENT_SEAL, "cells": ["A", "B"],
            "date_range": {"min": dates[0], "max": dates[-1]},
            "sessions": [{"session": s, "date": d} for s, d in zip(sessions, dates)],
            "segments": [], "map_segments": []}
    path = directory / "index.json"
    path.write_text(json.dumps(body))
    return {"path": str(path), "sha256": _sha(path)}


def _terms_config(tmp_path, read_bound, ref):
    return _config(tmp_path, task="copula_terms",
                   boundary={"read_bound": read_bound, "files": {"record": ref}},
                   settings={"record": ref})


def test_a_record_written_under_a_later_bound_refuses_at_the_launcher(tmp_path):
    ref = _record_index(tmp_path / "a", "2020-04-01", range(1, 9))
    doc = _terms_config(tmp_path, "2020-01-01", ref)
    path = _write(tmp_path, doc)
    problems = JuliaRun(path).problems()
    record = [p for p in problems if p.startswith("boundary.files.record")]
    assert any("written under read_bound 2020-04-01" in p for p in record), problems
    assert any("largest bounded date 2020-01-07" in p for p in record), problems
    _assert_refused(tmp_path, doc, "boundary.files.record")


def test_a_record_written_under_an_earlier_bound_passes_the_launcher(tmp_path):
    ref = _record_index(tmp_path / "b", "2020-01-01", range(1, 5))
    for bound in ("2020-01-01", "2020-04-01"):
        path = _write(tmp_path, _terms_config(tmp_path, bound, ref))
        assert JuliaRun(path).problems() == []
