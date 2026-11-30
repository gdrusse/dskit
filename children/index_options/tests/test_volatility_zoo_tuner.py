"""The Stage 5 tuner of the volatility-correction zoo (plan section 5 'Stage 5. Tuning'; ADR-0335 R2, R6, R7, Revision 3).

The tuner only suggests and records. Every test builds its tuning root in ``tmp_path`` from the committed
settings (the committed zoo, its real pinned JSON files, and the recorded bo.py read for its hash only);
evaluator outputs are synthetic JSON. No fit, no score, no panel row. The surrogate itself is tested on
synthetic objectives in ``tests/pipeline_libs/test_gp_search.py``.
"""

import builtins
import importlib
import json
import threading
from pathlib import Path

import pytest

from dskit.pipeline.base import value_hash

from index_options import volatility_zoo as vz
from index_options import volatility_zoo_tuner as vt

CONFIGS = Path(__file__).resolve().parents[1] / "configs"
ZOO_DIR = CONFIGS / "volatility-correction-zoo"
COMMITTED = ZOO_DIR / "tune-settings.json"
DIGEST = "a" * 64

# Deliberate restatements (plan Stage 1 recipe and Stage 5): never read from the subject.
UNTUNED = {"learning_rate": 0.0002, "dropout": 0.1, "weight_decay": 0.05, "hidden": 64, "width": 64, "epochs": 5,
           "local_multiplier": 1.0, "components": 3}
TUNE_SEEDS, EDGE_SEEDS, CONFIRM_SEEDS = [11, 29, 47, 53, 71], [101, 103, 107, 109, 113], [131, 137, 139, 149, 151]
CHEAP = {"initial": 3, "min_scored": 2, "pool_size": 200, "restarts": 0}
CELL = "s1-i0-la"
_ZOO = {}


def _zoo_copy(directory, stage_two=()):
    """Write the committed zoo, regenerated live, into ``directory``; return its settings path.

    The tuner pins its cell to the live generator, so the tests pin to a live copy: the committed manifest
    moves whenever a pinned dskit source does, until the zoo is regenerated. The copy pins no dskit source, so
    another session editing one mid-run cannot move its identities.
    """
    settings = json.loads((ZOO_DIR / "settings.json").read_text())
    settings["source_pins"]["files"] = []
    settings["stages"]["2"]["cells"] = list(stage_two)
    settings["grid"]["path"] = str((ZOO_DIR / settings["grid"]["path"]).resolve())
    path = directory / "settings.json"
    directory.mkdir(parents=True)
    path.write_text(json.dumps(settings))
    vz.VolatilityZoo.from_file(path).write()
    return path


def _identity(manifest, cell):
    return next(c for c in json.loads(manifest.read_text())["cells"] if c["id"] == cell)["document_identity"]


@pytest.fixture(scope="module", autouse=True)
def _live_zoo(tmp_path_factory):
    _ZOO["settings"] = _zoo_copy(tmp_path_factory.mktemp("zoo") / "live")
    yield


class Tuning:
    """A tuning root in tmp_path and a settings file pointing at it (and at the live zoo copy)."""

    def __init__(self, tmp_path, **changes):
        s = json.loads(COMMITTED.read_text())
        manifest = _ZOO["settings"].parent / "stage-1-manifest.json"
        s["candidate"].update(zoo_settings=str(_ZOO["settings"]), manifest=str(manifest), roster_digest=DIGEST,
                              cell=CELL, document_identity=_identity(manifest, CELL))
        s["root"] = str(tmp_path / "root")
        (tmp_path / "root").mkdir(parents=True)
        s["proposer"].update(CHEAP)
        for key, value in changes.items():
            s[key] = value
        self.value, self.path, self.tmp = s, tmp_path / "cfg" / "tune-settings.json", tmp_path
        self.save()

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.value, indent=1))
        return str(self.path)

    def tuner(self):
        return vt.VolatilityZooTuner.from_file(self.save())

    def state(self):
        return json.loads((Path(self.value["root"]) / "state.json").read_text())

    def result(self, trial, P=1.0, eligible=True, status="scored", digest=DIGEST, gates_pass=None, rows=1234,
               reason=None):
        """Write a synthetic evaluator output (gates.json and census.json) for one trial; return its path."""
        out = self.tmp / "eval" / trial
        out.mkdir(parents=True, exist_ok=True)
        gates_pass = eligible if gates_pass is None else gates_pass
        if status == "failed":
            record = {"status": "failed", "reason": reason or "missed roster rows", "identifier": 1, "inputs": 21}
        else:
            record = {"status": "scored", "reason": None, "identifier": 1, "inputs": 21,
                      "gates": [{"name": "G1", "status": "pass" if gates_pass else "fail"}],
                      "gates_pass": gates_pass, "skill_gate": {"status": "pass"},
                      "eligibility_gate": {"status": "pass"}, "eligible": eligible, "primary": P, "se": 0.2,
                      "se_units": "percentage points",
                      "month_interval": {"low": P - 0.4, "high": P + 0.4, "status": "ok", "reason": None}}
        (out / "gates.json").write_text(json.dumps({"stage_status": "selected", "stage_reason": None,
                                                    "roster_digest": digest, "selection": None,
                                                    "candidates": {trial: record}}))
        (out / "census.json").write_text(json.dumps({"roster_rows": rows}))
        return str(out / "gates.json")


def _run(argv, capsys):
    code = vt.main(argv)
    out = capsys.readouterr().out
    return code, json.loads(out) if out.strip().startswith("{") else out


def _suggest(t, capsys):
    code, out = _run(["suggest", t.save()], capsys)
    assert code == 0, out
    return out


def _tell(t, capsys, trial, **kw):
    code, out = _run(["tell", t.save(), trial, t.result(trial, **kw)], capsys)
    assert code == 0, out
    return out


# -- import, settings ---------------------------------------------------------------------------------------------

def test_import_has_no_side_effects(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("I/O at import")
    monkeypatch.setattr(builtins, "open", refuse)
    monkeypatch.setattr(Path, "read_text", refuse)
    monkeypatch.setattr(Path, "read_bytes", refuse)
    monkeypatch.setattr(Path, "write_text", refuse)
    monkeypatch.setattr("sys.argv", ["not-a-verb"])
    importlib.reload(vt)
    assert set(vt.__all__) == {"TunerHalt", "TunerRefusal", "VolatilityZooTuner", "main"}


@pytest.mark.parametrize("where", [(), ("candidate",), ("objective",), ("edge",), ("files",), ("seeds",)])
def test_an_unknown_settings_key_refuses(tmp_path, where):
    t = Tuning(tmp_path)
    block = t.value
    for key in where:
        block = block[key]
    block["colour"] = 1
    with pytest.raises(ValueError, match="colour"):
        t.tuner()


def test_an_unknown_space_or_proposer_key_refuses(tmp_path):
    t = Tuning(tmp_path)
    t.value["space"][0]["colour"] = 1
    with pytest.raises(ValueError, match="colour"):
        t.tuner()
    t = Tuning(tmp_path / "b")
    t.value["proposer"]["direction"] = "maximize"
    with pytest.raises(ValueError, match="direction"):
        t.tuner()


@pytest.mark.parametrize("edit, match", [
    (lambda s: s["seeds"].update(confirm=[11, 2, 3, 4, 5]), "fresh"),
    (lambda s: s["seeds"].update(edge=[131, 1, 2, 3, 4]), "fresh"),
    (lambda s: s["objective"].update(direction="up"), "direction"),
    (lambda s: s["ids"].update(edge="t{index:03d}"), "ids"),
    (lambda s: s["commands"]["steps"].append({"step": "x", "command": "run {nothing}"}), "nothing"),
    (lambda s: s.update(root="relative/root"), "absolute"),
])
def test_malformed_settings_refuse(tmp_path, edit, match):
    t = Tuning(tmp_path)
    edit(t.value)
    with pytest.raises(ValueError, match=match):
        t.tuner()


def test_the_committed_settings_validate_and_pin_the_manifest_cell(tmp_path):
    tuner = vt.VolatilityZooTuner.from_file(COMMITTED)
    s = tuner.settings
    assert s["objective"]["direction"] == "maximize" and s["trials"] == 100
    assert s["seeds"]["tune"] == TUNE_SEEDS and s["candidate"]["roster_digest"] is None
    assert s["provenance"]["original_tuner"]["sha256"] == (
        "bb7dc11133537b79db79cbdd4656c18b2c634b6006203266d5a039ead8961c99")
    space, _ = Tuning(tmp_path).tuner().space()  # the committed space on the live zoo copy
    assert space.names == ("learning_rate", "dropout", "weight_decay", "hidden", "width", "epochs",
                           "local_multiplier", "components")
    for d in space.dimensions:
        lo, hi = d.decode(0.0), d.decode(1.0)
        assert d.encode(lo) <= 0.5 <= d.encode(hi)
    ends = {d.name: (d.decode(0.0), d.decode(1.0)) for d in space.dimensions}
    assert ends == {"learning_rate": (1e-5, 1e-3), "dropout": (0.0, 0.5), "weight_decay": (0.01, 1.0),
                    "hidden": (32, 128), "width": (8, 64), "epochs": (1, 10), "local_multiplier": (0.25, 4.0),
                    "components": (3, 5)}
    manifest = json.loads((ZOO_DIR / "stage-1-manifest.json").read_text())
    cell = next(c for c in manifest["cells"] if c["id"] == s["candidate"]["cell"])
    assert cell["document_identity"] == s["candidate"]["document_identity"]


def test_the_committed_pin_is_what_the_live_zoo_generates(zoo_source_root):
    # Fails, like the zoo's own committed-files test, while a pinned dskit source has moved and the zoo's
    # documents are not yet regenerated with its write verb; then re-pin candidate.document_identity.
    assert vt.VolatilityZooTuner.from_file(COMMITTED).cell()["id"] == CELL


def test_a_cell_pin_other_than_the_manifests_refuses(tmp_path, capsys):
    t = Tuning(tmp_path)
    t.value["candidate"]["document_identity"] = "b" * 64
    code, out = _run(["suggest", t.save()], capsys)
    assert code == 5 and "document identity" in out["reason"]


# -- suggest ------------------------------------------------------------------------------------------------------

def test_suggest_refuses_without_a_frozen_roster_digest(tmp_path, capsys):
    t = Tuning(tmp_path)
    t.value["candidate"]["roster_digest"] = None
    code, out = _run(["suggest", t.save()], capsys)
    assert code == 5 and "roster" in out["reason"]
    assert not (Path(t.value["root"]) / "state.json").exists()


def test_suggest_refuses_when_the_tuning_root_is_not_there(tmp_path, capsys):
    t = Tuning(tmp_path)
    t.value["root"] = str(tmp_path / "absent")
    code, out = _run(["suggest", t.save()], capsys)
    assert code == 5 and "root" in out["reason"]


def test_the_first_suggestion_is_the_untuned_cell_on_the_tuning_seeds(tmp_path, capsys):
    t = Tuning(tmp_path)
    out = _suggest(t, capsys)
    assert out["trial"] == "t000" and out["phase"] == "first" and out["params"] == UNTUNED
    doc = json.loads(Path(out["document"]).read_text())
    committed = json.loads((ZOO_DIR / "fit-s1-i0-la.json").read_text())
    assert doc["training"] == {**committed["training"], "seeds": TUNE_SEEDS}
    assert doc["candidates"] == committed["candidates"] and doc["arms"] == committed["arms"]
    assert doc["output"] == str(Path(t.value["root"]) / "fits" / "t000")
    steps = [s["step"] for s in out["commands"]]
    assert steps == ["fit", "evaluate", "tell"]
    assert out["document"] in out["commands"][0]["command"]
    assert "scores/score-t000.json" in out["commands"][1]["command"]
    assert "tell" in out["commands"][2]["command"] and "scores/t000/gates.json" in out["commands"][2]["command"]
    trial = t.state()["trials"][0]
    assert trial["status"] == "running" and trial["stage"] == "tune" and trial["P"] is None
    assert trial["params_hash"] == value_hash(UNTUNED) and trial["document_identity"] == value_hash(doc)


def test_the_sobol_phase_is_seeded_and_reproducible(tmp_path, capsys):
    a, b = Tuning(tmp_path / "a"), Tuning(tmp_path / "b")
    seq_a = [_suggest(a, capsys)["params"] for _ in range(3)]
    seq_b = [_suggest(b, capsys)["params"] for _ in range(3)]
    assert seq_a == seq_b and seq_a[1] != seq_a[2] != UNTUNED
    assert [x["phase"] for x in a.state()["trials"]] == ["first", "sobol", "sobol"]
    c = Tuning(tmp_path / "c")
    c.value["proposer"]["sobol_seed"] = 12
    assert [_suggest(c, capsys)["params"] for _ in range(2)][1] != seq_a[1]


def test_suggestions_keep_min_distance_from_running_trials(tmp_path, capsys):
    t = Tuning(tmp_path)
    t.value["proposer"]["min_distance"] = 0.5
    params = [_suggest(t, capsys)["params"] for _ in range(3)]
    space, _ = t.tuner().space()
    assert all(space.distance(p, q) >= 0.5 for i, p in enumerate(params) for q in params[:i])


def test_the_same_state_gives_the_same_suggestion_in_the_surrogate_phase(tmp_path, capsys):
    t = Tuning(tmp_path)
    for i in range(3):
        _suggest(t, capsys)
        _tell(t, capsys, f"t00{i}", P=float(i))
    state = Path(t.value["root"]) / "state.json"
    before = state.read_bytes()
    first = _suggest(t, capsys)
    state.write_bytes(before)
    again = _suggest(t, capsys)
    assert first["phase"] == "surrogate" and first["params"] == again["params"] and first["trial"] == again["trial"]


def test_running_trials_reach_the_surrogate_at_the_liar_value(tmp_path, capsys):
    t = Tuning(tmp_path)
    for i in range(3):
        _suggest(t, capsys)
    _tell(t, capsys, "t000", P=1.0)
    _tell(t, capsys, "t001", P=3.0)
    tuner = t.tuner()
    space, _ = tuner.space()
    _, y = tuner.proposer().training(space, tuner.history(t.state()))
    assert y == [1.0, 3.0, 2.0]


def test_the_budget_halts_suggest(tmp_path, capsys):
    t = Tuning(tmp_path, trials=2)
    _suggest(t, capsys)
    _suggest(t, capsys)
    code, out = _run(["suggest", t.save()], capsys)
    assert code == 3 and "2" in out["reason"]


def test_concurrent_suggestions_get_distinct_ids(tmp_path, capsys):
    t = Tuning(tmp_path)
    path = t.save()
    codes = []
    threads = [threading.Thread(target=lambda: codes.append(vt.main(["suggest", path]))) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    capsys.readouterr()
    trials = t.state()["trials"]
    assert codes == [0, 0] and sorted(x["id"] for x in trials) == ["t000", "t001"]
    assert len({x["document"] for x in trials}) == 2 and trials[0]["params"] != trials[1]["params"]


def test_a_crash_while_writing_leaves_the_old_state(tmp_path, capsys, monkeypatch):
    import os

    t = Tuning(tmp_path)
    _suggest(t, capsys)
    before = t.state()

    def crash(src, dst):
        raise OSError("crash before replace")
    monkeypatch.setattr(os, "replace", crash)
    with pytest.raises(OSError):
        vt.main(["suggest", t.save()])
    monkeypatch.undo()
    assert t.state() == before


def test_a_settings_change_after_the_state_was_made_refuses(tmp_path, capsys):
    t = Tuning(tmp_path)
    _suggest(t, capsys)
    t.value["trials"] = 99
    code, out = _run(["suggest", t.save()], capsys)
    assert code == 5 and "settings" in out["reason"]
    code, out = _run(["tell", t.save(), "t000", t.result("t000")], capsys)
    assert code == 5 and "settings" in out["reason"]


def test_the_state_records_provenance_and_its_schema(tmp_path, capsys):
    t = Tuning(tmp_path)
    _suggest(t, capsys)
    state = t.state()
    assert state["schema"] == "volatility-zoo-tuner-state/v1"
    assert state["provenance"]["original_tuner"]["sha256"] == (
        "bb7dc11133537b79db79cbdd4656c18b2c634b6006203266d5a039ead8961c99")
    assert state["provenance"]["changed"] and state["settings_hash"] == value_hash(t.value)
    assert state["roster_digest"] == DIGEST and state["direction"] == "maximize"


# -- tell ---------------------------------------------------------------------------------------------------------

def test_tell_records_every_gate_eligibility_rows_and_the_roster(tmp_path, capsys):
    t = Tuning(tmp_path)
    _suggest(t, capsys)
    _tell(t, capsys, "t000", P=0.7, eligible=False)
    trial = t.state()["trials"][0]
    assert trial["status"] == "done" and trial["P"] == 0.7 and trial["eligible"] is False
    assert trial["gates"]["gates"] == [{"name": "G1", "status": "fail"}] and trial["gates"]["gates_pass"] is False
    assert trial["rows"] == 1234 and trial["roster_digest"] == DIGEST
    assert trial["evaluator"]["month_interval"]["low"] == pytest.approx(0.3)


def test_tell_refuses_another_roster_and_leaves_the_trial_running(tmp_path, capsys):
    t = Tuning(tmp_path)
    _suggest(t, capsys)
    code, out = _run(["tell", t.save(), "t000", t.result("t000", digest="c" * 64)], capsys)
    assert code == 5 and "roster" in out["reason"]
    assert t.state()["trials"][0]["status"] == "running"


def test_tell_refuses_an_eligibility_that_contradicts_the_gates(tmp_path, capsys):
    t = Tuning(tmp_path)
    _suggest(t, capsys)
    code, out = _run(["tell", t.save(), "t000", t.result("t000", eligible=True, gates_pass=False)], capsys)
    assert code == 5 and "eligib" in out["reason"]


def test_a_failed_or_partial_trial_is_recorded_failed_and_never_scored(tmp_path, capsys):
    t = Tuning(tmp_path)
    _suggest(t, capsys)
    _suggest(t, capsys)
    _tell(t, capsys, "t000", status="failed", reason="forecasts 900 of 1234 roster rows")
    code, out = _run(["tell", t.save(), "t001", "--failed", "fit exited 1"], capsys)
    assert code == 0
    a, b = t.state()["trials"]
    assert (a["status"], a["P"], a["eligible"]) == ("failed", None, None) and "900" in a["reason"]
    assert (b["status"], b["P"], b["reason"]) == ("failed", None, "fit exited 1")
    tuner = t.tuner()
    space, _ = tuner.space()
    with pytest.raises(ValueError, match="scored"):
        tuner.proposer().training(space, tuner.history(t.state()))
    code, out = _run(["tell", t.save(), "t000", t.result("t000")], capsys)
    assert code == 5 and "running" in out["reason"]


# -- winner -------------------------------------------------------------------------------------------------------

def _four(t, capsys, results):
    for i, kw in enumerate(results):
        _suggest(t, capsys)
        _tell(t, capsys, f"t00{i}", **kw)


def test_the_winner_is_the_highest_p_eligible_trial_and_ties_go_to_the_lower_id(tmp_path, capsys):
    t = Tuning(tmp_path, trials=4)
    _four(t, capsys, [{"P": 1.0}, {"P": 3.0, "eligible": False}, {"P": 2.0}, {"P": 2.0}])
    code, out = _run(["winner", t.save()], capsys)
    assert code == 0 and out["winner"]["id"] == "t002" and out["winner"]["P"] == 2.0


def test_none_eligible_stops_for_the_owner(tmp_path, capsys):
    t = Tuning(tmp_path, trials=2)
    _four(t, capsys, [{"P": 1.0, "eligible": False}, {"P": 2.0, "eligible": False}])
    code, out = _run(["winner", t.save()], capsys)
    assert code == 3 and "stopped for the owner" in out["reason"]


def test_a_minimised_objective_takes_the_lowest_eligible(tmp_path, capsys):
    t = Tuning(tmp_path, trials=3)
    t.value["objective"]["direction"] = "minimize"
    _four(t, capsys, [{"P": 1.0}, {"P": 0.5}, {"P": 0.2, "eligible": False}])
    assert t.tuner().proposer().sign == -1.0
    code, out = _run(["winner", t.save()], capsys)
    assert code == 0 and out["winner"]["id"] == "t001"


# -- edge and confirm ----------------------------------------------------------------------------------------------

def _finished(t, capsys):
    """Three trials, the untuned one the winner."""
    _four(t, capsys, [{"P": 5.0}, {"P": 1.0}, {"P": 2.0, "eligible": False}])


def test_edge_waits_for_the_search(tmp_path, capsys):
    t = Tuning(tmp_path, trials=3)
    _suggest(t, capsys)
    code, out = _run(["edge", t.save()], capsys)
    assert code == 5 and "search" in out["reason"]


def test_edge_cells_only_for_bound_sitting_dimensions_on_fresh_seeds(tmp_path, capsys):
    t = Tuning(tmp_path, trials=3)
    # tolerance 0.36 puts the untuned learning rate (unit 0.65) on its high bound and the weight decay (0.35)
    # and dropout (0.2) on their low ones; dropout cannot go below its legal 0.
    t.value["edge"]["tolerance"] = 0.36
    _finished(t, capsys)
    code, out = _run(["edge", t.save()], capsys)
    assert code == 0 and out["winner"] == "t000"
    roles = {c["role"]: c for c in out["cells"]}
    assert list(roles) == ["base", "learning_rate-high-1", "learning_rate-high-2", "weight_decay-low-1",
                           "weight_decay-low-2"]
    assert roles["base"]["params"] == UNTUNED
    assert roles["learning_rate-high-2"]["params"] == {**UNTUNED, "learning_rate": pytest.approx(1e-3 * 10 ** 0.5)}
    assert roles["weight_decay-low-1"]["params"]["weight_decay"] == pytest.approx(0.01 * 10 ** -0.25)
    reported = {(r["dimension"], r["side"]) for r in out["reported"]}
    assert reported == {("dropout", "low"), ("width", "high"), ("components", "low")}
    edge = [x for x in t.state()["trials"] if x["stage"] == "edge"]
    assert [x["id"] for x in edge] == ["e000", "e001", "e002", "e003", "e004"]
    for x in edge:
        cell = json.loads(Path(x["cell_file"]).read_text())
        assert cell["stage"] == "edge" and x["seeds"] == EDGE_SEEDS
        assert json.loads(Path(x["document"]).read_text())["training"]["seeds"] == EDGE_SEEDS
    code, out = _run(["edge", t.save()], capsys)
    assert code == 5 and "already" in out["reason"]
    _tell(t, capsys, "e001", P=5.5)
    assert t.state()["trials"][4]["status"] == "done"


def test_no_bound_no_edge_cells(tmp_path, capsys):
    t = Tuning(tmp_path, trials=3)
    _finished(t, capsys)
    code, out = _run(["edge", t.save()], capsys)
    assert code == 0 and out["cells"] == []
    assert {(r["dimension"], r["side"]) for r in out["reported"]} == {("width", "high"), ("components", "low")}


def test_confirm_emits_the_winner_and_the_untuned_on_the_confirmation_seeds(tmp_path, capsys):
    t = Tuning(tmp_path, trials=3)
    _four(t, capsys, [{"P": 1.0}, {"P": 4.0}, {"P": 2.0}])
    code, out = _run(["confirm", t.save()], capsys)
    assert code == 0
    cells = out["cells"]
    assert [c["role"] for c in cells] == ["winner", "untuned"] and [c["trial"] for c in cells] == ["c000", "c001"]
    winner = next(x for x in t.state()["trials"] if x["id"] == "t001")
    assert cells[0]["params"] == winner["params"] and cells[1]["params"] == UNTUNED
    for c in cells:
        assert json.loads(Path(c["document"]).read_text())["training"]["seeds"] == CONFIRM_SEEDS
        assert "scores/confirm/gates.json" in c["commands"][2]["command"]
    code, out = _run(["confirm", t.save()], capsys)
    assert code == 5 and "already" in out["reason"]
    _tell(t, capsys, "c000", P=3.0)
    _tell(t, capsys, "c001", P=1.0)
    code, report = _run(["report", t.save()], capsys)
    confirm = report["confirm"]
    assert [x["id"] for x in confirm["trials"]] == ["c000", "c001"]
    assert confirm["trials"][0]["month_interval"]["high"] == pytest.approx(3.4)
    assert confirm["difference"]["winner_minus_untuned"] == pytest.approx(2.0)
    assert confirm["difference"]["interval"] is None and confirm["difference"]["interval_reason"]


def test_report_lists_counts_and_the_best_trials(tmp_path, capsys):
    t = Tuning(tmp_path, trials=4)
    _four(t, capsys, [{"P": 1.0}, {"P": 3.0, "eligible": False}, {"P": 2.0}])
    code, report = _run(["report", t.save()], capsys)
    assert code == 0
    assert report["counts"]["tune"] == {"done": 3, "failed": 0, "running": 0}
    assert [x["id"] for x in report["best"]] == ["t001", "t002", "t000"]
    assert report["winner"]["id"] == "t002"


# -- documents and check -------------------------------------------------------------------------------------------

def _construct(doc, monkeypatch):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    monkeypatch.setattr(CDFExperiment, "_verify_provenance", lambda self: None)
    return CDFExperiment(doc)


def test_trial_documents_pass_the_audit_and_construct_under_cdf_experiment(tmp_path, capsys, monkeypatch):
    pytest.importorskip("torch")
    t = Tuning(tmp_path)
    zoo = vz.VolatilityZoo.from_file(ZOO_DIR / "settings.json")
    for _ in range(3):
        out = _suggest(t, capsys)
        trial = t.state()["trials"][-1]
        doc = json.loads(Path(out["document"]).read_text())
        zoo.audit(doc, json.loads(Path(trial["cell_file"]).read_text())["cell"])
        assert _construct(doc, monkeypatch).identity == trial["document_identity"]
    assert _run(["check", t.save()], capsys)[0] == 0


@pytest.mark.parametrize("ends", [0.0, 1.0])
def test_both_ends_of_every_range_make_a_legal_document(tmp_path, capsys, monkeypatch, ends):
    pytest.importorskip("torch")
    t = Tuning(tmp_path)
    tuner = t.tuner()
    space, _ = tuner.space()
    params = space.decode([ends] * len(space.dimensions))
    record = tuner.write_trial("x000", "tune", "end", params, TUNE_SEEDS)
    doc = json.loads(Path(record["document"]).read_text())
    _construct(doc, monkeypatch)
    assert doc["training"]["dropout"] == (0.0 if ends == 0.0 else 0.5)


def test_check_reports_a_tampered_document(tmp_path, capsys):
    t = Tuning(tmp_path)
    out = _suggest(t, capsys)
    doc = json.loads(Path(out["document"]).read_text())
    doc["training"]["learning_rate"] = 0.5
    Path(out["document"]).write_text(json.dumps(doc))
    code, report = _run(["check", t.save()], capsys)
    assert code == 3 and any("t000" in p for p in report["problems"])


def test_student_degrees_are_searched_only_for_a_student_candidate(tmp_path, capsys, monkeypatch):
    pytest.importorskip("torch")
    zoo_path = _zoo_copy(tmp_path / "zoo", stage_two=[CELL])
    manifest = json.loads((zoo_path.parent / "stage-2-manifest.json").read_text())
    cell = next(c for c in manifest["cells"] if c["id"] == "s2-i0-la-student3-fixed")
    t = Tuning(tmp_path)
    t.value["candidate"].update(zoo_settings=str(zoo_path), manifest=str(zoo_path.parent / "stage-2-manifest.json"),
                                cell=cell["id"], document_identity=cell["document_identity"])
    space, targets = t.tuner().space()
    assert space.names[-1] == "degrees" and targets["degrees"] == "family.family.degrees"
    first = _suggest(t, capsys)
    assert first["params"] == {**UNTUNED, "degrees": 5}
    second = _suggest(t, capsys)
    doc = json.loads(Path(second["document"]).read_text())
    assert doc["training"]["family"] == {"kind": "student", "degrees": second["params"]["degrees"]}
    _construct(doc, monkeypatch)
    assert "degrees" not in Tuning(tmp_path / "plain").tuner().space()[0].names
