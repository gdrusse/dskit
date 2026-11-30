"""``gp_search``: a suggest/tell search space, a Gaussian-process proposer and a locked JSON state file.

Every surrogate test runs on a synthetic objective in memory, seeded, so it always passes or always fails.
Expected values are restated here, never read from the module under test.
"""

import importlib
import json
import math
import threading
import time

import pytest

from dskit.pipeline.libs import gp_search as gs

SPACE = [
    {"name": "rate", "kind": "log_uniform", "low": 1e-5, "high": 1e-3, "legal": [0.0, None]},
    {"name": "drop", "kind": "uniform", "low": 0.0, "high": 0.5, "legal": [0.0, 0.9]},
    {"name": "epochs", "kind": "integer", "low": 1, "high": 10, "legal": [1, None]},
    {"name": "width", "kind": "categorical", "values": [8, 16, 32, 64]},
]
PROPOSER = {"direction": "maximize", "initial": 4, "min_scored": 3, "sobol_seed": 11, "sobol_points": 256,
            "pool_size": 400, "pool_seed": 2000, "min_distance": 0.02, "restarts": 0, "gp_seed": 0, "nu": 2.5,
            "length_scale_bounds": [0.05, 20.0], "noise": 0.05, "noise_bounds": [1e-5, 1.0]}


def _space(spec=SPACE):
    return gs.SearchSpace(spec)


def test_import_has_no_side_effects_and_names_no_library_at_module_level():
    module = importlib.reload(gs)
    assert set(module.__all__) == {"CategoricalDimension", "Dimension", "GaussianProcessProposer",
                                   "IntegerDimension", "LockedJsonState", "LogUniformDimension", "SearchSpace",
                                   "UniformDimension"}
    source = open(module.__file__).read()
    top = [line for line in source.splitlines() if line.startswith(("import ", "from "))]
    assert not any(lib in line for line in top for lib in ("numpy", "scipy", "sklearn"))


# -- dimensions --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("spec, bad", [
    ({"name": "a", "kind": "uniform", "low": 0, "high": 1, "extra": 1}, "extra"),
    ({"name": "a", "kind": "nope", "low": 0, "high": 1}, "nope"),
    ({"name": "a", "kind": "uniform", "low": 1, "high": 1}, "low"),
    ({"name": "a", "kind": "log_uniform", "low": 0, "high": 1}, "positive"),
    ({"name": "a", "kind": "integer", "low": 1.5, "high": 3}, "integer"),
    ({"name": "a", "kind": "categorical", "values": [1]}, "two"),
    ({"name": "a", "kind": "categorical", "values": [1, 1]}, "distinct"),
    ({"name": "a", "kind": "uniform", "low": 0, "high": 1, "legal": [0.5, None]}, "legal"),
])
def test_a_malformed_dimension_refuses(spec, bad):
    with pytest.raises(ValueError, match=bad):
        gs.SearchSpace([spec])


def test_duplicate_dimension_names_refuse():
    with pytest.raises(ValueError, match="distinct"):
        gs.SearchSpace([SPACE[0], SPACE[0]])


def test_each_kind_is_its_own_subclass():
    kinds = [type(d) for d in _space().dimensions]
    assert kinds == [gs.LogUniformDimension, gs.UniformDimension, gs.IntegerDimension, gs.CategoricalDimension]
    assert all(issubclass(k, gs.Dimension) for k in kinds)


@pytest.mark.parametrize("value", [1e-5, 3e-5, 2e-4, 1e-3])
def test_log_uniform_round_trips_and_reaches_both_ends(value):
    d = _space().dimension("rate")
    assert math.isclose(d.decode(d.encode(value)), value, rel_tol=1e-12)
    assert d.encode(1e-5) == 0.0 and d.encode(1e-3) == 1.0
    assert math.isclose(d.decode(0.0), 1e-5) and math.isclose(d.decode(1.0), 1e-3)
    assert math.isclose(d.encode(1e-4), 0.5)


def test_uniform_round_trips_and_reaches_both_ends():
    d = _space().dimension("drop")
    assert d.decode(0.0) == 0.0 and d.decode(1.0) == 0.5 and d.encode(0.25) == 0.5
    assert math.isclose(d.decode(d.encode(0.123)), 0.123)


def test_integer_every_value_round_trips_and_both_ends_are_reachable():
    d = _space().dimension("epochs")
    assert [d.decode(d.encode(v)) for v in range(1, 11)] == list(range(1, 11))
    assert d.decode(0.0) == 1 and d.decode(1.0) == 10 and d.decode(0.999999) == 10
    assert all(type(d.decode(u / 100)) is int for u in range(101))


def test_categorical_every_value_round_trips_and_both_ends_are_reachable():
    d = _space().dimension("width")
    assert [d.decode(d.encode(v)) for v in (8, 16, 32, 64)] == [8, 16, 32, 64]
    assert d.decode(0.0) == 8 and d.decode(1.0) == 64


def test_values_outside_a_dimension_refuse():
    space = _space()
    with pytest.raises(ValueError, match="width"):
        space.encode({"rate": 1e-4, "drop": 0.1, "epochs": 3, "width": 12})
    with pytest.raises(ValueError, match="rate"):
        space.encode({"rate": 2e-3, "drop": 0.1, "epochs": 3, "width": 8})
    with pytest.raises(ValueError, match="keys"):
        space.encode({"rate": 1e-4})


def test_space_encode_and_decode_are_inverse_on_the_grid_points():
    space = _space()
    params = {"rate": 1e-4, "drop": 0.25, "epochs": 4, "width": 32}
    back = space.decode(space.encode(params))
    assert back["epochs"] == 4 and back["width"] == 32
    assert math.isclose(back["rate"], 1e-4) and math.isclose(back["drop"], 0.25)


def test_bound_sides_use_the_tolerance_for_continuous_and_the_end_value_otherwise():
    space = _space()
    rate, drop, epochs, width = space.dimensions
    assert rate.bound_side(1.1e-5, 0.05) == "low" and rate.bound_side(1e-4, 0.05) is None
    assert drop.bound_side(0.49, 0.05) == "high"
    assert epochs.bound_side(1, 0.05) == "low" and epochs.bound_side(2, 0.05) is None
    assert epochs.bound_side(10, 0.05) == "high"
    assert width.bound_side(64, 0.05) == "high" and width.bound_side(16, 0.05) is None


def test_past_a_bound_is_beyond_it_and_refused_where_illegal():
    rate, drop, epochs, width = _space().dimensions
    assert math.isclose(rate.past("low", 0.5), 1e-6)
    assert math.isclose(drop.past("high", 0.2), 0.6)
    assert drop.past("low", 0.2) is None  # dropout below its legal 0
    assert epochs.past("high", 0.25) == 12 and epochs.past("high", 0.01) == 11
    assert epochs.past("low", 0.25) is None  # epochs below its legal 1
    assert width.extendable is False and rate.extendable is True


# -- the proposer ------------------------------------------------------------------------------------------------

def _proposer(**changes):
    return gs.GaussianProcessProposer({**PROPOSER, **changes})


def test_an_unknown_or_missing_proposer_key_refuses():
    with pytest.raises(ValueError, match="unknown"):
        _proposer(colour=1)
    params = dict(PROPOSER)
    del params["nu"]
    with pytest.raises(ValueError, match="missing"):
        gs.GaussianProcessProposer(params)
    with pytest.raises(ValueError, match="direction"):
        _proposer(direction="up")
    with pytest.raises(ValueError, match="power of two"):
        _proposer(sobol_points=100)


def test_the_first_suggestion_is_the_given_start():
    first = {"rate": 2e-4, "drop": 0.1, "epochs": 5, "width": 64}
    out = _proposer().propose(_space(), [], first)
    assert out == {"params": first, "phase": "first"}


def _trial(params, status="done", value=None):
    return {"params": params, "status": status, "value": value}


def test_the_sobol_phase_is_seeded_and_reproducible():
    space = _space()
    a = _proposer().propose(space, [])
    b = _proposer().propose(space, [])
    assert a == b and a["phase"] == "sobol"
    c = _proposer(sobol_seed=12).propose(space, [])
    assert c["params"] != a["params"]
    second = _proposer().propose(space, [_trial(a["params"], "running")])
    assert second["phase"] == "sobol" and second["params"] != a["params"]


def test_sobol_continues_while_too_few_trials_are_scored():
    space, proposer = _space(), _proposer(initial=2, min_scored=3)
    trials = []
    for _ in range(4):
        out = proposer.propose(space, trials)
        trials.append(_trial(out["params"], "running"))
    assert out["phase"] == "sobol"  # four trials, none scored


def test_a_suggestion_is_never_within_min_distance_of_a_done_or_running_trial():
    space = _space([{"name": "x", "kind": "uniform", "low": 0.0, "high": 1.0},
                    {"name": "y", "kind": "uniform", "low": 0.0, "high": 1.0}])
    proposer = _proposer(min_distance=0.3)
    trials = []
    for _ in range(6):
        out = proposer.propose(space, trials)
        for t in trials:
            assert space.distance(out["params"], t["params"]) >= 0.3
        trials.append(_trial(out["params"], "running"))


def test_a_failed_trial_does_not_block_its_neighbourhood():
    space = _space([{"name": "x", "kind": "uniform", "low": 0.0, "high": 1.0}])
    proposer = _proposer(min_distance=0.3)
    first = proposer.propose(space, [])["params"]
    again = proposer.propose(space, [_trial(first, "failed")])
    blocked = proposer.propose(space, [_trial(first, "running")])
    assert space.distance(blocked["params"], first) >= 0.3
    assert again["phase"] == "sobol"


def test_running_trials_get_the_constant_liar_value():
    space = _space([{"name": "x", "kind": "uniform", "low": 0.0, "high": 1.0}])
    trials = [_trial({"x": 0.1}, value=1.0), _trial({"x": 0.5}, value=3.0), _trial({"x": 0.9}, "running"),
              _trial({"x": 0.7}, "failed")]
    X, y = _proposer().training(space, trials)
    assert X == [[0.1], [0.5], [0.9]] and y == [1.0, 3.0, 2.0]


def test_minimise_negates_the_targets_and_maximise_keeps_them():
    space = _space([{"name": "x", "kind": "uniform", "low": 0.0, "high": 1.0}])
    trials = [_trial({"x": 0.1}, value=1.0), _trial({"x": 0.5}, value=3.0)]
    assert _proposer().training(space, trials)[1] == [1.0, 3.0]
    assert _proposer(direction="minimize").training(space, trials)[1] == [-1.0, -3.0]


def _loop(proposer, space, objective, budget):
    trials = []
    for _ in range(budget):
        out = proposer.propose(space, trials)
        trials.append(_trial(out["params"], value=objective(out["params"])))
        trials[-1]["phase"] = out["phase"]
    return trials


def _bowl(p):
    return -((p["x"] - 0.3) ** 2 + (p["y"] - 0.7) ** 2)


XY = [{"name": "x", "kind": "uniform", "low": 0.0, "high": 1.0},
      {"name": "y", "kind": "uniform", "low": 0.0, "high": 1.0}]


def test_maximising_concentrates_near_the_maximum_and_beats_random_search():
    pytest.importorskip("sklearn")
    import numpy as np

    space, budget = _space(XY), 20
    trials = _loop(_proposer(initial=6, min_scored=4), space, _bowl, budget)
    assert {t["phase"] for t in trials[6:]} == {"surrogate"}
    best = max(trials, key=lambda t: t["value"])
    assert abs(best["params"]["x"] - 0.3) < 0.08 and abs(best["params"]["y"] - 0.7) < 0.08
    late = [t["params"] for t in trials[-8:]]
    assert sum(math.hypot(p["x"] - 0.3, p["y"] - 0.7) < 0.25 for p in late) >= 5
    for seed in range(5):
        rng = np.random.default_rng(seed)
        random_best = max(_bowl({"x": a, "y": b}) for a, b in rng.random((budget, 2)))
        assert best["value"] > random_best


def test_minimising_the_same_objective_moves_away_from_the_maximum():
    pytest.importorskip("sklearn")
    space = _space(XY)
    trials = _loop(_proposer(initial=6, min_scored=4, direction="minimize"), space, _bowl, 14)
    best = min(trials, key=lambda t: t["value"])
    assert math.hypot(best["params"]["x"] - 0.3, best["params"]["y"] - 0.7) > 0.6


def test_the_same_state_gives_the_same_surrogate_suggestion():
    pytest.importorskip("sklearn")
    space = _space(XY)
    trials = _loop(_proposer(initial=4, min_scored=3), space, _bowl, 6)
    a = _proposer(initial=4, min_scored=3).propose(space, trials)
    b = _proposer(initial=4, min_scored=3).propose(space, json.loads(json.dumps(trials)))
    assert a == b and a["phase"] == "surrogate"


# -- the locked state file ---------------------------------------------------------------------------------------

def test_the_state_file_reads_none_until_written(tmp_path):
    store = gs.LockedJsonState(tmp_path / "state.json", tmp_path / "state.lock")
    assert store.read() is None
    with store.locked() as held:
        assert held.value is None
        held.value = {"n": 1}
    assert store.read() == {"n": 1}


def test_an_error_inside_the_lock_writes_nothing(tmp_path):
    store = gs.LockedJsonState(tmp_path / "state.json", tmp_path / "state.lock")
    with store.locked() as held:
        held.value = {"n": 1}
    with pytest.raises(RuntimeError):
        with store.locked() as held:
            held.value = {"n": 2}
            raise RuntimeError("boom")
    assert store.read() == {"n": 1}


def test_a_crash_between_write_and_replace_leaves_the_old_state(tmp_path, monkeypatch):
    import os

    store = gs.LockedJsonState(tmp_path / "state.json", tmp_path / "state.lock")
    with store.locked() as held:
        held.value = {"n": 1}

    def crash(src, dst):
        raise OSError("crash before replace")
    monkeypatch.setattr(os, "replace", crash)
    with pytest.raises(OSError):
        with store.locked() as held:
            held.value = {"n": 2}
    monkeypatch.undo()
    assert store.read() == {"n": 1}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["state.json", "state.lock"]


def test_concurrent_holders_are_serialised_by_the_lock(tmp_path):
    store = gs.LockedJsonState(tmp_path / "state.json", tmp_path / "state.lock")

    def add():
        with store.locked() as held:
            seen = list(held.value or [])
            time.sleep(0.05)
            held.value = seen + [len(seen)]
    threads = [threading.Thread(target=add) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert store.read() == [0, 1, 2, 3]
