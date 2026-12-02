"""The volatility-correction zoo generator (ADR-0335 R1, R2, R4, R9; plan sections 4 to 7).

Synthetic tests build a small world in ``tmp_path`` (template, fold file, panel metadata, grid file) from the
committed settings with every path redirected; one group pins the committed documents to the generator and
constructs them under the real ``CDFExperiment`` validation (provenance checks, which hash the panel, stubbed).
No panel row is read and no fit runs.
"""

import builtins
import copy
import hashlib
import importlib
import json
from pathlib import Path

import pytest

from dskit.pipeline.base import value_hash

from index_options import volatility_zoo as vz

CONFIGS = Path(__file__).resolve().parents[1] / "configs"
ZOO_DIR = CONFIGS / "volatility-correction-zoo"
SETTINGS = ZOO_DIR / "settings.json"

# Deliberate restatements of the plan (Stage 1 table) and the authorized universe: never read from the subject.
PLAN_COUNTS = {"I0": 21, "I1": 31, "I2": 45, "I3": 73, "I4": 73}
TICKERS = ["AAPL", "AMZN", "AVGO", "BA", "BBY", "BIDU", "C", "CAT", "CHTR", "CMG", "CRM", "DVN", "EOG", "EXPE",
           "FDX", "GILD", "GM", "GOOGL", "GS", "ISRG", "MU", "NEM", "NFLX", "NOW", "NVDA", "PANW", "PYPL", "REGN",
           "TSLA", "UAL", "WDC", "WYNN"]
TICKERS_SHA256 = "9bef86e1dccea56209fddf3abcad0e3a0e30f86af300a018afeca4502db6ef01"
LISTED = ("LB", "LC", "LE")
UNLISTED = ("LA", "LD")
FOLDS = [
    {"fold": 1, "role": "warmup", "train_start": "2017-01-03", "train_end": "2018-12-31",
     "val_start": "2019-01-02", "val_end": "2019-12-31"},
    {"fold": 2, "role": "scored", "train_start": "2017-01-03", "train_end": "2019-12-31",
     "val_start": "2020-01-02", "val_end": "2020-12-31"},
    {"fold": 3, "role": "scored", "train_start": "2017-01-03", "train_end": "2020-12-31",
     "val_start": "2021-01-04", "val_end": "2021-12-31"},
    {"fold": 4, "role": "scored", "train_start": "2017-01-03", "train_end": "2021-12-31",
     "val_start": "2022-01-03", "val_end": "2022-12-30"},
    {"fold": 5, "role": "scored", "train_start": "2017-01-03", "train_end": "2022-12-30",
     "val_start": "2023-01-03", "val_end": "2023-12-29"},
]
REMOVED = {"notes": "synthetic", "units_not_comparable": ["chain_log_contracts"], "exact_copy": ["rn_median"]}
FILL_GATE = {"term_slope_next": 0.16}
GRID = {"z_grid": [-3, -2.5, -2, -1.5, -1, -0.5, 0, 0.5, 1, 1.5, 2, 2.5, 3],
        "score_weights": [0.25, 1, 1, 1, 1, 1, 0.25, 1, 1, 1, 1, 1, 0.25],
        "tail": 4.0, "levels": 199, "batch_rows": 4096}


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1))
    return {"path": str(path), "sha256": _sha(path)}


def _committed_settings():
    return json.loads(SETTINGS.read_text())


def _candidate(name, arch, arch_params):
    adapter = {"class": "dskit.pipeline.libs.torch_ts:ArchSequenceEncoder",
               "params": {"arch": arch, "arch_params": arch_params, "width": 16}}
    return {"name": name, "adapters": {"pooled": [copy.deepcopy(adapter)], "unpooled": [copy.deepcopy(adapter)]},
            "skip_reason": None}


def _template(settings, folds):
    """A small fl21-like fit document: the control arm, the control loss, the study fields the zoo touches."""
    sets = settings["input_sets"]["sets"]
    features = list(sets["I0"]["columns"])
    every = [c for s in sets.values() for c in s["columns"]] + ["chain_log_contracts", "rn_median",
                                                                 "term_slope_next", "rn_proxy_eligible"]
    arm = {"observed_columns": features[:19], "min_fit": 40, "min_cal": 1, "min_disjoint": 0,
           "features": features, "sequence_indices": [[i] for i in range(19)], "context_indices": [19, 20],
           "complete_columns": list(features)}
    return {
        "arms": {"context_chain": arm},
        "candidates": [_candidate("fixed_loc_market_only_mlp64", "mlp", {"hidden_size": 64})],
        "capacity": {"pooled": {"absolute": 100000, "per_row": 0.25, "head_widths": [8], "head_per_row": 4,
                                "batch_size": 512, "device": "cuda", "ticker_heads": False},
                     "unpooled": {"absolute": 8192, "batch_size": 64, "device": "cpu", "head_widths": [2],
                                  "per_row": 4}},
        "date_upper_exclusive": "2020-01-01", "dependencies": {"numpy": "0"}, "end_upper_exclusive": "2020-01-01",
        "output": "/old/fits/fl21", "panel": "/old/panel.parquet", "panel_sha256": "0" * 64,
        "source_hashes": {"/old/dskit/__init__.py": "0" * 64},
        "study": {"features": every, "fold_table": {"path": str(folds), "sha256": "1" * 64,
                                                    "holdout_start": "2020-01-01", "cal_n": 82,
                                                    "roles": ["scored"], "notes": "old folds"},
                  "models": {"horizon_empirical": {"class": "dskit.pipeline.libs.predictive_cdf:HorizonEmpiricalCDF",
                                                   "params": {"knots": 401}, "calibrate": False}},
                  "notes": "recorded study notes", "output": "/old/fits/fl21/unused",
                  "tail_intervals": [[-2.5, -0.5], [0.5, 2.5]], "tail_weight": 1.0},
        "tickers": TICKERS,
        "training": {"components": 3, "deterministic": True, "dropout": 0.3, "epochs": 5, "learning_rate": 0.0003,
                     "losses": [{"kind": "crps", "weight": 1.0}, {"kind": "tail_crps", "weight": 0.5}],
                     "patience": None, "seeds": [11], "weight_decay": 0.3, "fixed_location": True},
        "tickers_sha256": TICKERS_SHA256, "refit_full_train": True,
    }


@pytest.fixture
def world(tmp_path):
    """Committed settings with every pinned file replaced by a synthetic one in ``tmp_path``."""
    settings = _committed_settings()
    folds = tmp_path / "folds.jsonl"
    folds.write_text("".join(json.dumps(row) + "\n" for row in FOLDS))
    settings["fold_table"].update(path=str(folds), sha256=_sha(folds),
                                  folds_by_role={"warmup": [1], "scored": [2, 3, 4, 5]})
    settings["template"].update(_write(tmp_path / "fit-fl21.json", _template(settings, folds)))
    tcn = _template(settings, folds)
    tcn["candidates"] = [_candidate("tcn", "tcn", {"hidden_size": 16, "kernel_size": 2, "dilations": [1, 2]})]
    gru = _template(settings, folds)
    gru["candidates"] = [_candidate("gru", "gru", {"hidden_size": 16, "num_layers": 1})]
    settings["encoders"]["tcn"]["from"] = _write(tmp_path / "fit-tcn.json", tcn)
    settings["encoders"]["gru"]["from"] = _write(tmp_path / "fit-gru.json", gru)
    panel = settings["panel"]
    panel["symbols"] = _write(tmp_path / "symbols.json", TICKERS)
    panel["inputs_removed"] = _write(tmp_path / "inputs-removed.json", REMOVED)
    panel["acceptance"] = _write(tmp_path / "accept.json",
                                 {"passes": True, "kept_inputs": {"failing_the_fill_gate": FILL_GATE}})
    origin = tmp_path / "zoo.py"
    origin.write_text("# recorded, never executed\n")
    settings["provenance"]["original_generator"] = {"path": str(origin), "sha256": _sha(origin)}
    settings["provenance"]["original_settings"] = _write(tmp_path / "old-settings.json", {"old": True})
    _write(tmp_path / "quarterly-run.json", {"grid": GRID, "other": 1})
    settings["grid"].update(path="../quarterly-run.json", value_hash=value_hash(GRID))
    settings["source_pins"]["files"] = []
    settings["dependencies"] = []
    settings["output_root"] = str(tmp_path / "runs")
    return Settings(tmp_path / "zoo" / "settings.json", settings)


class Settings:
    """A synthetic settings file the tests can edit and regenerate from."""

    def __init__(self, path, value):
        self.path, self.value = path, value
        self.save()

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.value, indent=1))
        return self.path

    def zoo(self):
        self.save()
        return vz.VolatilityZoo.from_file(self.path)


def _built(world):
    """Give the listed-context asset a stand-in pin so the listed documents can be generated."""
    world.value["listed_context"].update(panel=str(world.path.parent / "listed.parquet"), panel_sha256="a" * 64)
    return world.zoo()


def _unbuilt(world):
    """Withdraw the listed-context asset pin (the committed settings now carry it) so LB/LC/LE are blocked."""
    world.value["listed_context"].update(panel=None, panel_sha256=None)
    return world


def _cell(manifest, cell_id):
    return next(c for c in manifest["cells"] if c["id"] == cell_id)


def _doc(files, manifest, cell_id):
    return files[_cell(manifest, cell_id)["document"]]


# -- import and settings ---------------------------------------------------------------------------------------

def test_import_has_no_side_effects(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("I/O at import")
    monkeypatch.setattr(builtins, "open", refuse)
    monkeypatch.setattr(Path, "read_text", refuse)
    monkeypatch.setattr(Path, "read_bytes", refuse)
    monkeypatch.setattr(Path, "write_text", refuse)
    monkeypatch.setattr("sys.argv", ["not-a-verb"])
    importlib.reload(vz)
    assert set(vz.__all__) == {"VolatilityZoo", "main"}


@pytest.mark.parametrize("where", [(), ("stages", "1"), ("template",), ("training",), ("stages", "3"),
                                   ("input_sets", "sets", "I1"), ("listed_context",)])
def test_an_unknown_settings_key_refuses(world, where):
    block = world.value
    for key in where:
        block = block[key]
    block["surprise"] = 1
    with pytest.raises(ValueError, match="surprise"):
        world.zoo().files()


def test_a_template_hash_mismatch_refuses(world):
    world.value["template"]["sha256"] = "f" * 64
    with pytest.raises(ValueError, match="template.*sha256"):
        world.zoo().files()


def test_an_unreadable_pinned_file_refuses_with_its_name(world):
    world.value["panel"]["inputs_removed"]["path"] = "/nonexistent/inputs-removed.json"
    with pytest.raises(ValueError, match="inputs_removed.*cannot be read"):
        world.zoo().files()


def test_a_grid_other_than_the_pinned_one_refuses(world):
    world.value["grid"]["value_hash"] = "e" * 64
    with pytest.raises(ValueError, match="grid"):
        world.zoo().files()


def test_a_ticker_list_other_than_the_authorized_one_refuses(world):
    world.value["panel"]["tickers_sha256"] = "d" * 64
    with pytest.raises(ValueError, match="tickers"):
        world.zoo().files()


def test_fold_roles_other_than_the_settings_refuse(world):
    world.value["fold_table"]["folds_by_role"] = {"warmup": [1, 2], "scored": [3, 4, 5]}
    with pytest.raises(ValueError, match="fold"):
        world.zoo().files()


def test_a_nonpositive_local_multiplier_refuses(world):
    world.value["local_multiplier"] = 0
    with pytest.raises(ValueError, match="local_multiplier"):
        world.zoo().files()


# -- input sets ------------------------------------------------------------------------------------------------

def test_each_input_set_has_the_plans_count_and_each_nests_in_the_next():
    sets = vz.VolatilityZoo.from_file(SETTINGS).input_sets()
    assert {name: len(cols) for name, cols in sets.items()} == PLAN_COUNTS
    order = ["I0", "I1", "I2", "I3"]
    for small, large in zip(order, order[1:]):
        assert set(sets[small]) < set(sets[large])
    assert sets["I4"] == sets["I3"]


def test_the_control_input_set_is_the_recorded_fl21_arm(world):
    files = world.zoo().files()
    manifest = files["stage-1-manifest.json"]
    arm = _doc(files, manifest, "s1-i0-la")["arms"]["context_chain"]
    template = json.loads(Path(world.value["template"]["path"]).read_text())["arms"]["context_chain"]
    assert arm == template


def test_a_control_set_that_differs_from_the_template_arm_refuses(world):
    world.value["input_sets"]["sets"]["I0"]["columns"].reverse()
    with pytest.raises(ValueError, match="template"):
        world.zoo().files()


@pytest.mark.parametrize("name", ["rn_median", "term_slope_next"])
def test_a_removed_or_fill_gate_input_refuses(world, name):
    world.value["input_sets"]["sets"]["I1"]["columns"].append(name)
    with pytest.raises(ValueError, match=name):
        world.zoo().files()


def test_every_arm_lists_exactly_its_inputs_in_complete_columns(world):
    files = _built(world).files()
    for name, doc in files.items():
        if name.startswith("fit-"):
            arm = doc["arms"]["context_chain"]
            assert arm["complete_columns"] == arm["features"]


# -- losses ----------------------------------------------------------------------------------------------------

def _terms(doc):
    return {t["kind"]: t["weight"] for t in doc["training"]["losses"]}


@pytest.mark.parametrize("multiplier", [1.0, 2.0])
def test_the_loss_weight_rule_and_the_one_local_multiplier(world, multiplier):
    world.value["local_multiplier"] = multiplier
    files = _built(world).files()
    manifest = files["stage-1-manifest.json"]
    local = 0.5 * multiplier            # the synthetic template's tail_crps weight
    expect = {"la": {"crps": 1.0, "tail_crps": local}, "lb": {"crps": 1.0, "wing_twcrps": local},
              "lc": {"crps": 1.0, "tail_crps": local, "decision_brier": local},
              "ld": {"nll": 1.0, "tail_crps": local}, "le": {"nll": 1.0, "wing_twcrps": local}}
    for loss, terms in expect.items():
        assert _terms(_doc(files, manifest, f"s1-i2-{loss}")) == terms
        assert _cell(manifest, f"s1-i2-{loss}")["local_multiplier"] == multiplier


def test_la_and_ld_train_exactly_as_the_template_does(world):
    files = _built(world).files()
    manifest = files["stage-1-manifest.json"]
    for loss in UNLISTED:
        for i in range(5):
            doc = _doc(files, manifest, f"s1-i{i}-{loss.lower()}")
            assert "context_sources" not in doc["training"]
            assert "decision_context" not in doc["study"]
            assert doc["panel"] == world.value["panel"]["path"]


def test_lb_lc_le_bind_the_listed_context_once_it_is_built(world):
    files = _built(world).files()
    manifest = files["stage-1-manifest.json"]
    for loss in LISTED:
        doc = _doc(files, manifest, f"s1-i0-{loss.lower()}")
        sources = doc["training"]["context_sources"]
        assert sources == {k: ("fixed" if k == "tail_crps" else "declared") for k in _terms(doc) if k not in
                           ("crps", "nll")}
        assert doc["study"]["decision_context"] == "listed_context"
        assert doc["panel"] == world.value["listed_context"]["panel"]
        assert doc["panel_sha256"] == "a" * 64


def test_lb_lc_le_are_blocked_until_the_listed_context_asset_is_built(world, capsys):
    zoo = _unbuilt(world).zoo()
    files = zoo.files()
    manifest = files["stage-1-manifest.json"]
    blocked = {c["id"] for c in manifest["cells"] if c["status"] == "blocked"}
    assert blocked == {f"s1-i{i}-{loss.lower()}" for i in range(5) for loss in LISTED}
    assert all(_cell(manifest, b)["document"] is None and _cell(manifest, b)["document_identity"] is None
               and _cell(manifest, b)["blocked_by"] == ["listed-context asset not built"] for b in blocked)
    assert sum(name.startswith("fit-") for name in files) == 10
    zoo.write()
    assert vz.main(["check", str(world.path)]) == 3
    assert "listed-context asset not built" in capsys.readouterr().out


# -- binding refusals (generator and audit) ----------------------------------------------------------------------

def _audit_refuses(zoo, files, cell_id, edit, match):
    manifest = files["stage-1-manifest.json"]
    doc = copy.deepcopy(_doc(files, manifest, cell_id))
    edit(doc)
    entry = copy.deepcopy(_cell(manifest, cell_id))
    entry["document_identity"] = value_hash(doc)     # the binding rule itself refuses, not only the hash
    with pytest.raises(ValueError, match=match):
        zoo.audit(doc, entry)


def test_a_listed_term_without_a_decision_context_refuses(world):
    zoo = _built(world)
    _audit_refuses(zoo, zoo.files(), "s1-i0-lb", lambda d: d["study"].pop("decision_context"),
                   "decision_context")


def test_a_decision_context_without_a_listed_term_refuses(world):
    zoo = _built(world)
    _audit_refuses(zoo, zoo.files(), "s1-i0-la",
                   lambda d: d["study"].update(decision_context="listed_context"), "decision_context")


def test_a_listed_loss_set_naming_no_global_term_refuses(world):
    world.value["losses"]["LB"]["global"] = "tail_crps"
    with pytest.raises(ValueError, match="LB"):
        world.zoo().files()


# -- heads -------------------------------------------------------------------------------------------------------

def test_every_document_states_ticker_heads_and_only_i4_is_true(world):
    files = _built(world).files()
    manifest = files["stage-1-manifest.json"]
    for cell in manifest["cells"]:
        doc = files[cell["document"]]
        heads = doc["capacity"]["pooled"]["ticker_heads"]
        assert heads is (cell["input_set"] == "I4") is cell["ticker_heads"]
        assert doc["training"]["fixed_location"] is True


@pytest.mark.parametrize("cell_id, edit", [
    ("s1-i1-la", lambda d: d["capacity"]["pooled"].pop("ticker_heads")),
    ("s1-i1-la", lambda d: d["capacity"]["pooled"].update(ticker_heads=True)),
    ("s1-i4-la", lambda d: d["capacity"]["pooled"].pop("ticker_heads")),
    ("s1-i4-la", lambda d: d["capacity"]["pooled"].update(ticker_heads=False)),
])
def test_the_four_ticker_heads_refusals(world, cell_id, edit):
    zoo = world.zoo()
    _audit_refuses(zoo, zoo.files(), cell_id, edit, "ticker_heads")


# -- shared fields -----------------------------------------------------------------------------------------------

def test_every_document_carries_the_reference_population_folds_bounds_and_seeds(world):
    files = world.zoo().files()
    for name, doc in files.items():
        if not name.startswith("fit-"):
            continue
        assert doc["reference_population"] == {"eligible": "rn_proxy_eligible"}
        folds = doc["study"]["fold_table"]
        assert (folds["path"], folds["sha256"]) == (world.value["fold_table"]["path"],
                                                    world.value["fold_table"]["sha256"])
        assert folds["roles"] == ["warmup", "scored"] and folds["holdout_start"] == "2020-01-01"
        assert doc["date_upper_exclusive"] == doc["end_upper_exclusive"] == "2020-01-01"
        assert doc["training"]["seeds"] == [11, 29, 47]
        assert doc["tickers"] == TICKERS and doc["tickers_sha256"] == TICKERS_SHA256
        assert doc["output"].startswith(world.value["output_root"] + "/")
        assert "Changed from the recorded document" in doc["study"]["notes"]


def test_the_change_list_names_every_changed_key(world):
    files = world.zoo().files()
    cell = _cell(files["stage-1-manifest.json"], "s1-i1-ld")
    changed = {line.split(":")[0] for line in cell["changed"]}
    assert {"training.losses.0.kind", "training.seeds", "arms.context_chain.features", "reference_population",
            "output", "candidates.0.name",
            "candidates.0.adapters.pooled.0.params.width"} <= changed
    assert not any(key.startswith(("training.losses.1", "arms.context_chain.sequence_indices")) for key in changed)


# -- manifest and check ------------------------------------------------------------------------------------------

def test_the_manifest_records_every_cell_and_the_pins(world):
    files = world.zoo().files()
    manifest = files["stage-1-manifest.json"]
    assert len(manifest["cells"]) == 25
    pins = manifest["pins"]
    assert pins["tickers_sha256"] == TICKERS_SHA256
    assert pins["grid"]["value_hash"] == value_hash(GRID) and pins["grid"]["block"] == GRID
    assert pins["panel"]["sha256"] == world.value["panel"]["sha256"]
    assert pins["fold_table"]["sha256"] == world.value["fold_table"]["sha256"]
    assert pins["template"]["sha256"] == world.value["template"]["sha256"]
    assert pins["generator"]["source_sha256"] == _sha(vz.__file__)
    for cell in manifest["cells"]:
        assert {"id", "input_set", "inputs", "loss", "family", "components", "location", "ticker_heads",
                "context_sources", "decision_context", "document", "document_identity"} <= set(cell)
        if cell["status"] == "generated":
            doc = files[cell["document"]]
            assert cell["document_identity"] == value_hash(doc)
            assert cell["inputs"] == len(doc["arms"]["context_chain"]["features"]) == PLAN_COUNTS[cell["input_set"]]


def test_check_passes_on_written_files_and_fails_on_a_tampered_document(world, capsys):
    zoo = _built(world)
    zoo.write()
    assert vz.main(["check", str(world.path)]) == 0
    target = world.path.parent / "fit-s1-i2-ld.json"
    doc = json.loads(target.read_text())
    doc["training"]["learning_rate"] = 0.001
    target.write_text(json.dumps(doc, indent=2) + "\n")
    assert vz.main(["check", str(world.path)]) == 1
    out = capsys.readouterr().out
    assert "fit-s1-i2-ld.json" in out and "identity" in out


def test_check_reports_a_stray_document(world, capsys):
    zoo = world.zoo()
    zoo.write()
    (world.path.parent / "fit-s1-i9-zz.json").write_text("{}\n")
    assert vz.main(["check", str(world.path)]) == 1
    assert "fit-s1-i9-zz.json" in capsys.readouterr().out


def test_check_ignores_other_owners_files_and_still_flags_a_stray_fit_document(world, capsys):
    zoo = _built(world)
    zoo.write()
    for name in ("score-stage0-x.json", "run-listed-context-panel.json", "tune-settings.json"):
        (world.path.parent / name).write_text("{}\n")
    assert vz.main(["check", str(world.path)]) == 0
    assert [zoo.owns(n) for n in ("fit-anything.json", "stage-7-manifest.json", "tune-settings.json",
                                  "score-stage0-x.json", "settings.json")] == [True, True, False, False, False]
    (world.path.parent / "fit-s1-i9-zz.json").write_text("{}\n")
    capsys.readouterr()
    assert vz.main(["check", str(world.path)]) == 1
    out = capsys.readouterr().out
    assert "fit-s1-i9-zz.json" in out and "tune-settings.json" not in out and "score-stage0-x.json" not in out


def test_plan_prints_units_and_dependencies_and_writes_nothing(world, capsys):
    _unbuilt(world)
    world.value["stages"]["2"]["cells"] = ["s1-i0-la"]
    world.save()
    before = sorted(p.name for p in world.path.parent.iterdir())
    assert vz.main(["plan", str(world.path)]) in (0, 3)
    plan = json.loads(capsys.readouterr().out)
    units = {u["id"]: u for u in plan["units"]}
    assert units["s1-i0-la"]["needs"] == [] and units["s1-i0-la"]["kind"] == "fit"
    assert units["s1-i0-lb"]["status"] == "blocked"
    assert units["s2-i0-la-student3-free"]["needs"] == ["s1-i0-la"]
    assert sorted(p.name for p in world.path.parent.iterdir()) == before


# -- Stages 2 and 3 ----------------------------------------------------------------------------------------------

def test_stage_two_makes_family_by_location_and_reuses_its_stage_one_cell(world):
    world.value["stages"]["2"]["cells"] = ["s1-i2-ld"]
    files = world.zoo().files()
    manifest = files["stage-2-manifest.json"]
    cells = {c["id"]: c for c in manifest["cells"]}
    assert len(cells) == 6
    reused = cells["s2-i2-ld-gaussian3-fixed"]
    assert reused["status"] == "reuse" and reused["reuses"] == "s1-i2-ld"
    assert reused["document"] == "fit-s1-i2-ld.json"
    student = files[cells["s2-i2-ld-student3-free"]["document"]]
    assert student["training"]["family"] == {"kind": "student", "degrees": 5}
    assert student["training"]["fixed_location"] is False and student["training"]["components"] == 3
    five = files[cells["s2-i2-ld-gaussian5-fixed"]["document"]]
    assert "family" not in five["training"] and five["training"]["components"] == 5


def test_stage_two_refuses_an_unknown_stage_one_cell(world):
    world.value["stages"]["2"]["cells"] = ["s1-i9-la"]
    with pytest.raises(ValueError, match="s1-i9-la"):
        world.zoo().files()


def test_stage_three_controls_and_post_hoc_pools(world):
    world.value["stages"]["3"].update(loss="LD", pool_candidate="s1-i3-ld")
    files = world.zoo().files()
    manifest = files["stage-3-manifest.json"]
    cells = {c["id"]: c for c in manifest["cells"]}
    tcn = files[cells["s3-i3-ld-tcn"]["document"]]
    assert tcn["candidates"][0]["adapters"]["pooled"][0]["params"]["arch"] == "tcn"
    arm = tcn["arms"]["context_chain"]
    assert arm["features"][:22] == world.value["encoders"]["tcn"]["sequence"]
    assert arm["sequence_indices"] == [[i] for i in range(22)] and len(arm["features"]) == 73
    assert files[cells["s3-i3-ld-gru"]["document"]]["candidates"][0]["adapters"]["pooled"][0]["params"]["arch"] == "gru"
    assert cells["s3-control"]["reuses"] == "s1-i0-la"
    post = manifest["post_hoc"]
    pools = [u for u in post if u["kind"] == "pool"]
    assert [u["market_weight"] for u in pools] == [0.25, 0.5, 0.75]
    assert all(u["candidate"] == "s1-i3-ld" and u["needs"] == ["s1-i3-ld"] for u in pools)
    assert all(u["fit"] == "no fit" for u in post)
    assert [u["kind"] for u in post if u not in pools] == ["reference"]


def test_stage_two_and_three_write_nothing_while_their_cells_are_unchosen(world):
    assert set(world.zoo().files()) == {"stage-1-manifest.json"} | {
        f"fit-s1-i{i}-{loss.lower()}.json" for i in range(5) for loss in UNLISTED + LISTED}


# -- the committed files -----------------------------------------------------------------------------------------

def test_the_committed_files_are_the_generators_output_and_no_cell_is_blocked(capsys, zoo_source_root):
    assert vz.main(["check", str(SETTINGS)]) == 0
    out = capsys.readouterr().out
    assert "differs" not in out and "listed-context asset not built" not in out
    assert json.loads(out)["blocked"] == []
    zoo = vz.VolatilityZoo.from_file(SETTINGS)
    names = {p.name for p in ZOO_DIR.iterdir() if zoo.owns(p.name)}
    assert names == {"stage-1-manifest.json"} | {
        f"fit-s1-i{i}-{loss.lower()}.json" for i in range(5) for loss in UNLISTED + LISTED}
    assert len(names) == 26
    assert (ZOO_DIR / "settings.json").exists()


# -- one cell's variant: the Stage 5 tuner's document builder ---------------------------------------------------

VARIANT = {"training.learning_rate": 1e-4, "training.dropout": 0.0, "training.weight_decay": 1.0,
           "training.epochs": 10, "training.seeds": [11, 29, 47, 53, 71], "encoder.params.width": 8,
           "encoder.params.arch_params.hidden_size": 128, "family.components": 5, "local_multiplier": 4.0}
LABEL = "Stage 5 trial t001 of a tuner; written by the tuner, never hand-edit."


def _variant(zoo, cell_id, overrides, output="/tuning/t001"):
    return zoo.variant(cell_id, overrides, output=output, label=LABEL)


def test_a_variant_applies_its_overrides_and_passes_the_audit(world):
    zoo = world.zoo()
    before = copy.deepcopy(zoo.files())
    entry, doc = _variant(zoo, "s1-i2-ld", VARIANT)
    t = doc["training"]
    assert (t["learning_rate"], t["dropout"], t["weight_decay"], t["epochs"], t["components"]) == (
        1e-4, 0.0, 1.0, 10, 5)
    assert t["seeds"] == [11, 29, 47, 53, 71]
    for adapters in doc["candidates"][0]["adapters"].values():
        assert adapters[0]["params"]["width"] == 8 and adapters[0]["params"]["arch_params"]["hidden_size"] == 128
    assert t["losses"] == [{"kind": "nll", "weight": 1.0}, {"kind": "tail_crps", "weight": 0.5 * 4.0}]
    assert doc["output"] == "/tuning/t001" and doc["study"]["output"].startswith("/tuning/t001/")
    assert LABEL in doc["study"]["notes"] and "beside this document" not in doc["study"]["notes"]
    zoo.audit(doc, entry)
    assert entry["document_identity"] == value_hash(doc) and entry["document"] is None
    assert entry["overrides"]["training.learning_rate"] == {"value": 1e-4, "recorded": 0.0002}
    assert entry["overrides"]["local_multiplier"] == {"value": 4.0, "recorded": 1.0}
    assert zoo.files() == before


def test_keep_records_the_cells_own_values_and_changes_nothing_else(world):
    zoo = world.zoo()
    keep = vz.VolatilityZoo.KEEP
    targets = ["training.learning_rate", "encoder.params.width", "encoder.params.arch_params.hidden_size",
               "local_multiplier", "family.components", "training.epochs"]
    entry, doc = _variant(zoo, "s1-i0-la", {t: keep for t in targets})
    assert {t: v["recorded"] for t, v in entry["overrides"].items()} == {
        "training.learning_rate": 0.0002, "encoder.params.width": 64, "encoder.params.arch_params.hidden_size": 64,
        "local_multiplier": 1.0, "family.components": 3, "training.epochs": 5}
    assert all(v["value"] == v["recorded"] for v in entry["overrides"].values())
    files = zoo.files()
    generated = _doc(files, files["stage-1-manifest.json"], "s1-i0-la")
    assert doc["training"] == generated["training"] and doc["candidates"] == generated["candidates"]


def test_student_degrees_are_a_target_only_of_a_student_family(world):
    world.value["stages"]["2"]["cells"] = ["s1-i0-la"]
    zoo = world.zoo()
    _, doc = _variant(zoo, "s2-i0-la-student3-fixed", {"family.family.degrees": 30})
    assert doc["training"]["family"] == {"kind": "student", "degrees": 30}
    with pytest.raises(ValueError, match="absent"):
        _variant(zoo, "s1-i0-la", {"family.family.degrees": 30})


@pytest.mark.parametrize("target, match", [("optimizer.lr", "target"), ("training.momentum", "absent"),
                                           ("encoder.params.depth", "absent"), ("training", "target")])
def test_a_variant_refuses_an_unknown_or_absent_target(world, target, match):
    with pytest.raises(ValueError, match=match):
        _variant(world.zoo(), "s1-i0-la", {target: 1})


def test_a_variant_refuses_a_reused_unknown_or_blocked_cell(world):
    _unbuilt(world)
    world.value["stages"]["2"]["cells"] = ["s1-i0-la"]
    zoo = world.zoo()
    with pytest.raises(ValueError, match="reuses s1-i0-la"):
        _variant(zoo, "s2-i0-la-gaussian3-fixed", {})
    with pytest.raises(ValueError, match="unknown cell"):
        _variant(zoo, "s9-nothing", {})
    with pytest.raises(ValueError, match="blocked"):
        _variant(zoo, "s1-i0-lb", {})


def test_a_variant_value_the_settings_refuse_refuses(world):
    with pytest.raises(ValueError, match="local_multiplier"):
        _variant(world.zoo(), "s1-i0-la", {"local_multiplier": 0})


def _construct(doc, monkeypatch):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    monkeypatch.setattr(CDFExperiment, "_verify_provenance", lambda self: None)
    return CDFExperiment(doc)


@pytest.mark.parametrize("loss", UNLISTED)
@pytest.mark.parametrize("index", range(5))
def test_the_committed_documents_construct_under_cdf_experiment(monkeypatch, loss, index):
    pytest.importorskip("torch")
    doc = json.loads((ZOO_DIR / f"fit-s1-i{index}-{loss.lower()}.json").read_text())
    experiment = _construct(doc, monkeypatch)
    assert experiment.identity == _cell(json.loads((ZOO_DIR / "stage-1-manifest.json").read_text()),
                                        f"s1-i{index}-{loss.lower()}")["document_identity"]


@pytest.mark.parametrize("loss", LISTED)
def test_a_listed_document_constructs_under_cdf_experiment_once_its_asset_is_pinned(tmp_path, monkeypatch, loss,
                                                                                    zoo_source_root):
    pytest.importorskip("torch")
    settings = _committed_settings()
    settings["listed_context"].update(panel=str(tmp_path / "listed.parquet"), panel_sha256="a" * 64)
    path = tmp_path / "zoo" / "settings.json"
    path.parent.mkdir()
    settings["grid"]["path"] = str((ZOO_DIR / settings["grid"]["path"]).resolve())
    path.write_text(json.dumps(settings))
    files = vz.VolatilityZoo.from_file(path).files()
    doc = _doc(files, files["stage-1-manifest.json"], f"s1-i3-{loss.lower()}")
    _construct(doc, monkeypatch)
