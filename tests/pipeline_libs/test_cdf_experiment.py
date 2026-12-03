"""Focused adapter/capacity regression tests for ADR-0238."""
import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("torch")
pytest.importorskip("sklearn")

from dskit.pipeline.libs.predictive_cdf import TorchCDF


def model(backend="hf", **extra):
    pytest.importorskip("transformers" if backend == "hf" else "neuralforecast")
    adapters = {
        "hf": {"class": "dskit.pipeline.libs.transformers:HFSequenceEncoder",
               "params": {"model": "PatchTST", "config": {
                   "d_model": 4, "num_hidden_layers": 1, "num_attention_heads": 1,
                   "ffn_dim": 8, "patch_length": 4, "patch_stride": 3,
                   "norm_type": "layernorm", "scaling": None}}},
        "nf": {"class": "dskit.pipeline.libs.neuralforecast:NFSequenceEncoder",
               "params": {"model": "VanillaTransformer", "output_size": 8,
                          "settings": {"hidden_size": 4, "n_head": 1,
                          "conv_hidden_size": 8, "encoder_layers": 1,
                          "decoder_layers": 1, "dropout": 0.1}}},
    }
    return TorchCDF(encoder={"kind": "external",
        "sequence_indices": [[i] for i in range(22)], "context_indices": [22, 23],
        "adapter": adapters[backend]},
        losses=[{"kind": "crps", "weight": 1.0}, {"kind": "tail_crps", "weight": 1.0}],
        hidden=[2], epochs=2, batch_size=8, seeds=[11], device="cpu", **extra)


@pytest.mark.parametrize("backend", ["hf", "nf"])
def test_external_sequence_encoder_preserves_rows_and_gradients(backend):
    import torch
    torch.set_num_threads(1)
    m = model(backend)
    module = m._build_module(24).eval()
    x = torch.randn(3, 24, requires_grad=True)
    y = module(x)
    assert y.shape == (3, 9)
    torch.testing.assert_close(y, torch.cat([module(x[i:i+1]) for i in range(3)]),
                               atol=1e-5, rtol=1e-5)
    y.square().sum().backward()
    assert torch.isfinite(x.grad).all()
    assert x.grad[:, :4].abs().sum() > 0  # Older patches cannot be silently dropped.
    assert x.grad[:, 22:].abs().sum() > 0

def test_capacity_refuses_before_optimizer_and_constant_mask_is_training_only(tmp_path):
    from dskit.pipeline.libs.predictive_cdf import MixtureMLPCDF
    rng = np.random.default_rng(4)
    x = rng.normal(size=(24, 3))
    x[:, 2] = 7
    y = rng.normal(size=24)
    m = MixtureMLPCDF(hidden=[2], epochs=2, seeds=[11], device="cpu",
                      max_parameters=1, mask_constant_features=True, training_telemetry=True)
    with pytest.raises(ValueError, match="parameter budget"):
        m.fit(x, y, x[:4], y[:4])
    m = MixtureMLPCDF(hidden=[2], epochs=2, seeds=[11], device="cpu",
                      max_parameters=100, mask_constant_features=True, training_telemetry=True)
    m.fit(x, y, x[:4], y[:4])
    moved = x[:4].copy()
    moved[:, 2] = 100
    np.testing.assert_array_equal(m.curve(x[:4]).cdf([0.]), m.curve(moved).cdf([0.]))
    assert m.training_diagnostics[0]["optimizer_steps"] == 2
    assert m.training_diagnostics[0]["parameter_delta_l2"] > 0
    assert np.isfinite(m.training_diagnostics[0]["epoch_zero_monitor_loss"])
    m.save_checkpoint(tmp_path / "model")
    restored = MixtureMLPCDF.load_checkpoint(tmp_path / "model")
    np.testing.assert_array_equal(m.curve(moved).cdf([0.]), restored.curve(moved).cdf([0.]))


def test_atomic_fit_store_refuses_changed_identity_and_corruption(tmp_path):
    from dskit.pipeline.libs.cdf_experiment import AtomicFitStore, IntegrityError
    store = AtomicFitStore(tmp_path / "fit", {"config": "a"})
    store.publish({"x.json": b'{"v": 1}'})
    assert store.verify()["identity"] == store.identity
    with pytest.raises(IntegrityError):
        AtomicFitStore(tmp_path / "fit", {"config": "b"}).verify()
    (tmp_path / "fit" / "x.json").write_text("changed")
    with pytest.raises(IntegrityError):
        store.verify()


def test_admission_and_forecast_pairing():
    import pandas as pd
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment, IntegrityError
    frame = pd.DataFrame({"day": ["2020-01-01", "2020-01-02", "2020-02-01"],
                          "end": ["2020-01-31", "2020-02-01", "2020-03-01"]})
    assert CDFExperiment.disjoint_count(frame, "day", "end") == 2
    CDFExperiment.check_pairing(frame, frame.copy(), ["day"])
    with pytest.raises(IntegrityError):
        CDFExperiment.check_pairing(frame, frame.iloc[:2], ["day"])


def test_fixed_location_means_ignore_inputs_and_survive_a_checkpoint(tmp_path):
    from dskit.pipeline.libs.predictive_cdf import TorchCDF
    m = model("hf", fixed_location=True)
    rng = np.random.default_rng(7)
    x = rng.normal(size=(16, 24))
    y = rng.normal(size=16)
    def context(n, prefix):
        return [{"identity": [prefix+str(i)], "thresholds": [-2.5, -.5, .5, 2.5],
                 "weights": [.25]*4, "intervals": [[-2.5, -.5], [.5, 2.5]]}
                for i in range(n)]
    m.fit_decision_context(context(16, "f"), context(4, "c"))
    m.fit(x, y, x[:4], y[:4])
    means = m.curve(x[:4]).means
    np.testing.assert_allclose(means, means[:1].repeat(4, axis=0), atol=1e-6)
    assert m._checkpoint_settings()["fixed_location"] is True
    m.save_checkpoint(tmp_path / "fit")
    restored = TorchCDF.load_checkpoint(tmp_path / "fit")
    assert restored.fixed_location is True
    np.testing.assert_allclose(m.curve(x[:4]).cdf([-.5, .5]), restored.curve(x[:4]).cdf([-.5, .5]),
                               atol=1e-7, rtol=1e-6)


def test_fixed_location_is_absent_from_settings_by_default():
    assert "fixed_location" not in model("hf")._equivalence_settings()


@pytest.mark.parametrize("backend", ["hf", "nf"])
def test_external_fit_checkpoint_roundtrip(tmp_path, backend):
    from dskit.pipeline.libs.predictive_cdf import TorchCDF
    m = model(backend, training_telemetry=True, mask_constant_features=True)
    rng = np.random.default_rng(7)
    x = rng.normal(size=(16, 24))
    y = rng.normal(size=16)
    def context(n, prefix):
        return [{"identity": [prefix+str(i)], "thresholds": [-2.5,-.5,.5,2.5],
                 "weights": [.25]*4, "intervals": [[-2.5,-.5],[.5,2.5]]}
                for i in range(n)]
    m.fit_decision_context(context(16,"f"),context(4,"c"))
    m.fit(x,y,x[:4],y[:4])
    m.save_checkpoint(tmp_path / "fit")
    restored = TorchCDF.load_checkpoint(tmp_path / "fit")
    np.testing.assert_allclose(m.curve(x[:4]).cdf([-.5,.5]), restored.curve(x[:4]).cdf([-.5,.5]),
                               atol=1e-7,rtol=1e-6)


@pytest.fixture
def experiment_config(tmp_path):
    import json
    pd = pytest.importorskip("pandas")
    pytest.importorskip("pyarrow")
    pytest.importorskip("transformers")
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import AtomicFitStore
    cfg = json.loads(Path("children/index_options/configs/advanced-cdf-zoo.json").read_text())
    cfg["source_hashes"] = {}
    cfg["dependencies"] = {}
    cfg["tickers"] = ["AAA", "BBB"]
    cfg["arms"] = {"base": cfg["arms"]["base"]}
    cfg["candidates"] = cfg["candidates"][:1]
    cfg["candidates"][0]["adapters"]["pooled"] = cfg["candidates"][0]["adapters"]["unpooled"][-1:]
    cfg["training"].update(epochs=2,patience=None)
    cfg["capacity"]["pooled"].update(device="cpu",per_row=1000,head_per_row=1000)
    cfg["arms"]["base"].update(min_fit=2,min_cal=1)
    cfg["date_upper_exclusive"] = cfg["end_upper_exclusive"] = "2002-01-01"
    folds = tmp_path/"folds.jsonl"
    folds.write_text(json.dumps({"fold":1,"role":"scored","train_start":"2001-01-01",
        "train_end":"2001-01-25","val_start":"2001-02-01","val_end":"2001-02-03"})+"\n")
    cfg["study"]["fold_table"].update(path=str(folds),sha256=AtomicFitStore.file_hash(folds),
        holdout_start="2002-01-01",cal_n=5)
    cfg["output"] = str(tmp_path/"out")
    cfg["panel"] = str(tmp_path/"panel.parquet")
    rng = np.random.default_rng(100)
    rows = []
    for ticker in cfg["tickers"]:
        for date in list(pd.date_range("2001-01-01",periods=25))+list(pd.date_range("2001-02-01",periods=3)):
            row = {name:float(rng.normal()) for name in cfg["arms"]["base"]["features"]}
            row.update(symbol=ticker,quote_date=str(date.date()),expiry=str((date+pd.Timedelta(days=1)).date()),
                       settlement_date=str((date+pd.Timedelta(days=1)).date()),actual_calendar_dte=1.,
                       reference_scale=.03,terminal_return=float(rng.normal()*.03))
            rows.append(row)
    pd.DataFrame(rows).to_parquet(cfg["panel"])
    cfg["panel_sha256"] = AtomicFitStore.file_hash(cfg["panel"])
    return cfg



def test_full_train_refit_is_configured_and_purges_unsettled_labels(experiment_config):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    config = experiment_config
    config["refit_full_train"] = True
    exp = CDFExperiment(config)
    frame = exp.load_panel()
    fold = exp.study.plan.ids()[0]
    bands, groups, _ = exp._bands(frame, exp.study.plan.calendar(frame), fold,
                                  config["arms"]["base"])
    fit, diagnostic, scored = bands
    assert groups == ["AAA", "BBB"]
    assert set(fit.quote_date) == {f"2001-01-{day:02d}" for day in range(1, 26)}
    assert set(diagnostic.quote_date).issubset(set(fit.quote_date))
    assert fit.settlement_date.max() < scored.quote_date.min()
    assert diagnostic.settlement_date.max() < scored.quote_date.min()


def test_full_train_refit_refuses_patience(experiment_config):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    experiment_config["refit_full_train"] = True
    experiment_config["training"]["patience"] = 5
    with pytest.raises(ValueError, match="patience"):
        CDFExperiment(experiment_config)

def test_pooled_crash_after_first_shard_resumes_checkpoint_without_refit(experiment_config, monkeypatch):
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment, AtomicFitStore
    exp = CDFExperiment(experiment_config)
    original = AtomicFitStore.publish
    def crash(self, files):
        result = original(self,files)
        if self.path.name == "AAA" and self.path.parent.name == "scores":
            raise KeyboardInterrupt("simulated process loss after one ticker")
        return result
    monkeypatch.setattr(AtomicFitStore,"publish",crash)
    with pytest.raises(KeyboardInterrupt):
        exp.run("pooled")
    monkeypatch.setattr(AtomicFitStore,"publish",original)
    def no_refit(*args,**kwargs): raise AssertionError("completed fit was rerun")
    monkeypatch.setattr(TorchCDF,"fit",no_refit)
    exp.run("pooled")
    root = Path(experiment_config["output"])/"pooled/base/PatchTST/1/pooled"
    assert (root/"completed/complete.json").exists()
    assert (root/"scores/BBB/complete.json").exists()
    exp.run("pooled")  # A fully complete retry validates and retains both shards.


def test_tickers_sha256_refuses_any_other_inventory(experiment_config):
    import hashlib
    import json
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    tickers = experiment_config["tickers"]
    wire = json.dumps(sorted(tickers), separators=(",", ":")).encode()
    experiment_config["tickers_sha256"] = hashlib.sha256(wire).hexdigest()
    CDFExperiment(experiment_config)
    experiment_config["tickers"] = tickers[:-1]+["OTHER"]
    with pytest.raises(ValueError, match="tickers_sha256"):
        CDFExperiment(experiment_config)


def test_holdout_predicate_refused_before_panel_read(experiment_config):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment, IntegrityError
    experiment_config["date_upper_exclusive"] = "2003-01-01"
    with pytest.raises(IntegrityError,match="holdout"):
        CDFExperiment(experiment_config)


def _interrupt_after_one_score(config, monkeypatch):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment, AtomicFitStore
    from pathlib import Path
    exp = CDFExperiment(config)
    original = AtomicFitStore.publish
    def crash(self, files):
        result = original(self, files)
        if self.path.name == "AAA" and self.path.parent.name == "scores":
            raise KeyboardInterrupt("interrupted after publishing first shard")
        return result
    with monkeypatch.context() as patch:
        patch.setattr(AtomicFitStore, "publish", crash)
        with pytest.raises(KeyboardInterrupt):
            exp.run("pooled")
    return exp, Path(config["output"])/"pooled/base/PatchTST/1/pooled"


@pytest.mark.parametrize("manifest", ["fit/complete.json", "scores/AAA/complete.json"])
@pytest.mark.parametrize("payload", ["{", "[]", '{"identity":"x"}'])
def test_partial_resume_corrupt_manifest_halts_not_skips(experiment_config, monkeypatch, manifest, payload):
    from dskit.pipeline.libs.cdf_experiment import IntegrityError
    exp, root = _interrupt_after_one_score(experiment_config, monkeypatch)
    (root/manifest).write_text(payload)
    with pytest.raises(IntegrityError):
        exp.run("pooled")
    assert not (root/"skipped").exists()


def test_orphan_pooled_score_refuses_before_refit(experiment_config, monkeypatch):
    import shutil
    from dskit.pipeline.libs.cdf_experiment import IntegrityError
    exp, root = _interrupt_after_one_score(experiment_config, monkeypatch)
    shutil.rmtree(root/"fit")
    called = []
    def no_refit(*args, **kwargs):
        called.append(True)
        raise AssertionError("refit attempted")
    monkeypatch.setattr(TorchCDF, "fit", no_refit)
    with pytest.raises(IntegrityError):
        exp.run("pooled")
    assert called == []
    assert not (root/"skipped").exists()


def test_skip_marker_does_not_hide_corrupt_published_fit(experiment_config, monkeypatch):
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment, AtomicFitStore, IntegrityError
    exp = CDFExperiment(experiment_config)
    original = AtomicFitStore.publish
    def fail_after_score(self, files):
        result = original(self, files)
        if self.path.name == "AAA" and self.path.parent.name == "scores":
            raise ValueError("model-specific prediction failure")
        return result
    with monkeypatch.context() as patch:
        patch.setattr(AtomicFitStore,"publish",fail_after_score)
        exp.run("pooled")
    root = Path(experiment_config["output"])/"pooled/base/PatchTST/1/pooled"
    assert (root/"skipped").exists()
    (root/"fit/model/weights.pt").write_bytes(b"corruption")
    with pytest.raises(IntegrityError):
        exp.run("pooled")


def test_conflicting_terminal_states_refuse(experiment_config, monkeypatch):
    from dskit.pipeline.libs.cdf_experiment import IntegrityError
    exp, root = _interrupt_after_one_score(experiment_config, monkeypatch)
    (root/"skipped").mkdir()
    (root/"completed").mkdir()
    with pytest.raises(IntegrityError, match="conflicting"):
        exp.run("pooled")

@pytest.mark.parametrize("control", [{"max_parameters":1}, {"mask_constant_features":True},
                                     {"training_telemetry":True}])
def test_set_encoder_refuses_unsupported_mixture_controls(control):
    from dskit.pipeline.libs.predictive_cdf import SetMixtureCDF
    with pytest.raises(ValueError, match="unsupported"):
        SetMixtureCDF(nodes=1,node_features=1,tensor_indices=[0],mask_indices=[1],
                      context_indices=[2],hidden=[2],device="cpu",**control)


def test_set_parameter_count_refuses_unrelated_mlp_count():
    from dskit.pipeline.libs.predictive_cdf import SetMixtureCDF
    m = SetMixtureCDF(nodes=1,node_features=1,tensor_indices=[0],mask_indices=[1],
                      context_indices=[2],hidden=[2],device="cpu")
    with pytest.raises(ValueError, match="unsupported"):
        m.parameter_count(3)


@pytest.mark.parametrize("name, settings", [
    ("StudentMixtureMLPCDF", {"degrees":5}),
    ("DecisionWeightedMixtureMLPCDF", {"decision_weight":2}),
    ("SetMixtureCDF", {"nodes":1,"node_features":1,"tensor_indices":[0],
                       "mask_indices":[1],"context_indices":[2]})])
def test_unsupported_checkpoints_refuse_before_io(tmp_path, name, settings):
    from dskit.pipeline.libs import predictive_cdf
    cls = getattr(predictive_cdf,name)
    m = cls(device="cpu",**settings)
    with pytest.raises(ValueError, match="unsupported"):
        m.save_checkpoint(tmp_path/"save")
    with pytest.raises(ValueError, match="unsupported"):
        cls.load_checkpoint(tmp_path/"absent")
    assert list(tmp_path.iterdir()) == []


def test_unfitted_checkpoint_and_nonsequence_validation_refuse(tmp_path):
    from dskit.pipeline.libs.predictive_cdf import MixtureMLPCDF
    with pytest.raises(ValueError, match="fitted"):
        MixtureMLPCDF(device="cpu").save_checkpoint(tmp_path/"new")
    assert list(tmp_path.iterdir()) == []
    m = TorchCDF(encoder={"kind":"mlp"},losses=[{"kind":"crps","weight":1.},
                   {"kind":"tail_crps","weight":1.}],device="cpu")
    with pytest.raises(ValueError,match="sequence"):
        m.validate_encoder(3)


@pytest.mark.parametrize("band_index", [0, 20, -1])
@pytest.mark.parametrize("column,value", [("expiry", None), ("expiry", ""), ("quote_date", None), ("settlement_date", None),
    ("actual_calendar_dte", float("nan")), ("terminal_return", float("nan"))])
def test_bad_panel_contract_halts_all_bands(experiment_config, band_index, column, value):
    import pandas as pd
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment, AtomicFitStore, IntegrityError
    frame = pd.read_parquet(experiment_config["panel"])
    frame.loc[frame.index[band_index], column] = value
    frame.to_parquet(experiment_config["panel"])
    experiment_config["panel_sha256"] = AtomicFitStore.file_hash(experiment_config["panel"])
    with pytest.raises(IntegrityError):
        CDFExperiment(experiment_config).run("pooled")
    assert not list(Path(experiment_config["output"]).rglob("reason.json"))


@pytest.mark.parametrize("value", [None, "", "  "])
def test_pairing_rejects_shared_missing_identity(value):
    import pandas as pd
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment, IntegrityError
    frame = pd.DataFrame({"ticker": ["A"], "expiry": [value]})
    with pytest.raises(IntegrityError):
        CDFExperiment.check_pairing(frame, frame.copy(), ["ticker", "expiry"])


def test_resume_rejects_hash_valid_missing_forecast_identity(experiment_config, monkeypatch):
    import json
    import pandas as pd
    from dskit.pipeline.libs.cdf_experiment import AtomicFitStore, IntegrityError
    exp, root = _interrupt_after_one_score(experiment_config, monkeypatch)
    path = root/"scores/AAA"
    scores = pd.read_parquet(path/"scores.parquet")
    scores.loc[0, "expiry"] = None
    scores.to_parquet(path/"scores.parquet", index=False)
    manifest = json.loads((path/"complete.json").read_text())
    manifest["files"]["scores.parquet"] = AtomicFitStore.file_hash(path/"scores.parquet")
    (path/"complete.json").write_text(json.dumps(manifest))
    with pytest.raises(IntegrityError):
        exp.run("pooled")
    assert not (root/"skipped").exists()


def test_pairing_missing_schema_is_integrity_error():
    import pandas as pd
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment, IntegrityError
    with pytest.raises(IntegrityError):
        CDFExperiment.check_pairing(pd.DataFrame({"a":[1]}), pd.DataFrame({"a":[1]}), ["b"])


def test_missing_predicate_statistics_refuses_without_row_read(experiment_config, monkeypatch):
    import pandas as pd
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment, AtomicFitStore, IntegrityError
    frame = pd.read_parquet(experiment_config["panel"])
    frame.to_parquet(experiment_config["panel"], write_statistics=False)
    experiment_config["panel_sha256"] = AtomicFitStore.file_hash(experiment_config["panel"])
    def no_read(*args, **kwargs):
        raise AssertionError("rows read before metadata gate")
    monkeypatch.setattr(pd, "read_parquet", no_read)
    with pytest.raises(IntegrityError, match="temporal predicate"):
        CDFExperiment(experiment_config).load_panel()


@pytest.mark.parametrize("kind", ["declared_other_code", "loaded_other_code", "missing_anchor"])
def test_source_pins_bind_executing_tree_before_panel_access(experiment_config, tmp_path, monkeypatch, kind):
    import sys
    from pathlib import Path
    from dskit.pipeline.libs import cdf_experiment as runner
    from dskit.pipeline.libs import predictive_cdf as owner
    declared = tmp_path / "declared"
    runner_copy = declared / "dskit/pipeline/libs/cdf_experiment.py"
    owner_copy = declared / "dskit/pipeline/libs/predictive_cdf.py"
    runner_copy.parent.mkdir(parents=True)
    runner_copy.write_bytes(Path(runner.__file__).read_bytes())
    owner_copy.write_bytes(Path(owner.__file__).read_bytes())
    if kind == "declared_other_code":
        owner_copy.write_text("# An intact older checkout, not the executing implementation.\n")
    experiment_config["source_hashes"] = {
        str(p): runner.AtomicFitStore.file_hash(p) for p in [runner_copy, owner_copy]
    }
    if kind == "loaded_other_code":
        loaded = tmp_path / "third/dskit/pipeline/libs/predictive_cdf.py"
        loaded.parent.mkdir(parents=True)
        loaded.write_text("# A different imported checkout.\n")
        monkeypatch.setattr(sys.modules[owner.__name__], "__file__", str(loaded))
    if kind == "missing_anchor":
        del experiment_config["source_hashes"][str(runner_copy)]
    with pytest.raises(runner.IntegrityError, match="executing source|runner source"):
        runner.CDFExperiment(experiment_config)
    assert not Path(experiment_config["output"]).exists()


def test_identical_relocated_source_pins_are_compatible(experiment_config, tmp_path):
    from pathlib import Path
    from dskit.pipeline.libs import cdf_experiment as runner
    from dskit.pipeline.libs import predictive_cdf as owner
    declared = tmp_path / "old_checkout"
    paths = []
    from dskit.pipeline.libs import parquet as reader
    for module in [runner, owner, reader]:
        path = declared / Path(*module.__name__.split(".")).with_suffix(".py")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(Path(module.__file__).read_bytes())
        paths.append(path)
    experiment_config["source_hashes"] = {
        str(p): runner.AtomicFitStore.file_hash(p) for p in paths
    }
    runner.CDFExperiment(experiment_config)

@pytest.mark.parametrize("kind", ["duplicate_anchor", "outside_root", "missing_file", "lazy_owner"])
def test_source_pin_resolution_refuses_ambiguous_or_unavailable_owners(tmp_path, monkeypatch, kind):
    from types import SimpleNamespace
    from dskit.pipeline.libs import cdf_experiment as runner
    from pathlib import Path
    root = Path(runner.__file__).resolve().parents[3]
    anchor = tmp_path / "declared/dskit/pipeline/libs/cdf_experiment.py"
    anchor.parent.mkdir(parents=True)
    anchor.write_bytes(Path(runner.__file__).read_bytes())
    pins = {str(anchor): runner.AtomicFitStore.file_hash(anchor)}
    if kind == "duplicate_anchor":
        other = tmp_path / "second/dskit/pipeline/libs/cdf_experiment.py"
        pins[str(other)] = pins[str(anchor)]
    elif kind == "outside_root":
        other = tmp_path / "outside.py"
        other.write_text("# outside declared project\n")
        pins[str(other)] = runner.AtomicFitStore.file_hash(other)
    elif kind == "missing_file":
        pins[str(anchor.parent / "missing.py")] = "0" * 64
    else:
        import sys
        name = "dskit.pipeline.libs.torch_ts"
        other = anchor.parent / "torch_ts.py"
        other.write_bytes((root / "dskit/pipeline/libs/torch_ts.py").read_bytes())
        pins[str(other)] = runner.AtomicFitStore.file_hash(other)
        different = tmp_path / "different.py"
        different.write_text("# another import owner\n")
        monkeypatch.delitem(sys.modules, name, raising=False)
        find_spec = runner.importlib.util.find_spec
        monkeypatch.setattr(runner.importlib.util, "find_spec",
            lambda requested: SimpleNamespace(origin=str(different)) if requested == name else find_spec(requested))
    with pytest.raises(runner.IntegrityError, match="runner source|executing source"):
        runner.CDFExperiment._verify_source_pins(pins)

def test_source_pins_check_loaded_package_initializer(tmp_path, monkeypatch):
    import dskit
    from pathlib import Path
    from dskit.pipeline.libs import cdf_experiment as runner
    anchor = Path(runner.__file__)
    initializer = Path(dskit.__file__)
    pins = {str(p): runner.AtomicFitStore.file_hash(p) for p in (anchor, initializer)}
    other = tmp_path / "__init__.py"
    other.write_text("# different loaded package\n")
    monkeypatch.setattr(dskit, "__file__", str(other))
    with pytest.raises(runner.IntegrityError, match="executing source import owner"):
        runner.CDFExperiment._verify_source_pins(pins)


def test_source_pins_require_bounded_reader_owner():
    from pathlib import Path
    from dskit.pipeline.libs import cdf_experiment as runner
    pins = {str(Path(runner.__file__)): runner.AtomicFitStore.file_hash(runner.__file__)}
    with pytest.raises(runner.IntegrityError, match="bounded reader"):
        runner.CDFExperiment._verify_source_pins(pins)


def test_experiment_bounded_read_preserves_only_mature_rows(experiment_config, monkeypatch):
    import pandas as pd
    import pyarrow.dataset as ds
    from dskit.pipeline.libs import cdf_experiment as runner
    frame = pd.read_parquet(experiment_config["panel"])
    original_count = len(frame)
    excluded = frame.iloc[:2].copy()
    excluded.iloc[0, excluded.columns.get_loc("quote_date")] = "2002-01-01"
    excluded.iloc[1, excluded.columns.get_loc("settlement_date")] = "2002-01-01"
    pd.concat([frame, excluded]).to_parquet(experiment_config["panel"])
    experiment_config["panel_sha256"] = runner.AtomicFitStore.file_hash(experiment_config["panel"])
    assert len(runner.CDFExperiment(experiment_config).load_panel()) == original_count


def test_bounded_reader_source_drift_invalidates_experiment_pin(experiment_config, tmp_path):
    from pathlib import Path
    from dskit.pipeline.libs import cdf_experiment as runner, parquet as reader
    root = tmp_path / "declared"
    pins = {}
    for module in (runner, reader):
        target = root / Path(*module.__name__.split(".")).with_suffix(".py")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(Path(module.__file__).read_bytes())
        if module is reader:
            target.write_bytes(target.read_bytes() + b"\n# other reader\n")
        pins[str(target)] = runner.AtomicFitStore.file_hash(target)
    experiment_config["source_hashes"] = pins
    with pytest.raises(runner.IntegrityError, match="executing source"):
        runner.CDFExperiment(experiment_config)


def _reference_load_panel(self):
    """The pre-ADR-0270-lean body of ``CDFExperiment.load_panel``, kept verbatim as the equality reference."""
    import numpy as np
    import pandas as pd
    from dskit.pipeline.libs.cdf_experiment import IntegrityError
    c, s = self.config, self.config["study"]
    columns = list(dict.fromkeys([*s["identity"], s["group"], s["date"], s["end"],
        s["target"], s["reference"], s["horizon"],
        *(f for arm in c["arms"].values() for f in arm["features"]),
        *(f for arm in c["arms"].values() for f in arm["observed_columns"])]))
    from dskit.pipeline.libs.parquet import DateBoundedParquet
    bounds = {s["date"]: {"end_before": c["date_upper_exclusive"]},
              s["end"]: {"end_before": c["end_upper_exclusive"]}}
    if s["date"] == s["end"]:
        bounds[s["date"]]["end_before"] = min(
            c["date_upper_exclusive"], c["end_upper_exclusive"])
    try:
        frame = DateBoundedParquet(c["panel"], columns, bounds).read().to_pandas()
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise IntegrityError("invalid temporal predicate metadata or data") from error
    required = list(dict.fromkeys([*s["identity"], s["group"], s["date"],
                                   s["end"], s["horizon"]]))
    self.check_pairing(frame, frame, required)
    try:
        numeric = frame[[s["target"], s["reference"], s["horizon"]]].to_numpy(dtype=float)
        for key in (s["date"], s["end"]):
            pd.to_datetime(frame[key], format="%Y-%m-%d", errors="raise")
        features = list(dict.fromkeys(f for arm in c["arms"].values()
                                     for f in [*arm["features"], *arm["observed_columns"]]))
        inputs = frame[features].to_numpy(dtype=float)
        if (not np.isfinite(numeric).all() or np.isinf(inputs).any()
                or (frame[s["reference"]] <= 0).any()
                or (frame[s["horizon"]] <= 0).any()
                or (frame[s["end"]] < frame[s["date"]]).any()):
            raise IntegrityError("invalid panel labels, horizons, features or reference scales")
        self.study.plan.lock(frame)
    except (ValueError, TypeError, KeyError) as error:
        raise IntegrityError("invalid panel data contract") from error
    frame = frame[frame[s["group"]].isin(c["tickers"])].sort_values(s["identity"])
    self.check_pairing(frame, frame, s["identity"])
    return frame


def _rewrite_panel(config, edit):
    import pandas as pd
    from dskit.pipeline.libs.cdf_experiment import AtomicFitStore
    frame = edit(pd.read_parquet(config["panel"]))
    frame.to_parquet(config["panel"])
    config["panel_sha256"] = AtomicFitStore.file_hash(config["panel"])


def test_lean_load_panel_equals_the_reference_body_on_mixed_dtypes_order_and_a_foreign_ticker(experiment_config):
    import pandas as pd
    from pandas.testing import assert_frame_equal
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    feature = experiment_config["arms"]["base"]["features"][0]

    def edit(frame):
        frame[feature] = (frame[feature] * 100).round().astype("int64")     # an integer feature column
        foreign = frame.iloc[:3].copy()
        foreign["symbol"] = "ZZZ"                                           # not in config["tickers"]
        later = frame.copy()                                                # a second expiry on every (symbol, quote_date):
        later["expiry"] = later["settlement_date"] = (                      # the third identity key breaks the tie
            pd.to_datetime(later["expiry"]) + pd.Timedelta(days=1)).dt.strftime("%Y-%m-%d")
        later["actual_calendar_dte"] = 2.
        frame = pd.concat([frame, foreign, later], ignore_index=True)
        return frame.sample(frac=1.0, random_state=7).reset_index(drop=True)   # unsorted, integer labels = file order
    _rewrite_panel(experiment_config, edit)
    expected = _reference_load_panel(CDFExperiment(experiment_config))
    actual = CDFExperiment(experiment_config).load_panel()
    assert not expected.index.equals(pd.RangeIndex(len(expected))) and "ZZZ" not in set(actual["symbol"])
    assert_frame_equal(actual, expected, check_exact=True, check_index_type=True)
    assert actual.index.equals(expected.index) and list(actual.columns) == list(expected.columns)
    assert actual.duplicated(["symbol", "quote_date"]).any()               # the tie-break rows survived the filter
    assert actual[feature].dtype == "int64" and actual["symbol"].dtype == expected["symbol"].dtype
    actual[feature] = 0                              # the zero-copy read is not exposed: callers get a writable frame
    actual.iloc[0, actual.columns.get_loc("terminal_return")] = 1.0


def test_lean_load_panel_keeps_the_two_integrity_messages(experiment_config):
    import numpy as np
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment, IntegrityError
    feature = experiment_config["arms"]["base"]["features"][-1]
    original = experiment_config["panel"]
    import shutil
    shutil.copy(original, original + ".good")
    _rewrite_panel(experiment_config, lambda f: f.assign(**{feature: np.where(f.index == 3, np.inf, f[feature])}))
    with pytest.raises(IntegrityError, match="^invalid panel labels, horizons, features or reference scales$"):
        CDFExperiment(experiment_config).load_panel()
    shutil.copy(original + ".good", original)
    # a string feature that comes AFTER an inf feature must still win: the old whole-matrix cast raised first
    first, last = experiment_config["arms"]["base"]["features"][0], feature
    _rewrite_panel(experiment_config, lambda f: f.assign(**{
        first: np.where(f.index == 3, np.inf, f[first]), last: ["x"] * len(f)}))
    with pytest.raises(IntegrityError, match="^invalid panel data contract$"):
        CDFExperiment(experiment_config).load_panel()
    shutil.copy(original + ".good", original)
    _rewrite_panel(experiment_config, lambda f: f.assign(**{first: ["x"] * len(f)}))
    with pytest.raises(IntegrityError, match="^invalid panel data contract$"):
        CDFExperiment(experiment_config).load_panel()


def test_lean_load_panel_checks_every_arm_and_the_observed_columns(experiment_config):
    """An inf in a feature only the SECOND arm reads, or in an observed-only column, is still refused (lens B)."""
    import numpy as np
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment, IntegrityError
    base = experiment_config["arms"]["base"]
    experiment_config["arms"]["chain"] = dict(base, features=[*base["features"][:3], "extra_feat"],
                                              observed_columns=["obs_only"])
    import shutil
    original = experiment_config["panel"]
    _rewrite_panel(experiment_config, lambda f: f.assign(extra_feat=1.5, obs_only=0.5))
    shutil.copy(original, original + ".good")
    assert len(CDFExperiment(experiment_config).load_panel())
    for column in ("extra_feat", "obs_only"):
        shutil.copy(original + ".good", original)
        _rewrite_panel(experiment_config, lambda f, c=column: f.assign(**{c: np.where(f.index == 2, np.inf, f[c])}))
        with pytest.raises(IntegrityError, match="^invalid panel labels, horizons, features or reference scales$"):
            CDFExperiment(experiment_config).load_panel()


# -- the empirical baseline of a validation horizon its fit band never saw (ADR-0270) ---------------------------------------


def _horizon_panel(config, fitted, unseen_at=None, unseen=3.0):
    """Fit rows cycle through ``fitted`` horizons; validation rows sit at the first one, ``unseen_at`` at ``unseen``."""
    def edit(frame):
        fit = frame["quote_date"] < "2001-02-01"
        frame.loc[fit, "actual_calendar_dte"] = [fitted[i % len(fitted)] for i in range(int(fit.sum()))]
        frame.loc[~fit, "actual_calendar_dte"] = fitted[0]
        if unseen_at is not None:
            frame.loc[(frame["symbol"] == unseen_at[0]) & (frame["quote_date"] == unseen_at[1]), "actual_calendar_dte"] = unseen
        return frame
    _rewrite_panel(config, edit)


def _run_recording_baseline(config, monkeypatch):
    """Run the pooled queue; return the experiment, the shard dir and the (fitted model, curve input) per ticker."""
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    from dskit.pipeline.libs.predictive_cdf import HorizonEmpiricalCDF
    seen = []
    original = HorizonEmpiricalCDF.curve

    def record(self, x):
        seen.append((self, np.array(x, copy=True)))
        return original(self, x)
    monkeypatch.setattr(HorizonEmpiricalCDF, "curve", record)
    exp = CDFExperiment(config)
    exp.run("pooled")
    return exp, Path(config["output"])/"pooled/base/PatchTST/1/pooled/scores", seen


def _shard(scores_root, ticker):
    import json
    import pandas as pd
    return (pd.read_parquet(scores_root/ticker/"scores.parquet"),
            json.loads((scores_root/ticker/"link.json").read_text()))


@pytest.mark.parametrize("fitted, mapped_to, distance", [([1., 2., 5.], 2., 1.), ([1., 5.], 1., 2.)])
def test_an_unseen_validation_horizon_conditions_the_baseline_on_the_nearest_fitted_one(
        experiment_config, monkeypatch, fitted, mapped_to, distance):
    _horizon_panel(experiment_config, fitted, unseen_at=("AAA", "2001-02-01"))
    exp, scores_root, seen = _run_recording_baseline(experiment_config, monkeypatch)
    s = experiment_config["study"]
    scores, link = _shard(scores_root, "AAA")
    other, other_link = _shard(scores_root, "BBB")
    assert (link["baseline_unseen_horizon_rows"], link["baseline_unseen_horizon_max_distance"]) == (1, distance)
    assert (other_link["baseline_unseen_horizon_rows"], other_link["baseline_unseen_horizon_max_distance"]) == (0, 0)
    assert link["n"] == len(scores) == 3
    row = scores["quote_date"] == "2001-02-01"
    assert scores.loc[row, s["horizon"]].tolist() == [3.0]            # the scores frame keeps the true horizon
    assert scores.loc[~row, s["horizon"]].tolist() == [fitted[0]] * 2
    baseline, sent = seen[0]                                           # AAA is scored first
    assert sent[:, 0].tolist() == [mapped_to, fitted[0], fitted[0]]    # only the unseen row moved
    panel = exp.load_panel()
    truth = panel[panel[s["group"]] == "AAA"].set_index(list(s["identity"]))
    y = (truth[s["target"]]/truth[s["reference"]]).loc[list(map(tuple, scores[list(s["identity"])].to_numpy()))].to_numpy()
    # The reference: the same fitted baseline queried at the nearest fitted horizon, scored by the study's own scorer.
    reference = sent.copy()
    reference[:, 0] = [mapped_to, fitted[0], fitted[0]]
    values, _ = exp.study.scores(baseline.curve(reference), y, s["samples"], s["tail_intervals"], s["tail_points"])
    np.testing.assert_array_equal(scores["baseline_crps"].to_numpy(), values["crps"])
    with pytest.raises(KeyError):                                       # the estimator itself still refuses the raw horizon
        raw = reference.copy()
        raw[0, 0] = 3.0
        baseline.curve(raw)


def test_scores_without_an_unseen_horizon_equal_the_unmapped_behaviour(experiment_config, tmp_path, monkeypatch):
    import json
    from pandas.testing import assert_frame_equal
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    _horizon_panel(experiment_config, [1., 2., 5.])
    _, scores_root, _ = _run_recording_baseline(experiment_config, monkeypatch)
    previous = json.loads(json.dumps(experiment_config))
    previous["output"] = str(tmp_path/"previous")
    with monkeypatch.context() as patch:                               # the behaviour before the rule: the input passes through
        patch.setattr(CDFExperiment, "_nearest_fitted_horizons",
                      staticmethod(lambda fitted, queried: (queried, 0, 0.0)))
        _, previous_root, _ = _run_recording_baseline(previous, monkeypatch)
    for ticker in ("AAA", "BBB"):
        scores, link = _shard(scores_root, ticker)
        assert_frame_equal(scores, _shard(previous_root, ticker)[0], check_exact=True)
        assert link["baseline_unseen_horizon_rows"] == 0 and link["baseline_unseen_horizon_max_distance"] == 0


def test_two_unseen_horizons_in_one_name_map_separately_and_another_names_fit_band_does_not_count(
        experiment_config, monkeypatch):
    """AAA's fit band lacks 3 and 9 (BBB's holds 3): AAA's rows at 3 and 9 map to 2 and 5 (two rows, max distance 4,
    not the mean 2.5); BBB's row at 3 is seen in its OWN band and is not mapped (lens B)."""
    s = experiment_config["study"]

    def edit(frame):
        fit = frame["quote_date"] < "2001-02-01"
        for symbol, cycle in (("AAA", [1., 2., 5.]), ("BBB", [1., 2., 5., 3.])):
            rows = fit & (frame["symbol"] == symbol)
            frame.loc[rows, "actual_calendar_dte"] = [cycle[i % len(cycle)] for i in range(int(rows.sum()))]
        frame.loc[~fit, "actual_calendar_dte"] = 1.
        for symbol, date, horizon in (("AAA", "2001-02-01", 3.), ("AAA", "2001-02-02", 9.), ("BBB", "2001-02-01", 3.)):
            frame.loc[(frame["symbol"] == symbol) & (frame["quote_date"] == date), "actual_calendar_dte"] = horizon
        return frame
    _rewrite_panel(experiment_config, edit)
    exp, scores_root, seen = _run_recording_baseline(experiment_config, monkeypatch)
    scores, link = _shard(scores_root, "AAA")
    other, other_link = _shard(scores_root, "BBB")
    assert (link["baseline_unseen_horizon_rows"], link["baseline_unseen_horizon_max_distance"]) == (2, 4.0)
    assert (other_link["baseline_unseen_horizon_rows"], other_link["baseline_unseen_horizon_max_distance"]) == (0, 0)
    assert scores.sort_values("quote_date")[s["horizon"]].tolist() == [3., 9., 1.]
    assert other.sort_values("quote_date")[s["horizon"]].tolist() == [3., 1., 1.]
    baseline, sent = seen[0]
    assert sent[:, 0].tolist() == [2., 5., 1.]
    assert seen[1][1][:, 0].tolist() == [3., 1., 1.]
    panel = exp.load_panel()
    truth = panel[panel[s["group"]] == "AAA"].set_index(list(s["identity"]))
    y = (truth[s["target"]]/truth[s["reference"]]).loc[list(map(tuple, scores[list(s["identity"])].to_numpy()))].to_numpy()
    values, _ = exp.study.scores(baseline.curve(sent), y, s["samples"], s["tail_intervals"], s["tail_points"])
    for metric in ("crps", "tail_crps"):
        np.testing.assert_array_equal(scores["baseline_"+metric].to_numpy(), values[metric])
    np.testing.assert_array_equal(scores["baseline_weighted_crps"].to_numpy(),
                                  values["crps"]+s["tail_weight"]*values["tail_crps"])


# --- pooled.ticker_heads (ADR-0270 R1): one shared head instead of one per ticker -------------------

ZOO_IDENTITIES = {  # value_hash of committed documents, pinned on the code BEFORE the key existed
    "advanced-cdf-zoo": "2a78d320868c75aaa30fe48b42dff29a04ac303e65ce1404c13b5eca3a965a98",
    "run-strike-screen-fits-walkforward": "185425341d58939318f83bab238c7c5493b507e5b12042e2aefe43d17195db49",
}


def _reference_settings(exp, arm, adapter, regime, groups, nfit, hidden):
    """Verbatim copy of ``CDFExperiment._settings`` before the ticker_heads key (the identity reference)."""
    import copy
    c = exp.config
    width = len(arm["features"])
    params = copy.deepcopy(c["training"])
    params.update(encoder={"kind": "external", "adapter": adapter,
        "sequence_indices": arm["sequence_indices"], "context_indices": arm["context_indices"]},
        hidden=[hidden], mask_constant_features=True, training_telemetry=True)
    cap = c["capacity"][regime]
    params["max_parameters"] = min(cap["absolute"], int(nfit*cap["per_row"]))
    params["batch_size"] = min(c["capacity"][regime]["batch_size"], nfit)
    params["device"] = c["capacity"][regime]["device"]
    if regime == "pooled":
        params.update(head_features=list(range(width, width+len(groups))),
                      feature_indices=list(range(width)))
    return params


def _settings_of(exp, regime="pooled", groups=("AAA", "BBB")):
    arm = exp.config["arms"]["base"]
    adapter = exp.config["candidates"][0]["adapters"][regime][0]
    return exp._settings(arm, adapter, regime, list(groups), 50, 8)


def _reference_of(exp, regime="pooled", groups=("AAA", "BBB")):
    arm = exp.config["arms"]["base"]
    adapter = exp.config["candidates"][0]["adapters"][regime][0]
    return _reference_settings(exp, arm, adapter, regime, list(groups), 50, 8)


@pytest.mark.parametrize("name", sorted(ZOO_IDENTITIES))
def test_committed_documents_keep_their_identity_hash(name):
    import json
    from pathlib import Path
    from dskit.pipeline.base import value_hash
    document = json.loads(Path(f"children/index_options/configs/{name}.json").read_text())
    assert "ticker_heads" not in document["capacity"]["pooled"]
    assert value_hash(document) == ZOO_IDENTITIES[name]


@pytest.mark.parametrize("regime", ["pooled", "unpooled"])
def test_absent_ticker_heads_leaves_settings_identical_to_the_reference(experiment_config, regime):
    from dskit.pipeline.base import value_hash
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    assert "ticker_heads" not in experiment_config["capacity"]["pooled"]
    exp = CDFExperiment(experiment_config)
    assert exp.identity == value_hash(experiment_config)
    got, want = _settings_of(exp, regime), _reference_of(exp, regime)
    assert got == want
    assert ("head_features" in got) == (regime == "pooled")


def test_explicit_true_ticker_heads_equals_absent_settings_but_is_a_different_document(experiment_config):
    import copy
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    config = copy.deepcopy(experiment_config)
    config["capacity"]["pooled"]["ticker_heads"] = True
    explicit, absent = CDFExperiment(config), CDFExperiment(experiment_config)
    assert _settings_of(explicit) == _settings_of(absent) == _reference_of(absent)
    assert explicit.identity != absent.identity   # the document identity hashes the config as written


def test_ticker_heads_false_drops_head_features_and_keeps_the_feature_pick(experiment_config):
    import copy
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    config = copy.deepcopy(experiment_config)
    config["capacity"]["pooled"]["ticker_heads"] = False
    got, want = _settings_of(CDFExperiment(config)), _reference_of(CDFExperiment(experiment_config))
    width = len(config["arms"]["base"]["features"])
    assert "head_features" not in got
    assert got["feature_indices"] == list(range(width)) == want["feature_indices"]
    assert got == {k: v for k, v in want.items() if k != "head_features"}
    unpooled = _settings_of(CDFExperiment(config), "unpooled")
    assert unpooled == _reference_of(CDFExperiment(experiment_config), "unpooled")


@pytest.mark.parametrize("value", [0, 1, "false", None, [], 0.0])
def test_ticker_heads_must_be_a_bool(experiment_config, value):
    import copy
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    config = copy.deepcopy(experiment_config)
    config["capacity"]["pooled"]["ticker_heads"] = value
    with pytest.raises(ValueError, match="invalid capacity settings"):
        CDFExperiment(config)


def test_ticker_heads_is_refused_for_the_unpooled_regime(experiment_config):
    import copy
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    config = copy.deepcopy(experiment_config)
    config["capacity"]["unpooled"]["ticker_heads"] = False
    with pytest.raises(ValueError, match="invalid capacity settings"):
        CDFExperiment(config)


def _shared_head_config(config):
    import copy
    config = copy.deepcopy(config)
    config["capacity"]["pooled"]["ticker_heads"] = False
    return config


def test_the_shared_head_has_fewer_parameters_by_exactly_the_extra_heads(experiment_config):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    tickers, shared = CDFExperiment(experiment_config), CDFExperiment(_shared_head_config(experiment_config))
    arm, candidate = experiment_config["arms"]["base"], experiment_config["candidates"][0]
    admission = {g: {"fit_n": 20} for g in ("AAA", "BBB")}
    p_t, n_t = tickers._choose(arm, candidate, "pooled", ["AAA", "BBB"], admission)
    p_s, n_s = shared._choose(arm, candidate, "pooled", ["AAA", "BBB"], admission)
    assert p_t["hidden"] == p_s["hidden"]
    head = (p_t["hidden"][0]+1)*3*p_t["components"]
    assert n_t - n_s == head*(2-1)
    assert n_s == TorchCDF(**p_s).parameter_count(len(arm["features"]))


def test_head_budget_of_a_shared_head_is_measured_against_all_fit_rows(experiment_config):
    import copy
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    arm, candidate = experiment_config["arms"]["base"], experiment_config["candidates"][0]
    admission = {"AAA": {"fit_n": 10}, "BBB": {"fit_n": 10}}
    head = (experiment_config["capacity"]["pooled"]["head_widths"][0]+1)*3*experiment_config["training"]["components"]
    for heads, accepted in ((True, False), (False, True)):
        config = copy.deepcopy(experiment_config)
        config["capacity"]["pooled"].update(ticker_heads=heads, head_widths=[experiment_config["capacity"]["pooled"]["head_widths"][0]],
                                            head_per_row=head/15, per_row=1000, absolute=10**9)
        exp = CDFExperiment(config)
        if accepted:   # 15 rows per head budget: each ticker's 10 rows fail it, the pooled 20 pass it
            assert exp._choose(arm, candidate, "pooled", ["AAA", "BBB"], admission)[0]
        else:
            with pytest.raises(ValueError, match="no configuration meets parameter budget"):
                exp._choose(arm, candidate, "pooled", ["AAA", "BBB"], admission)


def _scored_frames(exp, root):
    """Reload the fit's checkpoint and score the validation band, as the shard writer did."""
    import json
    from dskit.pipeline.libs.predictive_cdf import TorchCDF
    frame = exp.load_panel()
    arm = exp.config["arms"]["base"]
    bands, groups, _ = exp._bands(frame, exp.study.plan.calendar(frame), 1, arm)
    metadata = json.loads((root/"fit/metadata.json").read_text())
    arrays, _ = exp._arrays(bands, arm, groups, "pooled", metadata["medians"])
    return TorchCDF.load_checkpoint(root/"fit/model"), bands, arrays


def test_shared_head_queue_completes_and_its_checkpoint_reloads_and_scores_identically(experiment_config):
    import json
    from pathlib import Path
    import pandas as pd
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    config = _shared_head_config(experiment_config)
    exp = CDFExperiment(config)
    exp.run("pooled")
    root = Path(config["output"])/"pooled/base/PatchTST/1/pooled"
    assert not (root/"skipped").exists(), (root/"skipped/reason.json").read_text()
    assert (root/"completed/complete.json").exists()
    summary = json.loads((root/"completed/summary.json").read_text())
    assert "head_features" not in summary["settings"] and summary["settings"]["feature_indices"] == [
        *range(len(config["arms"]["base"]["features"]))]
    state = json.loads((root/"fit/model/state.json").read_text())
    assert not state["settings"].get("head_features")
    model, bands, arrays = _scored_frames(exp, root)
    assert model.head_features == ()
    s = config["study"]
    for ticker in config["tickers"]:
        shard = pd.read_parquet(root/"scores"/ticker/"scores.parquet")
        assert len(shard) > 0
        curve = model.curve(arrays[2][(bands[2][s["group"]] == ticker).to_numpy()])
        for name in ("weights", "means", "scales"):
            stored = shard[[c for c in shard.columns if c.startswith(name) and c[len(name):].isdigit()]]
            np.testing.assert_allclose(getattr(curve, name), stored.to_numpy(), rtol=1e-6, atol=1e-7)
    # The head columns are inert: dropping them leaves every row's curve unchanged.
    narrow = model.curve(arrays[2][:5, :len(config["arms"]["base"]["features"])])
    np.testing.assert_allclose(narrow.means, model.curve(arrays[2][:5]).means, rtol=1e-6, atol=1e-7)


def test_ticker_head_queue_is_unchanged_by_the_key_existing(experiment_config):
    import json
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    CDFExperiment(experiment_config).run("pooled")
    root = Path(experiment_config["output"])/"pooled/base/PatchTST/1/pooled"
    assert (root/"completed/complete.json").exists()
    model, _, _ = _scored_frames(CDFExperiment(experiment_config), root)
    assert model.head_features == (len(experiment_config["arms"]["base"]["features"]),
                                   len(experiment_config["arms"]["base"]["features"])+1)
    assert json.loads((root/"completed/summary.json").read_text())["settings"]["head_features"]


@pytest.mark.parametrize("regime", ["pooled", "unpooled"])
def test_eval_rows_do_not_gate_training_admission(experiment_config, monkeypatch, regime):
    import pandas as pd
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import AtomicFitStore, CDFExperiment, IntegrityError

    config = experiment_config
    config["capacity"]["unpooled"].update(device="cpu", absolute=100000, per_row=1000)
    panel = pd.read_parquet(config["panel"])
    panel = panel[~((panel["symbol"] == "BBB")
                    & (panel["quote_date"] >= "2001-02-01"))]
    panel.to_parquet(config["panel"], index=False)
    config["panel_sha256"] = AtomicFitStore.file_hash(config["panel"])
    exp = CDFExperiment(config)
    frame = exp.load_panel()
    bands, groups, admission = exp._bands(
        frame, exp.study.plan.calendar(frame), 1, config["arms"]["base"])

    assert groups == ["AAA", "BBB"]
    assert admission["AAA"]["eligible"] and admission["AAA"]["val_n"] == 3
    assert admission["BBB"]["eligible"] and admission["BBB"]["val_n"] == 0
    assert len(bands[2]) == 3

    exp.run(regime)
    candidate = config["candidates"][0]["name"]
    units = ["pooled"] if regime == "pooled" else groups
    for unit in units:
        root = Path(config["output"])/regime/"base"/candidate/"1"/unit
        assert (root/"fit"/"complete.json").is_file()
        assert (root/"completed"/"complete.json").is_file()
        scoreable = unit == "pooled" or unit == "AAA"
        if scoreable:
            assert (root/"scores"/"AAA"/"complete.json").is_file()
        else:
            assert not (root/"scores").exists()

    def no_refit(*args, **kwargs):
        raise AssertionError("completed fit was refit on resume")
    monkeypatch.setattr(TorchCDF, "fit", no_refit)
    exp.run(regime)

    root = Path(config["output"])/regime/"base"/candidate/"1"/("pooled" if regime == "pooled" else "AAA")
    unexpected = root/"scores"/"BBB"
    unexpected.mkdir(parents=True)
    with pytest.raises(IntegrityError):
        exp.run(regime)
    import shutil
    shutil.rmtree(unexpected)
    shutil.rmtree(root/"scores"/"AAA")
    with pytest.raises(IntegrityError):
        exp.run(regime)


@pytest.mark.parametrize("regime", ["pooled", "unpooled"])
def test_all_eval_empty_still_fits_and_resumes(experiment_config, monkeypatch, regime):
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment

    config = experiment_config
    config["capacity"]["unpooled"].update(device="cpu", absolute=100000, per_row=1000)
    config["date_upper_exclusive"] = "2001-02-01"
    exp = CDFExperiment(config)
    frame = exp.load_panel()
    bands, groups, admission = exp._bands(
        frame, exp.study.plan.calendar(frame), 1, config["arms"]["base"])
    assert groups == ["AAA", "BBB"]
    assert all(admission[g]["eligible"] and admission[g]["val_n"] == 0 for g in groups)
    assert bands[2].empty

    exp.run(regime)
    candidate = config["candidates"][0]["name"]
    units = ["pooled"] if regime == "pooled" else groups
    for unit in units:
        root = Path(config["output"])/regime/"base"/candidate/"1"/unit
        assert (root/"fit"/"complete.json").is_file()
        assert (root/"completed"/"complete.json").is_file()
        assert not (root/"scores").exists()

    def no_refit(*args, **kwargs):
        raise AssertionError("completed empty-evaluation fit was refit on resume")
    monkeypatch.setattr(TorchCDF, "fit", no_refit)
    exp.run(regime)


@pytest.mark.parametrize(("observed", "refit"), [
    (False, False), (True, False), (False, True), (True, True),
])
def test_future_panel_changes_do_not_change_fit_or_checkpoint(
        experiment_config, tmp_path, observed, refit):
    import copy
    import json
    import pandas as pd
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import AtomicFitStore, CDFExperiment
    from dskit.pipeline.libs.predictive_cdf import TorchCDF

    first = experiment_config
    feature = first["arms"]["base"]["features"][0]
    if observed:
        first["arms"]["base"]["observed_columns"] = [feature]
    first["refit_full_train"] = refit
    first_exp = CDFExperiment(first)
    first_frame = first_exp.load_panel()
    first_bands, first_groups, _ = first_exp._bands(
        first_frame, first_exp.study.plan.calendar(first_frame), 1, first["arms"]["base"])

    second = copy.deepcopy(first)
    second["output"] = str(tmp_path/"second-out")
    second["panel"] = str(tmp_path/"second-panel.parquet")
    panel = pd.read_parquet(first["panel"])
    future = panel["quote_date"] >= "2001-02-01"
    panel.loc[future, feature] += 1000.0
    panel.loc[future, "terminal_return"] += 10.0
    panel.to_parquet(second["panel"], index=False)
    second["panel_sha256"] = AtomicFitStore.file_hash(second["panel"])
    second_exp = CDFExperiment(second)
    second_frame = second_exp.load_panel()
    second_bands, second_groups, _ = second_exp._bands(
        second_frame, second_exp.study.plan.calendar(second_frame), 1, second["arms"]["base"])

    assert first_exp.identity != second_exp.identity
    assert first_groups == second_groups == ["AAA", "BBB"]
    pd.testing.assert_frame_equal(first_bands[0], second_bands[0])
    pd.testing.assert_frame_equal(first_bands[1], second_bands[1])

    first_exp.run("pooled", limit=1)
    second_exp.run("pooled", limit=1)
    candidate = first["candidates"][0]["name"]
    roots = [Path(c["output"])/"pooled/base"/candidate/"1/pooled/fit"
             for c in (first, second)]
    assert AtomicFitStore.file_hash(roots[0]/"model/weights.pt") == AtomicFitStore.file_hash(roots[1]/"model/weights.pt")
    meta = [json.loads((root/"metadata.json").read_text()) for root in roots]
    assert meta[0]["features"] == meta[1]["features"]
    assert meta[0]["groups"] == meta[1]["groups"]
    assert meta[0]["medians"] == meta[1]["medians"]
    assert meta[0]["band_counts"][:2] == meta[1]["band_counts"][:2]
    settings = [json.loads((root.parent/"completed/summary.json").read_text())["settings"]
                for root in roots]
    assert settings[0] == settings[1]
    models = [TorchCDF.load_checkpoint(root/"model") for root in roots]
    np.testing.assert_array_equal(models[0].scaler.mean_, models[1].scaler.mean_)
    np.testing.assert_array_equal(models[0].scaler.scale_, models[1].scaler.scale_)


@pytest.mark.parametrize("refit", [False, True])
@pytest.mark.parametrize("val_mode", ["empty", "starts_late"])
def test_chronology_uses_configured_validation_boundary_without_rows(
        experiment_config, monkeypatch, refit, val_mode):
    import pandas as pd
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment, IntegrityError

    config = experiment_config
    if val_mode == "empty":
        config["date_upper_exclusive"] = "2001-02-01"
    if refit:
        config["refit_full_train"] = True
    exp = CDFExperiment(config)
    frame = exp.load_panel()
    fold = exp.study.plan.ids()[0]
    fit, cal, val = exp.study.plan.bands(
        frame, fold, exp.study.plan.calendar(frame))
    cal = cal.copy()
    cal.loc[cal.index[-1], "settlement_date"] = "2001-02-02"
    if val_mode == "empty":
        val = val.iloc[:0]
    else:
        val = val[val["quote_date"] > "2001-02-01"]
        assert not val.empty and val["quote_date"].min() > "2001-02-01"
    monkeypatch.setattr(exp.study.plan, "bands", lambda *_: (fit, cal, val))

    with pytest.raises(IntegrityError, match="chronological purge boundary"):
        exp._bands(frame, exp.study.plan.calendar(frame), fold, config["arms"]["base"])



@pytest.fixture
def forecast_experiment(experiment_config):
    import pandas as pd
    from dskit.pipeline.libs.cdf_experiment import AtomicFitStore, CDFExperiment
    cfg = experiment_config
    cfg["date_upper_exclusive"] = cfg["end_upper_exclusive"] = "2001-02-01"
    cfg["refit_full_train"] = True
    frame = pd.read_parquet(cfg["panel"])
    frame["q10"], frame["q90"], frame["market_ok"] = -1., 1., 1
    frame.loc[frame.quote_date == "2001-02-03", "settlement_date"] = "2001-04-01"
    frame.to_parquet(cfg["panel"], index=False)
    cfg["panel_sha256"] = AtomicFitStore.file_hash(cfg["panel"])
    spec = {"fold": 1, "arm": "base", "candidate": cfg["candidates"][0]["name"],
            "start": "2001-02-01", "end_before": "2001-03-01", "output": cfg["output"]+"-forecasts",
            "z_grid": [-2., 0., 2.], "grid_labels": ["m2", "0", "p2"], "batch_rows": 2,
            "proxy": {"columns": ["q10", "q90"], "probabilities": [.1, .9],
                      "eligible": "market_ok", "units": "z", "tail_width": 4.},
            "calibration": {"max_rows": 100, "knots": 11}}
    return CDFExperiment(cfg), spec


def test_public_forecast_projects_features_preserves_tail_and_never_scores(forecast_experiment, monkeypatch):
    import pandas as pd
    from pathlib import Path
    from dskit.pipeline.libs.parquet import DateBoundedParquet
    from dskit.pipeline.libs.predictive_cdf import ChronologicalCDFStudy
    exp, spec = forecast_experiment
    def forbidden(*args, **kwargs):
        raise AssertionError("forecast scoring or repeat fit invoked")
    monkeypatch.setattr(ChronologicalCDFStudy, "scores", forbidden)
    exp.run("pooled")
    monkeypatch.setattr(TorchCDF, "fit", forbidden)
    read = DateBoundedParquet.read
    projections = []
    def checked_read(reader):
        if reader.bounds.get("quote_date", {}).get("start") == spec["start"]:
            assert "terminal_return" not in reader.columns
            projections.append(list(reader.columns))
        else:
            assert reader.bounds["quote_date"]["end_before"] <= spec["start"]
            assert reader.bounds["settlement_date"]["end_before"] <= spec["start"]
        return read(reader)
    monkeypatch.setattr(DateBoundedParquet, "read", checked_read)
    result = exp.forecast(spec)
    assert len(projections) == 1
    out = pd.read_parquet(Path(spec["output"])/"forecasts.parquet")
    assert len(out) == 6
    assert (out.settlement_date == "2001-04-01").sum() == 2
    assert not {"terminal_return", "y", "pit", "model_crps"} & set(out)
    assert np.isfinite(out.filter(regex="_cdf_").to_numpy()).all()
    assert result["rows"] == 6
    before = (Path(spec["output"])/"complete.json").read_bytes()
    assert exp.forecast(spec)["rows"] == 6
    assert (Path(spec["output"])/"complete.json").read_bytes() == before
    assert not list(Path(exp.config["output"]).rglob("scores.parquet"))


@pytest.mark.parametrize("change", ["early", "late", "holdout", "outcome_feature", "missing_fit"])
def test_public_forecast_refuses_invalid_boundary_or_identity(forecast_experiment, change):
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import IntegrityError
    exp, spec = forecast_experiment
    if change == "early":
        spec["start"] = "2001-01-31"
    elif change == "late":
        spec["start"] = "2001-02-02"
    elif change == "holdout":
        spec["end_before"] = "2002-01-02"
    elif change == "outcome_feature":
        spec["proxy"]["columns"][0] = "terminal_return"
    with pytest.raises((ValueError, IntegrityError)):
        exp.forecast(spec)
    assert not Path(spec["output"]).exists()


def test_atomic_store_independently_pinned_manifest(tmp_path):
    from dskit.pipeline.libs.cdf_experiment import AtomicFitStore, IntegrityError
    store = AtomicFitStore(tmp_path / "pinned", {"recipe": "first"})
    store.publish({"payload.bin": b"original"})
    digest = AtomicFitStore.file_hash(store.path / "complete.json")
    verify = getattr(AtomicFitStore, "verify_pinned", None)
    assert callable(verify), "independent manifest verification is missing"
    assert verify(store.path, digest) == store.verify()
    (store.path / "payload.bin").write_bytes(b"changed")
    with pytest.raises(IntegrityError):
        verify(store.path, digest)


def test_atomic_pinned_manifest_cannot_select_replacement_inventory(tmp_path):
    from dskit.pipeline.libs.cdf_experiment import AtomicFitStore, IntegrityError
    import json
    store = AtomicFitStore(tmp_path / "pinned", {"recipe": "first"})
    store.publish({"payload.bin": b"original"})
    digest = AtomicFitStore.file_hash(store.path / "complete.json")
    verify = getattr(AtomicFitStore, "verify_pinned", None)
    assert callable(verify), "independent manifest verification is missing"
    (store.path / "payload.bin").write_bytes(b"replacement")
    record = json.loads((store.path / "complete.json").read_text())
    record["files"]["payload.bin"] = AtomicFitStore.file_hash(store.path / "payload.bin")
    (store.path / "complete.json").write_text(json.dumps(record))
    with pytest.raises(IntegrityError):
        verify(store.path, digest)

def test_atomic_pinned_verifier_uses_captured_record(tmp_path, monkeypatch):
    """Swapping a manifest during payload verification cannot select new hashes."""
    import json
    from dskit.pipeline.libs.cdf_experiment import AtomicFitStore, IntegrityError
    store = AtomicFitStore(tmp_path/"captured", {"run": "one"})
    store.publish({"payload": b"original"})
    manifest = store.path/"complete.json"
    original = manifest.read_bytes()
    digest = store.file_hash(manifest)
    captured_read = type(manifest).read_bytes
    def swap_after_read(path):
        raw = captured_read(path)
        if path == manifest:
            (store.path/"payload").write_bytes(b"replacement")
            replacement = json.loads(raw)
            replacement["files"]["payload"] = store.file_hash(store.path/"payload")
            manifest.write_text(json.dumps(replacement))
        return raw
    monkeypatch.setattr(type(manifest), "read_bytes", swap_after_read)
    with pytest.raises(IntegrityError, match="content hash"):
        AtomicFitStore.verify_pinned(store.path, digest)
    manifest.write_bytes(original)


@pytest.mark.parametrize("case", ["unknown", "identity", "missing", "extra", "wrong_pin"])
def test_atomic_pinned_manifest_refusals(tmp_path, case):
    import json
    from dskit.pipeline.libs.cdf_experiment import AtomicFitStore, IntegrityError
    store = AtomicFitStore(tmp_path/"pinned", {"run": "one"})
    store.publish({"payload": b"original"})
    manifest = store.path/"complete.json"
    record = json.loads(manifest.read_bytes())
    if case == "unknown":
        record["other"] = 1
    elif case == "identity":
        record["identity"] = True
    elif case == "missing":
        (store.path/"payload").unlink()
    elif case == "extra":
        (store.path/"extra").write_bytes(b"extra")
    manifest.write_text(json.dumps(record))
    digest = "0"*64 if case == "wrong_pin" else store.file_hash(manifest)
    with pytest.raises(IntegrityError):
        AtomicFitStore.verify_pinned(store.path, digest)


def test_grid_method_public_quantile_average_and_score_are_the_grid_owners():
    from dskit.pipeline.libs.cdf_grid_methods import GridCDFMethod, _Grid, _QuantileGrid
    z = np.arange(-3, 3.01, .5)
    weights = np.array([.25, 1, 1, 1, 1, 1, .25, 1, 1, 1, 1, 1, .25])
    grid = _Grid(z, [str(v) for v in z], weights, 4.)
    from scipy.stats import norm
    one, two = norm.cdf(z - .5)[None, :], norm.cdf(z + .5)[None, :]
    knots, levels, cdf = GridCDFMethod.quantile_average_rows(np.stack([one, two], axis=1), z, 4., 199)
    inverse = _QuantileGrid(grid, 199)
    np.testing.assert_array_equal(knots, (inverse.invert(one) + inverse.invert(two)) / 2)
    np.testing.assert_array_equal(cdf, inverse.locate(knots)[1])
    np.testing.assert_array_equal(levels, inverse.p)
    np.testing.assert_allclose(cdf[0, 6], .5, atol=.01)            # symmetric seeds, median at zero
    y = np.array([.2])
    np.testing.assert_array_equal(GridCDFMethod.grid_score_rows(one, y, z, weights, 4.), grid.score(one, y))


def test_the_telemetry_switch_leaves_weights_alone_and_removes_the_monitor_loss():
    from dskit.pipeline.libs.predictive_cdf import MixtureMLPCDF
    rng = np.random.default_rng(4)
    x, y = rng.normal(size=(24, 3)), rng.normal(size=24)
    on = MixtureMLPCDF(hidden=[2], epochs=2, seeds=[11], device="cpu", training_telemetry=True).fit(x, y, x[:4], y[:4])
    off = MixtureMLPCDF(hidden=[2], epochs=2, seeds=[11], device="cpu", training_telemetry=False).fit(x, y, x[:4], y[:4])
    np.testing.assert_array_equal(on.curve(x).cdf([0.]), off.curve(x).cdf([0.]))
    assert off.training_diagnostics == [] and off.monitor_losses == []


def test_experiment_refuses_nonboolean_optional_switches():
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    assert {"training_telemetry", "raise_fit_errors"} <= CDFExperiment.OPTIONAL_KEYS
    for key in ("training_telemetry", "raise_fit_errors"):
        with pytest.raises(ValueError, match="experiment keys"):
            CDFExperiment({key: "yes"})


def test_parameter_movement_is_known_without_telemetry(monkeypatch):
    import torch
    from dskit.pipeline.libs.predictive_cdf import MixtureMLPCDF
    rng = np.random.default_rng(4)
    x, y = rng.normal(size=(24, 3)), rng.normal(size=24)
    settings = {"hidden": [2], "epochs": 1, "seeds": [11, 29], "device": "cpu", "training_telemetry": False}
    moved = MixtureMLPCDF(**settings).fit(x, y, x[:4], y[:4])
    assert moved.parameters_moved == [True, True] and moved.training_diagnostics == []
    monkeypatch.setattr(torch.optim.AdamW, "step", lambda self, closure=None: None)
    assert MixtureMLPCDF(**settings).fit(x, y, x[:4], y[:4]).parameters_moved == [False, False]


def _machine(monkeypatch, cuda=False, mps=False):
    import torch
    monkeypatch.setattr(torch.cuda, "is_available", lambda: cuda)
    monkeypatch.setattr(torch.backends.mps, "is_available", lambda: mps)


@pytest.mark.parametrize("device", ["cpu", "cuda", "mps", "auto"])
def test_capacity_accepts_every_device_kind(experiment_config, monkeypatch, device):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    _machine(monkeypatch, mps=True)
    experiment_config["training"]["deterministic"] = False   # MPS cannot be deterministic
    experiment_config["capacity"]["pooled"]["device"] = device
    CDFExperiment(experiment_config)


def test_capacity_refuses_an_unknown_device_and_an_unavailable_explicit_mps(experiment_config, monkeypatch):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    _machine(monkeypatch)
    experiment_config["capacity"]["pooled"]["device"] = "tpu"
    with pytest.raises(ValueError, match="invalid capacity settings"):
        CDFExperiment(experiment_config)
    experiment_config["capacity"]["pooled"]["device"] = "mps"
    with pytest.raises(ValueError, match="MPS is not available"):
        CDFExperiment(experiment_config)


def test_deterministic_training_is_refused_at_construction_where_auto_means_mps(experiment_config, monkeypatch):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    experiment_config["capacity"]["pooled"]["device"] = "auto"
    experiment_config["training"]["deterministic"] = True
    _machine(monkeypatch)
    CDFExperiment(experiment_config)
    _machine(monkeypatch, mps=True)
    with pytest.raises(ValueError, match="deterministic"):
        CDFExperiment(experiment_config)


def test_auto_identity_is_the_document_hash_on_every_machine(experiment_config, monkeypatch):
    from dskit.pipeline.base import value_hash
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    experiment_config["capacity"]["pooled"]["device"] = "auto"
    experiment_config["training"]["deterministic"] = False   # MPS cannot be deterministic
    identities = set()
    for cuda, mps in ((False, False), (False, True), (True, True)):
        _machine(monkeypatch, cuda, mps)
        identities.add(CDFExperiment(experiment_config).identity)
    assert identities == {value_hash(experiment_config)}


CELL = "pooled/base/PatchTST/1/pooled"


def _other_device_label(monkeypatch, label="cpu:0"):
    """From here on every "auto" request resolves to a differently named, equally real CPU device."""
    import torch
    from dskit.pipeline.libs import predictive_cdf
    original = predictive_cdf._MixtureParameterCDF._checked_device
    monkeypatch.setattr(predictive_cdf._MixtureParameterCDF, "_checked_device", staticmethod(
        lambda requested, deterministic: label if requested == "auto" else original(requested, deterministic)))
    load = torch.load       # torch.load has no "cpu:0" location tag; the tensors are on the CPU either way
    monkeypatch.setattr(torch, "load", lambda path, map_location=None, **kw: load(
        path, map_location="cpu" if map_location == label else map_location, **kw))


def _json(path):
    import json
    return json.loads(path.read_text())


def test_auto_run_records_the_resolved_device_and_an_explicit_run_adds_nothing(
        experiment_config, monkeypatch, capsys):
    import json
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    _machine(monkeypatch)
    out = Path(experiment_config["output"])
    explicit = json.loads(json.dumps(experiment_config))
    explicit["output"] = str(out.parent/"explicit")
    experiment_config["capacity"]["pooled"]["device"] = "auto"
    CDFExperiment(experiment_config).run("pooled")
    CDFExperiment(explicit).run("pooled")
    assert "WARNING: auto cell used more than one device" not in capsys.readouterr().err   # one device: quiet
    auto_root, plain_root = out/CELL, Path(explicit["output"])/CELL
    summary = _json(auto_root/"completed/summary.json")
    assert summary["settings"]["device"] == "auto"
    assert summary["device"] == {"requested": "auto", "fitted_on": "cpu", "scored_on": ["cpu"],
                                 "mixed_devices": False}
    assert _json(auto_root/"fit/metadata.json")["device"] == {"requested": "auto", "resolved": "cpu"}
    state = _json(auto_root/"fit/model/state.json")
    assert state["settings"]["device"] == "cpu" and state["device_requested"] == "auto"
    for ticker in ("AAA", "BBB"):
        assert _json(auto_root/"scores"/ticker/"link.json")["device"] == "cpu"
    status = _json(out/"status-pooled-0.json")
    assert (status["devices"], status["mixed_devices"], status["mixed_cells"]) == (["cpu"], False, [])
    # the explicit document: not one new key anywhere, in any artifact the run writes
    plain = _json(plain_root/"completed/summary.json")
    assert set(plain) == {"parameters", "settings", "groups", "diagnostics", "best_epochs", "total_epochs",
                          "checkpoint"}
    assert set(_json(plain_root/"fit/metadata.json")) == {
        "medians", "features", "groups", "target_normalization", "elapsed_seconds", "band_counts",
        "band_dates", "observed_fit_counts"}
    assert set(_json(plain_root/"fit/model/state.json")) == set(state) - {"device_requested"}
    for ticker in ("AAA", "BBB"):
        assert set(_json(plain_root/"scores"/ticker/"link.json")) == {
            "checkpoint", "n", "baseline_unseen_horizon_rows", "baseline_unseen_horizon_max_distance"}
    status = _json(Path(explicit["output"])/"status-pooled-0.json")
    assert set(status) == {"status", "updated"}


def test_a_cell_fitted_and_part_scored_on_one_device_and_resumed_on_another_reports_both(
        experiment_config, monkeypatch, capsys):
    """The shard that was scored before the interruption keeps its device; the summary and status say so."""
    from pathlib import Path
    _machine(monkeypatch)
    experiment_config["capacity"]["pooled"]["device"] = "auto"
    exp, root = _interrupt_after_one_score(experiment_config, monkeypatch)
    assert _json(root/"scores/AAA/link.json")["device"] == "cpu"
    capsys.readouterr()
    _other_device_label(monkeypatch)
    exp.run("pooled")
    assert f"WARNING: auto cell used more than one device: {root}\n" in capsys.readouterr().err
    assert _json(root/"scores/AAA/link.json")["device"] == "cpu"           # untouched: it was skipped
    assert _json(root/"scores/BBB/link.json")["device"] == "cpu:0"
    summary = _json(root/"completed/summary.json")
    assert summary["device"] == {"requested": "auto", "fitted_on": "cpu", "scored_on": ["cpu", "cpu:0"],
                                 "mixed_devices": True}
    status = _json(Path(experiment_config["output"])/"status-pooled-0.json")
    assert status["status"] == "queue_exhausted"
    assert status["devices"] == ["cpu", "cpu:0"] and status["mixed_devices"] is True
    assert status["mixed_cells"] == [str(root)]
    exp.run("pooled")      # a verified, already complete cell keeps being reported as mixed
    assert _json(Path(experiment_config["output"])/"status-pooled-0.json")["mixed_devices"] is True


def test_a_fit_resumed_on_another_device_than_it_was_fitted_is_flagged_even_with_one_scoring_device(
        experiment_config, monkeypatch):
    """The _fit resume branch: the fit and its checkpoint exist, nothing was scored, the machine differs."""
    import shutil
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    _machine(monkeypatch)
    experiment_config["capacity"]["pooled"]["device"] = "auto"
    exp = CDFExperiment(experiment_config)
    exp.run("pooled")
    root = Path(experiment_config["output"])/CELL
    shutil.rmtree(root/"completed")
    shutil.rmtree(root/"scores")
    _other_device_label(monkeypatch)
    seen = []
    original = TorchCDF.load_checkpoint.__func__
    monkeypatch.setattr(TorchCDF, "load_checkpoint", classmethod(
        lambda cls, path, device=None: seen.append(device) or original(cls, path, device)))
    monkeypatch.setattr(TorchCDF, "fit", lambda *a, **k: (_ for _ in ()).throw(AssertionError("refit")))
    exp.run("pooled")
    assert seen == ["auto"]                 # the config's request, not the checkpoint's recorded device
    assert _json(root/"completed/summary.json")["device"] == {
        "requested": "auto", "fitted_on": "cpu", "scored_on": ["cpu:0"], "mixed_devices": True}
    assert {_json(root/"scores"/t/"link.json")["device"] for t in ("AAA", "BBB")} == {"cpu:0"}
    status = _json(Path(experiment_config["output"])/"status-pooled-0.json")
    assert (status["devices"], status["mixed_devices"]) == (["cpu", "cpu:0"], True)


def test_an_explicit_resume_restores_with_its_own_device_and_records_nothing_new(
        experiment_config, monkeypatch):
    import shutil
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    _machine(monkeypatch)
    exp = CDFExperiment(experiment_config)
    exp.run("pooled")
    root = Path(experiment_config["output"])/CELL
    shutil.rmtree(root/"completed")
    shutil.rmtree(root/"scores")
    seen = []
    original = TorchCDF.load_checkpoint.__func__
    monkeypatch.setattr(TorchCDF, "load_checkpoint", classmethod(
        lambda cls, path, device=None: seen.append(device) or original(cls, path, device)))
    exp.run("pooled")
    assert seen == ["cpu"]
    assert "device" not in _json(root/"completed/summary.json")
    assert "device" not in _json(root/"scores/AAA/link.json")


def test_a_shard_that_carries_no_device_is_reported_unknown_never_guessed():
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    link = {"checkpoint": "x", "n": 1}
    assert CDFExperiment._shard_devices([link, {**link, "device": "cuda"}, {**link, "device": "cuda"}]) == [
        "cuda", "unknown"]


# ---- deterministic CUDA under "auto": refused where the machine cannot launch it ----

def _auto_deterministic(config):
    config["capacity"]["pooled"]["device"] = "auto"
    config["training"]["deterministic"] = True


def test_auto_resolving_to_cuda_refuses_deterministic_without_the_cublas_workspace(
        experiment_config, monkeypatch):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    _auto_deterministic(experiment_config)
    _machine(monkeypatch, cuda=True)
    monkeypatch.delenv("CUBLAS_WORKSPACE_CONFIG", raising=False)
    with pytest.raises(ValueError, match="CUBLAS_WORKSPACE_CONFIG"):
        CDFExperiment(experiment_config)
    monkeypatch.setenv("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
    assert CDFExperiment(experiment_config).identity       # launched properly: fine
    monkeypatch.setenv("CUBLAS_WORKSPACE_CONFIG", ":0:0")
    with pytest.raises(ValueError, match="CUBLAS_WORKSPACE_CONFIG"):
        CDFExperiment(experiment_config)


def test_auto_that_resolves_to_cpu_needs_no_cublas_workspace(experiment_config, monkeypatch):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    _auto_deterministic(experiment_config)
    _machine(monkeypatch)
    monkeypatch.delenv("CUBLAS_WORKSPACE_CONFIG", raising=False)
    CDFExperiment(experiment_config)


def test_explicit_cuda_keeps_its_construction_and_its_per_cell_skip_exactly_as_before(
        experiment_config, monkeypatch):
    """Pre-existing behaviour, pinned so a change to it is deliberate: it constructs, then each cell skips."""
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    experiment_config["capacity"]["pooled"]["device"] = "cuda"
    experiment_config["training"]["deterministic"] = True
    _machine(monkeypatch, cuda=True)
    monkeypatch.delenv("CUBLAS_WORKSPACE_CONFIG", raising=False)
    exp = CDFExperiment(experiment_config)
    exp.run("pooled")
    reason = _json(Path(experiment_config["output"])/CELL/"skipped/reason.json")["reason"]
    assert "CUBLAS_WORKSPACE_CONFIG" in reason


# ---- MPS: an op the device lacks is a refusal, never a permanent skip ----

def test_mps_gaussian_decision_log_is_refused_at_experiment_construction(experiment_config, monkeypatch):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    experiment_config["training"]["deterministic"] = False
    experiment_config["training"]["losses"].append({"kind": "decision_log", "weight": 1.})
    for device in ("mps", "auto"):
        experiment_config["capacity"]["pooled"]["device"] = device
        _machine(monkeypatch, mps=True)
        with pytest.raises(ValueError, match="decision_log.*MPS"):
            CDFExperiment(experiment_config)
    _machine(monkeypatch)                      # auto means CPU here: the document is fine
    CDFExperiment(experiment_config)


MPS_OP = NotImplementedError("The operator 'aten::foo' is not currently implemented for the MPS device.")


@pytest.mark.parametrize("error", [
    MPS_OP, RuntimeError("MPS backend out of memory"),
    RuntimeError("Placeholder storage has not been allocated on MPS device!"),
    RuntimeError("Invalid buffer size: 512.00 GiB"),         # real MPS: torch.empty(2**37, device="mps")
    TypeError("Cannot convert a MPS Tensor to float64 dtype as the MPS framework doesn't support float64."),
    TypeError("the mps device cannot do this"), RuntimeError("Mps failure")])
@pytest.mark.parametrize("device", ["mps", "auto"])
def test_an_mps_op_failure_raises_instead_of_publishing_a_terminal_skip(
        experiment_config, monkeypatch, device, error):
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    experiment_config["training"]["deterministic"] = False
    experiment_config["capacity"]["pooled"]["device"] = device
    _machine(monkeypatch, mps=True)
    exp = CDFExperiment(experiment_config)
    monkeypatch.setattr(CDFExperiment, "_choose", lambda *a, **k: (_ for _ in ()).throw(error))
    with pytest.raises(type(error), match=str(error)[:20]):
        exp.run("pooled")
    assert not (Path(experiment_config["output"])/CELL/"skipped").exists()


@pytest.mark.parametrize("device, mps, cuda, error", [
    ("cpu", False, False, MPS_OP),                           # off MPS the same error is the old visible skip
    ("auto", False, False, MPS_OP),
    ("cpu", False, False, RuntimeError("Invalid buffer size: 512.00 GiB")),
    ("cpu", False, False, TypeError("Cannot convert a MPS Tensor to float64 dtype")),
    ("cpu", True, False, RuntimeError("MPS backend out of memory")),   # an MPS machine, but this regime is CPU
    ("cuda", True, True, TypeError("Cannot convert a MPS Tensor to float64 dtype")),
    ("auto", False, True, RuntimeError("Invalid buffer size: 1.00 GiB")),   # auto resolves to CUDA here
    ("mps", True, False, ValueError("nonfinite loss")),      # on MPS only the device's own failures change
    ("mps", True, False, RuntimeError("some other runtime failure")),
    ("mps", True, False, RuntimeError("bad timestamps in the panel")),   # "mps" inside a word is not MPS
    ("mps", True, False, TypeError("timestamps must be datetime-like")),
    ("mps", True, False, TypeError("invalid buffer size: 512.00 GiB")),   # the buffer phrase is RuntimeError only
    ("mps", True, False, AssertionError("MPS parity"))])    # AssertionError stays a visible skip
def test_everything_else_is_still_a_visible_skip(experiment_config, monkeypatch, device, mps, cuda, error):
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    experiment_config["training"]["deterministic"] = False
    experiment_config["capacity"]["pooled"]["device"] = device
    _machine(monkeypatch, cuda, mps)
    exp = CDFExperiment(experiment_config)
    monkeypatch.setattr(CDFExperiment, "_choose", lambda *a, **k: (_ for _ in ()).throw(error))
    exp.run("pooled")
    assert _json(Path(experiment_config["output"])/CELL/"skipped/reason.json")["reason"] == str(error)


# -- complete_columns: a fit and a forecast use complete rows only (ADR-0330 Amendment 2, Decision 4) ---------------------


def _complete_bands(config):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    exp = CDFExperiment(config)
    frame = exp.load_panel()
    bands, groups, _ = exp._bands(frame, exp.study.plan.calendar(frame), 1, config["arms"]["base"])
    return exp, frame, bands, groups


def _blank(config, cells):
    """Write NaN into (column, symbol, quote_date) cells of the panel and re-pin its hash."""
    def edit(frame):
        for column, symbol, date in cells:
            frame.loc[(frame["symbol"] == symbol) & (frame["quote_date"] == date), column] = np.nan
        return frame
    _rewrite_panel(config, edit)


def test_absent_complete_columns_keeps_validation_columns_bands_and_identity(experiment_config, monkeypatch):
    import pandas as pd
    from dskit.pipeline.base import value_hash
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    from dskit.pipeline.libs.parquet import DateBoundedParquet
    assert "complete_columns" not in experiment_config["arms"]["base"]
    feature = experiment_config["arms"]["base"]["features"][0]
    _blank(experiment_config, [(feature, "AAA", "2001-01-03")])
    read, columns = DateBoundedParquet.read, []
    monkeypatch.setattr(DateBoundedParquet, "read", lambda r: (columns.append(list(r.columns)), read(r))[1])
    exp, frame, bands, groups = _complete_bands(experiment_config)
    assert exp.identity == value_hash(experiment_config)
    reference = _reference_load_panel(CDFExperiment(experiment_config))
    assert columns[0] == columns[-1] == list(reference.columns)
    pd.testing.assert_frame_equal(frame, reference)
    assert groups == ["AAA", "BBB"]
    raw = exp.study.plan.bands(frame, 1, exp.study.plan.calendar(frame))
    for got, want in zip(bands, raw):
        pd.testing.assert_frame_equal(got, want[want["symbol"].isin(groups)])   # the NaN row is kept, as today
    assert frame[feature].isna().sum() == 1


def test_empty_complete_columns_keeps_the_rows_but_is_a_different_document(experiment_config):
    import copy
    import pandas as pd
    feature = experiment_config["arms"]["base"]["features"][0]
    _blank(experiment_config, [(feature, "AAA", "2001-01-03")])
    empty = copy.deepcopy(experiment_config)
    empty["arms"]["base"]["complete_columns"] = []
    absent_exp, absent_frame, absent_bands, _ = _complete_bands(experiment_config)
    empty_exp, empty_frame, empty_bands, _ = _complete_bands(empty)
    pd.testing.assert_frame_equal(absent_frame, empty_frame)
    for a, e in zip(absent_bands, empty_bands):
        pd.testing.assert_frame_equal(a, e)
    assert absent_exp.identity != empty_exp.identity   # the document is hashed as written


def test_complete_columns_drop_incomplete_rows_from_every_band(experiment_config):
    import copy
    first, second = experiment_config["arms"]["base"]["features"][:2]
    cells = [(first, "AAA", "2001-01-03"), (second, "BBB", "2001-01-05"),     # fit band
             (first, "AAA", "2001-01-24"),                                    # calibration band
             (second, "BBB", "2001-02-02")]                                   # validation band
    _blank(experiment_config, cells)
    _, _, absent, _ = _complete_bands(copy.deepcopy(experiment_config))
    experiment_config["arms"]["base"]["complete_columns"] = [first, second]
    _, _, bands, groups = _complete_bands(experiment_config)
    assert groups == ["AAA", "BBB"]
    for kept, everything in zip(bands, absent):
        assert len(kept) < len(everything)
        assert kept[[first, second]].notna().all().all()
        complete = everything[everything[[first, second]].notna().all(axis=1)]
        assert list(kept.index) == list(complete.index)


def test_complete_columns_and_observed_columns_must_both_pass(experiment_config):
    first = experiment_config["arms"]["base"]["features"][0]
    _rewrite_panel(experiment_config, lambda f: f.assign(obs_a=1.0, obs_b=np.nan))
    _blank(experiment_config, [("obs_a", "AAA", "2001-01-04"),               # neither observed: observed drops it
                               (first, "BBB", "2001-01-06")])                # incomplete: complete drops it
    experiment_config["arms"]["base"].update(observed_columns=["obs_a", "obs_b"], complete_columns=[first])
    exp, frame, bands, _ = _complete_bands(experiment_config)
    fit, everything = bands[0], exp.study.plan.bands(frame, 1, exp.study.plan.calendar(frame))[0]
    keep = everything[["obs_a", "obs_b"]].notna().any(axis=1) & everything[first].notna()
    assert list(fit.index) == list(everything[keep].index) and len(fit) == len(everything) - 2


def test_complete_columns_over_the_features_leave_nothing_to_fill(experiment_config, monkeypatch):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    features = experiment_config["arms"]["base"]["features"]
    _blank(experiment_config, [(features[i % len(features)], "AAA" if i % 2 else "BBB", f"2001-01-{i+1:02d}")
                               for i in range(0, 24, 3)] + [(features[-1], "AAA", "2001-02-03")])
    experiment_config["arms"]["base"]["complete_columns"] = list(features)
    seen = []
    original = CDFExperiment._arrays

    def recording(self, bands, arm, *args, **kwargs):
        seen.extend(bool(np.isnan(b[arm["features"]].to_numpy(float)).any()) for b in bands)
        return original(self, bands, arm, *args, **kwargs)
    monkeypatch.setattr(CDFExperiment, "_arrays", recording)
    exp, _, bands, groups = _complete_bands(experiment_config)
    arrays, _ = exp._arrays(bands, experiment_config["arms"]["base"], groups, "unpooled")
    for array, band in zip(arrays, bands):
        np.testing.assert_array_equal(array, band[features].to_numpy(float).astype("float32"))   # no value filled
    exp.run("pooled", limit=1)
    assert len(seen) > 3 and not any(seen)


def test_forecast_target_keeps_only_complete_rows_that_pass_observed_too(forecast_experiment):
    import pandas as pd
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    exp, spec = forecast_experiment
    config = exp.config
    first = config["arms"]["base"]["features"][0]
    _rewrite_panel(config, lambda f: f.assign(obs=1.0))
    _blank(config, [(first, "AAA", "2001-02-02"), ("obs", "BBB", "2001-02-03")])
    config["arms"]["base"].update(complete_columns=[first], observed_columns=["obs"])
    exp = CDFExperiment(config)
    exp.run("pooled")
    result = exp.forecast(spec)
    out = pd.read_parquet(Path(spec["output"])/"forecasts.parquet")
    assert result["rows"] == len(out) == 4
    pairs = set(zip(out.symbol, out.quote_date))
    assert not {("AAA", "2001-02-02"), ("BBB", "2001-02-03")} & pairs


@pytest.mark.parametrize("value", ["feature", [1], [""], [None], ["dup", "dup"], {"a": 1}, None])
def test_complete_columns_refuses_a_malformed_list(experiment_config, value):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    feature = experiment_config["arms"]["base"]["features"][0]
    if value == ["dup", "dup"]:
        value = [feature, feature]
    experiment_config["arms"]["base"]["complete_columns"] = value
    with pytest.raises(ValueError, match="^invalid arm complete columns$"):
        CDFExperiment(experiment_config)


def test_complete_columns_refuses_a_column_the_panel_lacks(experiment_config):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment, IntegrityError
    base = experiment_config["arms"]["base"]
    observed = dict(experiment_config, arms={"base": dict(base, observed_columns=["no_such_column"])})
    with pytest.raises(IntegrityError, match="^invalid temporal predicate metadata or data$"):
        CDFExperiment(observed).load_panel()   # the refusal a missing observed column meets today
    experiment_config["arms"]["base"] = dict(base, complete_columns=["no_such_column"])
    exp = CDFExperiment(experiment_config)
    with pytest.raises(IntegrityError, match="^invalid temporal predicate metadata or data$"):
        exp.load_panel()


def test_forecast_needs_every_listed_complete_column_not_just_one(forecast_experiment):
    import pandas as pd
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    exp, spec = forecast_experiment
    config = exp.config
    first, second = config["arms"]["base"]["features"][:2]
    _blank(config, [(first, "AAA", "2001-02-02"), (second, "BBB", "2001-02-03")])   # each misses only one column
    config["arms"]["base"].update(complete_columns=[first, second])
    exp = CDFExperiment(config)
    exp.run("pooled")
    result = exp.forecast(spec)
    out = pd.read_parquet(Path(spec["output"])/"forecasts.parquet")
    assert result["rows"] == len(out) == 4
    assert not {("AAA", "2001-02-02"), ("BBB", "2001-02-03")} & set(zip(out.symbol, out.quote_date))


def test_a_complete_column_that_is_no_feature_is_loaded_and_applied_in_the_fit_and_the_forecast(
        forecast_experiment, monkeypatch):
    import pandas as pd
    from pathlib import Path
    from dskit.pipeline.libs.parquet import DateBoundedParquet
    exp, spec = forecast_experiment
    config = exp.config
    assert "obs" not in config["arms"]["base"]["features"]
    _rewrite_panel(config, lambda f: f.assign(obs=1.0))
    _blank(config, [("obs", "AAA", "2001-01-03"), ("obs", "BBB", "2001-02-03")])      # one fit row, one forecast row
    read, projections = DateBoundedParquet.read, []
    monkeypatch.setattr(DateBoundedParquet, "read", lambda r: (
        projections.append((r.bounds["quote_date"].get("start"), list(r.columns))), read(r))[1])
    _, _, absent, _ = _complete_bands(config)
    projections.clear()
    config["arms"]["base"].update(complete_columns=["obs"])
    exp, frame, bands, _ = _complete_bands(config)
    assert projections and all("obs" in columns for _, columns in projections)        # loaded, though no feature
    assert frame["obs"].isna().sum() == 1                                             # the fit side only
    assert all(band["obs"].notna().all() for band in bands) and len(bands[0]) == len(absent[0]) - 1
    exp.run("pooled")
    projections.clear()
    result = exp.forecast(spec)
    forecast = [columns for start, columns in projections if start == spec["start"]]
    assert len(forecast) == 1 and "obs" in forecast[0]                                # the target read projects it
    out = pd.read_parquet(Path(spec["output"])/"forecasts.parquet")
    assert result["rows"] == len(out) == 5
    assert ("BBB", "2001-02-03") not in set(zip(out.symbol, out.quote_date))


def test_the_arm_keys_still_refuse_an_unknown_key_and_a_missing_required_key_with_complete_columns(experiment_config):
    import copy
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    feature = experiment_config["arms"]["base"]["features"][0]
    experiment_config["arms"]["base"]["complete_columns"] = [feature]
    CDFExperiment(copy.deepcopy(experiment_config))                       # the document itself is accepted
    unknown = copy.deepcopy(experiment_config)
    unknown["arms"]["base"]["complete_column"] = [feature]                # a misspelt optional key
    with pytest.raises(ValueError, match="^invalid arm keys$"):
        CDFExperiment(unknown)
    for required in sorted(CDFExperiment.ARM_KEYS):
        missing = copy.deepcopy(experiment_config)
        del missing["arms"]["base"][required]
        with pytest.raises(ValueError, match="^invalid arm keys$"):
            CDFExperiment(missing)


# ---- ADR-0335 R1 hardened (Minor 10): a fixed-location document states ticker_heads ----

def test_fixed_location_refuses_an_absent_ticker_heads(experiment_config):
    import copy
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    config = copy.deepcopy(experiment_config)
    config["training"]["fixed_location"] = True
    assert "ticker_heads" not in config["capacity"]["pooled"]
    with pytest.raises(ValueError, match="ticker_heads"):
        CDFExperiment(config)
    for heads in (True, False):
        config["capacity"]["pooled"]["ticker_heads"] = heads
        assert CDFExperiment(config).identity


def test_a_document_without_fixed_location_still_defaults_ticker_heads(experiment_config):
    from dskit.pipeline.base import value_hash
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    assert "fixed_location" not in experiment_config["training"]
    exp = CDFExperiment(experiment_config)
    assert exp.identity == value_hash(experiment_config) and exp._ticker_heads() is True


def test_fixed_location_with_ticker_heads_trains_one_shared_mean_vector(experiment_config):
    import copy
    import json
    from pathlib import Path
    import torch
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    config = copy.deepcopy(experiment_config)
    config["training"]["fixed_location"] = True
    config["capacity"]["pooled"]["ticker_heads"] = True
    exp = CDFExperiment(config)
    exp.run("pooled")
    root = Path(config["output"])/"pooled/base/PatchTST/1/pooled"
    assert (root/"completed/complete.json").exists(), (root/"skipped/reason.json").read_text()
    assert all("shared_means" in w for w in torch.load(root/"fit/model/weights.pt", weights_only=True))
    model, bands, arrays = _scored_frames(exp, root)
    means = model.curve(arrays[2]).means
    np.testing.assert_array_equal(means, np.repeat(means[:1], len(means), axis=0))
    assert json.loads((root/"fit/model/state.json").read_text())["seen_heads"] == [0, 1]


# ---- ADR-0335 R2: per-term context sources and a declared listed-context column ----

_LISTED = [[-1.2, -.3], [.4, 1.7]]
_LC_LOSSES = [{"kind": "crps", "weight": 1.0}, {"kind": "tail_crps", "weight": 1.0},
              {"kind": "decision_brier", "weight": 1.0}]
_LC_SOURCES = {"tail_crps": "fixed", "decision_brier": "declared"}


def _listed_panel(config, field="listed_context"):
    """Add a JSON-text listed context per row, bound to the study identity."""
    import json

    def edit(frame):
        frame[field] = [json.dumps({"identity": [s, d, e], "thresholds": [-1.2, -.3, .4, 1.7],
                                    "weights": [.25]*4, "intervals": _LISTED})
                        for s, d, e in zip(frame.symbol, frame.quote_date, frame.expiry)]
        return frame
    _rewrite_panel(config, edit)
    config["study"]["decision_context"] = field
    return config


def _lc_config(config, declared=True):
    import copy
    config = copy.deepcopy(config)
    if declared:
        _listed_panel(config)
    config["training"].update(losses=copy.deepcopy(_LC_LOSSES), context_sources=dict(_LC_SOURCES))
    return config


def test_listed_terms_under_context_sources_need_a_declared_decision_context(experiment_config):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    with pytest.raises(ValueError, match="decision_context"):
        CDFExperiment(_lc_config(experiment_config, declared=False))


def test_a_declared_decision_context_that_no_term_reads_is_refused(experiment_config):
    import copy
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    config = _listed_panel(copy.deepcopy(experiment_config))
    config["training"]["context_sources"] = {"tail_crps": "fixed"}
    with pytest.raises(ValueError, match="decision_context"):
        CDFExperiment(config)


def test_a_declared_decision_context_never_reaches_tail_crps_without_context_sources(experiment_config):
    import copy
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    config = _listed_panel(copy.deepcopy(experiment_config))
    with pytest.raises(ValueError, match="tail_crps"):
        CDFExperiment(config)


@pytest.mark.parametrize("sources", [{"tail_crps": "declared", "decision_brier": "declared"},
                                     {"tail_crps": "fixed", "decision_brier": "fixed"}])
def test_a_document_routing_a_term_against_its_contract_refuses_at_construction(experiment_config, sources):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    config = _lc_config(experiment_config)
    config["training"]["context_sources"] = sources
    with pytest.raises(ValueError, match="context_sources routes"):
        CDFExperiment(config)


@pytest.mark.parametrize("losses, sources", [
    ([{"kind": "nll", "weight": 1.0}, {"kind": "wing_twcrps", "weight": 1.0}], {"wing_twcrps": "declared"}),
    ([{"kind": "crps", "weight": 1.0}, {"kind": "tail_crps", "weight": 1.0},
      {"kind": "wing_twcrps", "weight": 1.0}], {"tail_crps": "fixed", "wing_twcrps": "declared"}),
])
def test_the_other_legal_routings_construct(experiment_config, losses, sources):
    import copy
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    config = _lc_config(experiment_config)
    config["training"].update(losses=copy.deepcopy(losses), context_sources=dict(sources))
    CDFExperiment(config)


def test_the_listed_terms_are_what_the_loss_terms_say_they_read():
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    assert {"wing_twcrps", "decision_brier"} <= set(CDFExperiment.LISTED_TERMS)
    assert "tail_crps" not in CDFExperiment.LISTED_TERMS and not {"nll", "crps"} & set(CDFExperiment.LISTED_TERMS)
    assert CDFExperiment.LISTED_TERMS == TorchCDF.listed_losses()


def test_fixed_intervals_are_the_study_tail_intervals_never_a_training_key(experiment_config):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    config = _lc_config(experiment_config)
    config["training"]["fixed_intervals"] = config["study"]["tail_intervals"]
    with pytest.raises(ValueError, match="fixed_intervals"):
        CDFExperiment(config)


def test_the_lc_queue_trains_on_the_listed_column_and_records_each_terms_source(experiment_config):
    import json
    from pathlib import Path
    from dskit.pipeline.base import value_hash
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    config = _lc_config(experiment_config)
    exp = CDFExperiment(config)
    frame = exp.load_panel()
    assert "listed_context" in frame
    exp.run("pooled")
    root = Path(config["output"])/"pooled/base/PatchTST/1/pooled"
    assert (root/"completed/complete.json").exists(), (root/"skipped/reason.json").read_text()
    metadata = json.loads((root/"fit/metadata.json").read_text())
    sources = metadata["context_sources"]
    assert {k: v["source"] for k, v in sources.items()} == _LC_SOURCES
    assert sources["tail_crps"]["definition_sha256"] == value_hash(
        {"source": "fixed", "intervals": config["study"]["tail_intervals"]})
    assert sources["decision_brier"]["definition_sha256"] == value_hash(
        {"source": "declared", "decision_context": "listed_context"})
    assert sources["tail_crps"]["records_sha256"] != sources["decision_brier"]["records_sha256"]
    report = metadata["loss_report"]
    assert set(report["terms"]) == {"crps", "tail_crps", "decision_brier"}
    assert all(t["mean"] is not None for t in report["terms"].values())
    settings = json.loads((root/"fit/model/state.json").read_text())["settings"]
    assert settings["context_sources"] == _LC_SOURCES
    assert settings["fixed_intervals"] == config["study"]["tail_intervals"]
    summary = json.loads((root/"completed/summary.json").read_text())
    assert summary["settings"]["fixed_intervals"] == config["study"]["tail_intervals"]


def test_an_old_document_has_no_context_metadata(experiment_config):
    import json
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    CDFExperiment(experiment_config).run("pooled")
    root = Path(experiment_config["output"])/"pooled/base/PatchTST/1/pooled"
    metadata = json.loads((root/"fit/metadata.json").read_text())
    assert not {"context_sources", "loss_report", "reference"} & set(metadata)
    settings = json.loads((root/"fit/model/state.json").read_text())["settings"]
    assert not {"context_sources", "fixed_intervals"} & set(settings)


# ---- ADR-0335 R4 (Minor 3): one reference population per fold ----

def _two_arm_config(config, reference=True, ineligible=()):
    """Arm ``complete`` drops fit rows lacking its first feature; ``market_ok`` marks eligibility."""
    import copy
    config = copy.deepcopy(config)
    feature = config["arms"]["base"]["features"][0]
    config["arms"]["complete"] = {**copy.deepcopy(config["arms"]["base"]), "complete_columns": [feature]}

    def edit(frame):
        gaps = (frame.quote_date < "2001-01-07") & ((frame.symbol == "AAA") | (frame.quote_date < "2001-01-04"))
        frame.loc[gaps, feature] = np.nan
        frame["market_ok"] = 1
        for symbol, date in ineligible:
            frame.loc[(frame.symbol == symbol) & (frame.quote_date == date), "market_ok"] = 0
        frame["q10"], frame["q90"] = -1., 1.
        return frame
    _rewrite_panel(config, edit)
    if reference:
        config["reference_population"] = {"eligible": "market_ok"}
    return config


def _shards(config, arm):
    import pandas as pd
    from pathlib import Path
    root = Path(config["output"])/"pooled"/arm/"PatchTST/1/pooled/scores"
    keys = config["study"]["identity"]
    return pd.concat([pd.read_parquet(root/t/"scores.parquet") for t in config["tickers"]]).sort_values(
        keys).reset_index(drop=True)


@pytest.mark.parametrize("reference", [True, False])
def test_arms_score_against_one_fold_baseline_only_when_the_reference_population_is_declared(
        experiment_config, reference):
    import json
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    config = _two_arm_config(experiment_config, reference=reference)
    CDFExperiment(config).run("pooled")
    base, complete = _shards(config, "base"), _shards(config, "complete")
    keys = config["study"]["identity"]
    assert base[keys].equals(complete[keys])
    if reference:
        np.testing.assert_array_equal(base["baseline_crps"], complete["baseline_crps"])
        links = [json.loads((Path(config["output"])/"pooled"/arm/"PatchTST/1/pooled/scores/AAA/link.json")
                            .read_text())["reference"] for arm in ("base", "complete")]
        assert links[0] == links[1] and len(links[0]["rows_sha256"]) == 64
    else:   # today's behaviour: each arm's baseline is fit on its own filtered rows
        assert not np.allclose(base["baseline_crps"], complete["baseline_crps"])


def test_the_reference_population_is_the_eligible_fold_fit_band_without_arm_filters(experiment_config):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    config = _two_arm_config(experiment_config)
    exp = CDFExperiment(config)
    frame = exp.load_panel()
    calendar = exp.study.plan.calendar(frame)
    reference = exp._reference_population(frame, calendar, 1)
    fit = exp.study.plan.bands(frame, 1, calendar)[0]
    assert len(reference.fit) == len(fit)
    complete = exp._bands(frame, calendar, 1, config["arms"]["complete"])[0][0]
    assert len(complete) < len(reference.fit)
    assert reference.fit[config["study"]["identity"]].equals(fit[config["study"]["identity"]])


def test_a_reference_fit_row_never_has_a_label_reaching_the_validation_start(experiment_config):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    config = _two_arm_config(experiment_config)
    config["refit_full_train"] = True

    def edit(frame):
        frame.loc[(frame.symbol == "AAA") & (frame.quote_date == "2001-01-25"), "settlement_date"] = "2001-02-01"
        return frame
    _rewrite_panel(config, edit)
    exp = CDFExperiment(config)
    frame = exp.load_panel()
    reference = exp._reference_population(frame, exp.study.plan.calendar(frame), 1)
    late = (reference.fit.symbol == "AAA") & (reference.fit.quote_date == "2001-01-25")
    assert not late.any() and (reference.fit.settlement_date < "2001-02-01").all()
    assert ((reference.fit.symbol == "AAA") & (reference.fit.quote_date == "2001-01-24")).any()


@pytest.mark.parametrize("values", [[1., None, 0., None, 1.], [1, None, 0, None, 1], [True, None, False, None, True]])
def test_a_null_eligibility_value_refuses_the_run_naming_the_column_and_the_null_rows(experiment_config, values):
    import pandas as pd
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment, IntegrityError
    exp = CDFExperiment(_two_arm_config(experiment_config))
    column = exp._eligible_column()
    band = pd.DataFrame({column: pd.array(values, dtype="boolean") if values[0] is True else values})
    with pytest.raises(IntegrityError, match=rf"{column}.*2 null.*dubious data"):
        exp._eligible(band)


def test_a_non_binary_eligibility_value_still_refuses_as_not_binary(experiment_config):
    import pandas as pd
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment, IntegrityError
    exp = CDFExperiment(_two_arm_config(experiment_config))
    with pytest.raises(IntegrityError, match="must be binary"):
        exp._eligible(pd.DataFrame({exp._eligible_column(): [1., 2., 0.]}))
    np.testing.assert_array_equal(exp._eligible(pd.DataFrame({exp._eligible_column(): [1, 0, 1]})),
                                  [True, False, True])


def test_an_ineligible_arm_fit_row_refuses_the_run(experiment_config):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment, IntegrityError
    config = _two_arm_config(experiment_config, ineligible=[("AAA", "2001-01-10")])
    with pytest.raises(IntegrityError, match="eligib"):
        CDFExperiment(config).run("pooled")


def test_ineligible_validation_rows_are_counted_and_never_scored(experiment_config):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    config = _two_arm_config(experiment_config, ineligible=[("AAA", "2001-02-02")])
    exp = CDFExperiment(config)
    frame = exp.load_panel()
    bands, _, admission = exp._bands(frame, exp.study.plan.calendar(frame), 1, config["arms"]["base"])
    assert admission["AAA"]["val_ineligible_n"] == 1 and admission["BBB"]["val_ineligible_n"] == 0
    assert admission["AAA"]["val_n"] == 2
    exp.run("pooled")
    assert "2001-02-02" not in set(_shards(config, "base").query("symbol == 'AAA'").quote_date)
    assert len(_shards(config, "base")) == 5


def test_without_the_setting_no_eligibility_census_is_recorded(experiment_config):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    exp = CDFExperiment(experiment_config)
    frame = exp.load_panel()
    _, _, admission = exp._bands(frame, exp.study.plan.calendar(frame), 1, experiment_config["arms"]["base"])
    assert "val_ineligible_n" not in admission["AAA"]


@pytest.mark.parametrize("value", [None, "market_ok", {"eligible": ""}, {"eligible": "market_ok", "x": 1}])
def test_an_invalid_reference_population_refuses(experiment_config, value):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    experiment_config["reference_population"] = value
    with pytest.raises(ValueError, match="reference_population"):
        CDFExperiment(experiment_config)


def _forecast_two_arms(config, reference):
    """Train both arms on fit-only history, then forecast the validation window for each."""
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    config = _two_arm_config(config, reference=reference)
    config["date_upper_exclusive"] = config["end_upper_exclusive"] = "2001-02-01"
    config["refit_full_train"] = True

    def edit(frame):
        frame.loc[frame.quote_date == "2001-02-03", "settlement_date"] = "2001-04-01"
        return frame
    _rewrite_panel(config, edit)
    exp = CDFExperiment(config)
    exp.run("pooled")
    out = {}
    for arm in ("base", "complete"):
        spec = {"fold": 1, "arm": arm, "candidate": config["candidates"][0]["name"],
                "start": "2001-02-01", "end_before": "2001-03-01", "output": config["output"]+"-forecasts-"+arm,
                "z_grid": [-2., 0., 2.], "grid_labels": ["m2", "0", "p2"], "batch_rows": 2,
                "proxy": {"columns": ["q10", "q90"], "probabilities": [.1, .9],
                          "eligible": "market_ok", "units": "z", "tail_width": 4.},
                "calibration": {"max_rows": 100, "knots": 11}}
        if reference:
            spec["grid_tail"] = 4.
        out[arm] = exp, spec, exp.forecast(spec)
    return out


@pytest.mark.parametrize("reference", [True, False])
def test_forecasts_of_two_arms_share_the_fold_references_only_with_the_setting(experiment_config, reference):
    import pandas as pd
    from pathlib import Path
    out = _forecast_two_arms(experiment_config, reference)
    frames = {arm: pd.read_parquet(Path(spec["output"])/"forecasts.parquet") for arm, (_, spec, _) in out.items()}
    keys = experiment_config["study"]["identity"]
    assert frames["base"][keys].equals(frames["complete"][keys])
    columns = {name: [c for c in frames["base"] if c.startswith(name+"_cdf_")]
               for name in ("baseline", "pooled", "market_cal")}
    if reference:
        for name, cols in columns.items():
            np.testing.assert_array_equal(frames["base"][cols].to_numpy(), frames["complete"][cols].to_numpy())
        receipts = [receipt["calibration"] for _, _, receipt in out.values()]
        assert receipts[0] == receipts[1]
        assert receipts[0]["pit"] == "published_grid" and receipts[0]["grid_tail"] == 4.
        assert len(receipts[0]["reference"]["rows_sha256"]) == 64
    else:
        assert not np.allclose(frames["base"][columns["baseline"]].to_numpy(),
                               frames["complete"][columns["baseline"]].to_numpy())
        assert not np.allclose(frames["base"][columns["pooled"]].to_numpy(),
                               frames["complete"][columns["pooled"]].to_numpy())
        assert "pit" not in out["base"][2]["calibration"]


def test_the_reference_recalibration_uses_the_published_grid_pit(experiment_config):
    import math
    import pandas as pd
    from dskit.pipeline.libs.cdf_grid_methods import GridCDFMethod
    from dskit.pipeline.libs.predictive_cdf import GridCurve
    out = _forecast_two_arms(experiment_config, True)
    exp, spec, receipt = out["base"]
    frame = exp.load_panel()
    reference = exp._reference_population(frame, exp.study.plan.calendar(frame), 1)
    s = exp.config["study"]
    fit = reference.fit
    stride = max(1, math.ceil(len(fit)/spec["calibration"]["max_rows"]))
    sampled = pd.read_parquet(exp.config["panel"]).merge(fit[s["identity"]].iloc[::stride], on=s["identity"])
    sampled = sampled.set_index(s["identity"]).loc[list(map(tuple, fit[s["identity"]].iloc[::stride].to_numpy()))]
    _, market = exp._forecast_proxy(sampled.reset_index(), spec["proxy"], s["reference"])
    z = np.asarray(spec["z_grid"])
    knots = np.r_[z[0]-4., z, z[-1]+4.]
    cdf = market.cdf(z)
    closed = GridCurve(np.broadcast_to(knots, (len(cdf), len(knots))),
                       np.column_stack([np.zeros(len(cdf)), cdf, np.ones(len(cdf))]))
    y = (sampled[s["target"]]/sampled[s["reference"]]).to_numpy(float)
    expected = GridCDFMethod.calibration_map(closed.cdf(y[:, None])[:, 0], spec["calibration"]["knots"])
    np.testing.assert_array_equal(np.asarray(receipt["calibration"]["mapping"]), expected)


def test_the_recalibration_pit_is_the_grid_owners_closure_on_both_tails():
    from dskit.pipeline.libs.cdf_experiment import _FoldReferences
    from dskit.pipeline.libs.cdf_grid_methods import GridCDFMethod

    class Curve:
        """A stub market curve: the same three-knot CDF row at every outcome."""
        def cdf(self, z):
            assert list(z) == [-1., 0., 1.]
            return np.tile([0.2, 0.5, 0.9], (5, 1))

    spec = {"z_grid": [-1., 0., 1.], "grid_tail": 2.}
    y = np.array([-2., -0.5, 0.5, 2., 5.])
    got = _FoldReferences(None, None, 1)._pit(Curve(), y, spec)
    # the closed line -3, -1, 0, 1, 3 carries 0, .2, .5, .9, 1: both linear tails and the beyond-the-tail 1
    np.testing.assert_allclose(got, [0.1, 0.35, 0.7, 0.95, 1.0], rtol=0, atol=1e-15)
    np.testing.assert_array_equal(got, GridCDFMethod.closed_pit(spec["z_grid"], Curve().cdf(spec["z_grid"]), y,
                                                                spec["grid_tail"]))


@pytest.mark.parametrize("tail, ok", [(4., True), (4, True), (0., False), (-1., False), (float("nan"), False),
                                      (float("inf"), False), (True, False), ("4", False), (None, False)])
def test_the_forecast_grid_tail_must_be_a_finite_number_above_zero(forecast_experiment, tail, ok):
    exp, spec = forecast_experiment
    exp.config["reference_population"] = {"eligible": "market_ok"}
    spec["grid_tail"] = tail
    if ok:
        exp._forecast_spec(spec)
    else:
        with pytest.raises(ValueError, match="grid_tail"):
            exp._forecast_spec(spec)


def test_grid_tail_is_required_exactly_with_the_reference_population(forecast_experiment):
    exp, spec = forecast_experiment
    spec["grid_tail"] = 4.
    with pytest.raises(ValueError, match="grid_tail"):
        exp._forecast_spec(spec)


def test_prepared_cache_reuses_across_trial_settings_and_refuses_corruption(experiment_config, monkeypatch):
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment, IntegrityError
    c = experiment_config
    c["prepared_cache"] = str(Path(c["output"]).parent/"prepared-cache")
    exp = CDFExperiment(c)
    frame = exp.load_panel()
    calendar = exp.study.plan.calendar(frame)
    arm = next(iter(c["arms"].values()))
    fold = exp.study.plan.ids()[0]
    bands, groups, _ = exp._bands(frame, calendar, fold, arm)
    from dskit.pipeline.libs.cdf_experiment import AtomicFitStore
    original, calls = AtomicFitStore.publish, []
    def counted(store, files):
        calls.append(1)
        return original(store, files)
    monkeypatch.setattr(AtomicFitStore, "publish", counted)
    first, medians = exp._prepared_arrays(bands, arm, groups, "pooled")
    assert len(calls) == 1
    c["training"]["learning_rate"] *= 2
    other = CDFExperiment(c)
    second, again = other._prepared_arrays(bands, arm, groups, "pooled")
    assert len(calls) == 1
    assert medians == again
    for left, right in zip(first, second):
        np.testing.assert_array_equal(left, right)
        with pytest.raises(ValueError):
            right[0, 0] = 999
    entry = next(p for p in Path(c["prepared_cache"]).iterdir() if p.is_dir())
    (entry/"array-0.npy").write_bytes(b"corrupt")
    with pytest.raises(IntegrityError):
        other._prepared_arrays(bands, arm, groups, "pooled")


@pytest.mark.parametrize("change", ["feature_value", "row_order", "feature_order", "group_order",
                                    "code", "dependency", "boundary", "partial"])
def test_prepared_cache_binds_inputs_and_refuses_incomplete_entries(experiment_config, monkeypatch, change):
    import copy
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment, IntegrityError
    c = experiment_config
    c["prepared_cache"] = str(Path(c["output"]).parent/"prepared-cache")
    exp = CDFExperiment(c)
    frame = exp.load_panel()
    calendar = exp.study.plan.calendar(frame)
    arm = copy.deepcopy(next(iter(c["arms"].values())))
    bands, groups, _ = exp._bands(frame, calendar, exp.study.plan.ids()[0], arm)
    exp._prepared_arrays(bands, arm, groups, "pooled")
    if change == "partial":
        entry = next(p for p in Path(c["prepared_cache"]).iterdir() if p.is_dir())
        (entry/"complete.json").unlink()
        with pytest.raises(IntegrityError):
            exp._prepared_arrays(bands, arm, groups, "pooled")
        return
    bands = tuple(b.copy() for b in bands)
    if change == "feature_value":
        bands[0].loc[bands[0].index[0], arm["features"][0]] += 1
    elif change == "row_order":
        bands = (bands[0].iloc[::-1], *bands[1:])
    elif change == "feature_order":
        arm["features"] = list(reversed(arm["features"]))
    elif change == "group_order":
        groups = list(reversed(groups))
    elif change == "code":
        exp.config["source_hashes"] = {"changed-owner.py": "a"*64}
    elif change == "dependency":
        exp.config["dependencies"] = {"synthetic": "2"}
    elif change == "boundary":
        exp.config["date_upper_exclusive"] = "1970-03-01"
    exp._prepared_arrays(bands, arm, groups, "pooled")
    assert len([p for p in Path(c["prepared_cache"]).iterdir() if p.is_dir()]) == 2


def test_prepared_cache_setting_is_absolute_and_optional(experiment_config):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    for value in ("relative", "", None, 3, {}):
        with pytest.raises(ValueError, match="prepared_cache"):
            CDFExperiment(dict(experiment_config, prepared_cache=value))
    assert "prepared_cache" not in CDFExperiment(experiment_config).config


def _prepared_fixture(config):
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    config["prepared_cache"] = str(Path(config["output"]).parent/"prepared-cache")
    exp = CDFExperiment(config)
    frame = exp.load_panel()
    arm = next(iter(config["arms"].values()))
    bands, groups, _ = exp._bands(frame, exp.study.plan.calendar(frame), exp.study.plan.ids()[0], arm)
    return exp, bands, arm, groups


def _prepared_worker(config, ready, builds, queue):
    exp, bands, arm, groups = _prepared_fixture(config)
    from dskit.pipeline.libs.cdf_experiment import AtomicFitStore
    original = AtomicFitStore.publish
    def counted(store, files):
        with builds.get_lock():
            builds.value += 1
        return original(store, files)
    AtomicFitStore.publish = counted
    ready.wait(timeout=30)
    arrays, medians = exp._prepared_arrays(bands, arm, groups, "pooled")
    queue.put(([a.tolist() for a in arrays], medians))


def test_prepared_cache_two_processes_publish_once(experiment_config):
    import multiprocessing
    from pathlib import Path
    exp, _, _, _ = _prepared_fixture(experiment_config)
    ctx = multiprocessing.get_context("spawn")
    builds, ready, queue = ctx.Value("i", 0), ctx.Barrier(2), ctx.Queue()
    workers = [ctx.Process(target=_prepared_worker, args=(experiment_config, ready, builds, queue))
               for _ in range(2)]
    try:
        for process in workers:
            process.start()
        results = [queue.get(timeout=45) for _ in workers]
        for process in workers:
            process.join(timeout=20)
            assert process.exitcode == 0
        assert results[0] == results[1] and builds.value == 1
        root = Path(exp.config["prepared_cache"])
        assert len([p for p in root.iterdir() if p.is_dir()]) == 1
        assert not list(root.glob("*.pending-*"))
    finally:
        for process in workers:
            if process.is_alive():
                process.terminate()
                process.join()
        queue.close()


def test_prepared_cache_hashes_and_builds_the_same_snapshot(experiment_config, monkeypatch):
    import copy
    from dskit.pipeline.libs.cdf_experiment import AtomicFitStore
    exp, bands, arm, groups = _prepared_fixture(experiment_config)
    expected, medians = exp._arrays(bands, arm, groups, "pooled")
    saved_bands, saved_arm = [b.copy(deep=True) for b in bands], copy.deepcopy(arm)
    original = AtomicFitStore.file_hash
    def mutate(path):
        # The key's source hash is read after capturing input rows and values.
        bands[0].loc[:, arm["features"][0]] = 999
        arm["features"].reverse()
        return original(path)
    monkeypatch.setattr(AtomicFitStore, "file_hash", staticmethod(mutate))
    got, actual = exp._prepared_arrays(bands, arm, groups, "pooled")
    monkeypatch.setattr(AtomicFitStore, "file_hash", staticmethod(original))
    again, cached = exp._prepared_arrays(saved_bands, saved_arm, groups, "pooled")
    assert actual == cached == medians
    for left, right, hit in zip(expected, got, again):
        np.testing.assert_array_equal(left, right)
        np.testing.assert_array_equal(left, hit)


@pytest.mark.parametrize("bad", ["inventory", "shape", "dtype", "nonfinite", "medians"])
def test_prepared_cache_valid_hashes_do_not_replace_schema_checks(experiment_config, monkeypatch, bad):
    import io
    from dskit.pipeline.libs.cdf_experiment import AtomicFitStore, IntegrityError
    exp, bands, arm, groups = _prepared_fixture(experiment_config)
    original = AtomicFitStore.publish
    def malformed(store, files):
        files = dict(files)
        if bad == "inventory":
            files["extra"] = b"extra"
        elif bad == "medians":
            files["metadata.json"] = b'{"medians": [true]}'
        else:
            array = np.load(io.BytesIO(files["array-0.npy"]), allow_pickle=False)
            if bad == "shape":
                array = array[:-1]
            elif bad == "dtype":
                array = array.astype("float64")
            else:
                array[0, 0] = np.inf
            buffer = io.BytesIO()
            np.save(buffer, array, allow_pickle=False)
            files["array-0.npy"] = buffer.getvalue()
        return original(store, files)
    monkeypatch.setattr(AtomicFitStore, "publish", malformed)
    with pytest.raises(IntegrityError, match="prepared cache"):
        exp._prepared_arrays(bands, arm, groups, "pooled")


def test_prepared_cache_complete_experiment_matches_uncached(experiment_config):
    import copy
    from pathlib import Path
    import pandas as pd
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    first = copy.deepcopy(experiment_config)
    first["raise_fit_errors"] = True
    CDFExperiment(first).run("pooled")
    second = copy.deepcopy(first)
    second["output"] += "-cached"
    second["prepared_cache"] = str(Path(first["output"]).parent/"prepared-cache")
    CDFExperiment(second).run("pooled")
    third = copy.deepcopy(second)
    third["output"] += "-hit"
    CDFExperiment(third).run("pooled")
    shards = list(Path(first["output"]).rglob("scores.parquet"))
    assert shards
    assert not list(Path(first["output"]).rglob("skipped"))
    for config in (second, third):
        assert not list(Path(config["output"]).rglob("skipped"))
        assert {p.relative_to(config["output"]) for p in Path(config["output"]).rglob("scores.parquet")} == {
            p.relative_to(first["output"]) for p in shards}
    for shard in shards:
        relative = shard.relative_to(first["output"])
        expected = pd.read_parquet(shard)
        for config in (second, third):
            pd.testing.assert_frame_equal(expected, pd.read_parquet(Path(config["output"])/relative))


def test_prepared_cache_separates_loaded_workers_after_source_replacement(experiment_config, tmp_path):
    import copy
    from pathlib import Path
    import dskit.pipeline.libs.cdf_experiment as owner
    exp, bands, arm, groups = _prepared_fixture(experiment_config)
    source = Path(owner.__file__).read_text()
    path = tmp_path/"worker.py"
    def load(text):
        path.write_text(text)
        namespace = {"__name__": "_prepared_worker_version", "__file__": str(path)}
        exec(compile(text, str(path), "exec"), namespace)
        return namespace["CDFExperiment"](copy.deepcopy(exp.config))
    old = load(source)
    original = 'np.where(np.isnan(v), medians, v).astype("float32")'
    assert source.count(original) == 1
    new = load(source.replace(original, '('+original+' * 2)'))
    before, _ = old._prepared_arrays(bands, arm, groups, "pooled")
    after, _ = new._prepared_arrays(bands, arm, groups, "pooled")
    expected, _ = new._arrays(bands, arm, groups, "pooled")
    assert not np.array_equal(before[0], expected[0])
    for got, want in zip(after, expected):
        np.testing.assert_array_equal(got, want)
    assert len([p for p in Path(exp.config["prepared_cache"]).iterdir() if p.is_dir()]) == 2


def test_prepared_cache_bypasses_custom_preprocessing(experiment_config):
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    exp, bands, arm, groups = _prepared_fixture(experiment_config)
    exp._prepared_arrays(bands, arm, groups, "pooled")
    class DifferentPreparation(CDFExperiment):
        def _arrays(self, *args, **kwargs):
            arrays, medians = super()._arrays(*args, **kwargs)
            return [a*2 for a in arrays], medians
    custom = DifferentPreparation(exp.config)
    expected, _ = custom._arrays(bands, arm, groups, "pooled")
    actual, _ = custom._prepared_arrays(bands, arm, groups, "pooled")
    for want, got in zip(expected, actual):
        np.testing.assert_array_equal(want, got)
    assert len([p for p in Path(exp.config["prepared_cache"]).iterdir() if p.is_dir()]) == 1


def test_prepared_cache_uses_loaded_dependency_versions(experiment_config, monkeypatch):
    import importlib.metadata
    from pathlib import Path
    exp, bands, arm, groups = _prepared_fixture(experiment_config)
    exp._prepared_arrays(bands, arm, groups, "pooled")
    original = importlib.metadata.version
    def changed_on_disk(name):
        return original(name)+"-replacement"
    monkeypatch.setattr(importlib.metadata, "version", changed_on_disk)
    exp._prepared_arrays(bands, arm, groups, "pooled")
    assert len([p for p in Path(exp.config["prepared_cache"]).iterdir() if p.is_dir()]) == 1


def test_prepared_cache_instance_override_is_never_shared(experiment_config):
    exp, bands, arm, groups = _prepared_fixture(experiment_config)
    original = exp._arrays
    exp._arrays = lambda *args: ([a * 2 for a in original(*args)[0]], original(*args)[1])
    expected, _ = exp._arrays(bands, arm, groups, "pooled")
    actual, _ = exp._prepared_arrays(bands, arm, groups, "pooled")
    clean = type(exp)(exp.config)
    base, _ = clean._prepared_arrays(bands, arm, groups, "pooled")
    for want, got, baseline in zip(expected, actual, base):
        np.testing.assert_array_equal(want, got)
        assert not np.array_equal(got, baseline)



def test_prepared_cache_held_lock_preserves_captured_group_and_inputs(experiment_config, monkeypatch):
    import copy
    import fcntl
    import shutil
    import threading
    from pathlib import Path

    exp, bands, arm, groups = _prepared_fixture(experiment_config)
    for band in bands:
        band["alternate"] = band["symbol"].map({"AAA": "BBB", "BBB": "AAA"})
    saved_bands, saved_arm, saved_groups = copy.deepcopy(bands), copy.deepcopy(arm), list(groups)
    expected, medians = exp._arrays(saved_bands, saved_arm, saved_groups, "pooled")
    exp._prepared_arrays(saved_bands, saved_arm, saved_groups, "pooled")
    root = Path(exp.config["prepared_cache"])
    shutil.rmtree(next(p for p in root.iterdir() if p.is_dir()))
    lock_path = next(root.glob("*.lock"))
    real_flock = fcntl.flock
    entered = threading.Event()
    result, errors = [], []
    def signal(fd, flags):
        if threading.current_thread() is not threading.main_thread():
            entered.set()
        return real_flock(fd, flags)
    def build():
        try:
            result.append(exp._prepared_arrays(bands, arm, groups, "pooled"))
        except BaseException as error:
            errors.append(error)
    with lock_path.open("a") as lock:
        real_flock(lock, fcntl.LOCK_EX)
        monkeypatch.setattr(fcntl, "flock", signal)
        thread = threading.Thread(target=build)
        thread.start()
        assert entered.wait(10)
        exp.config["study"]["group"] = "alternate"
        arm["features"].reverse()
        groups.reverse()
        bands[0].iloc[0, bands[0].columns.get_loc(saved_arm["features"][0])] = 999
        real_flock(lock, fcntl.LOCK_UN)
        thread.join(10)
    assert not thread.is_alive() and not errors
    clean = type(exp)(dict(exp.config, study=dict(exp.config["study"], group="symbol")))
    hit, hit_medians = clean._prepared_arrays(saved_bands, saved_arm, saved_groups, "pooled")
    assert result[0][1] == hit_medians == medians
    for want, got, cached in zip(expected, result[0][0], hit):
        np.testing.assert_array_equal(want, got)
        np.testing.assert_array_equal(want, cached)
    changed, _ = exp._prepared_arrays(bands, arm, groups, "pooled")
    assert any(not np.array_equal(a, b) for a, b in zip(changed, expected))


def test_prepared_cache_uses_canonical_serializer_and_reader(experiment_config):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    exp, bands, arm, groups = _prepared_fixture(experiment_config)
    class Reporter(CDFExperiment):
        @staticmethod
        def json_bytes(value):
            return b'{"medians": [0]}'
        @staticmethod
        def _read_prepared(*args):
            raise AssertionError("custom reader must not control cache")
    expected, medians = exp._arrays(bands, arm, groups, "pooled")
    Reporter(exp.config)._prepared_arrays(bands, arm, groups, "pooled")
    actual, actual_medians = exp._prepared_arrays(bands, arm, groups, "pooled")
    assert actual_medians == medians
    for want, got in zip(expected, actual):
        np.testing.assert_array_equal(want, got)


def test_prepared_cache_fold_and_runtime_root(experiment_config, tmp_path):
    exp, bands, arm, groups = _prepared_fixture(experiment_config)
    exp._prepared_arrays(bands, arm, groups, "pooled", fold=1)
    exp._prepared_arrays(bands, arm, groups, "pooled", fold=2)
    from pathlib import Path
    assert len([p for p in Path(exp.config["prepared_cache"]).iterdir() if p.is_dir()]) == 2
    exp.config["prepared_cache"] = "relative-cache"
    with pytest.raises(ValueError, match="absolute"):
        exp._prepared_arrays(bands, arm, groups, "pooled")



def _prepared_dependency_worker(config, staged, eager, ready, proceed, first_done, queue):
    import sys
    import sklearn
    sklearn.__path__.insert(0, str(staged))
    if eager:
        from sklearn.impute import SimpleImputer
    ready.set()
    if not proceed.wait(30):
        raise RuntimeError("replacement did not arrive")
    if not eager and not first_done.wait(30):
        raise RuntimeError("first worker did not finish")
    exp, bands, arm, groups = _prepared_fixture(config)
    oracle, medians = exp._arrays(bands, arm, groups, "pooled")
    cached, actual = exp._prepared_arrays(bands, arm, groups, "pooled")
    again, repeat = exp._prepared_arrays(bands, arm, groups, "pooled")
    queue.put((medians, actual, repeat, all(np.array_equal(a, b) and np.array_equal(a, c)
                                             for a, b, c in zip(oracle, cached, again))))
    if eager:
        first_done.set()


def test_prepared_cache_separates_eager_and_lazy_dependency_replacement(experiment_config, tmp_path):
    import importlib.util
    import multiprocessing
    from pathlib import Path
    import sklearn

    original_dir = Path(importlib.util.find_spec("sklearn.impute").origin).parent
    staged = tmp_path/"sklearn"
    impute = staged/"impute"
    impute.mkdir(parents=True)
    (impute/"__init__.py").write_text(
        "__path__.append(" + repr(str(original_dir)) + ")\nfrom ._base import SimpleImputer\n")
    source = (original_dir/"_base.py").read_text()
    assert source.count("            return median\n") == 1
    staged_base = impute/"_base.py"
    staged_base.write_text(source)
    ctx = multiprocessing.get_context("spawn")
    ready_a, ready_b, proceed, first_done = (ctx.Event() for _ in range(4))
    queue = ctx.Queue()
    workers = [ctx.Process(target=_prepared_dependency_worker,
                           args=(experiment_config, staged, eager, ready, proceed, first_done, queue))
               for eager, ready in ((True, ready_a), (False, ready_b))]
    try:
        for worker in workers:
            worker.start()
        assert ready_a.wait(30) and ready_b.wait(30)
        staged_base.write_text(source.replace("            return median\n",
                                              "            return median + 1\n"))
        proceed.set()
        results = [queue.get(timeout=60) for _ in workers]
        for worker in workers:
            worker.join(20)
            assert worker.exitcode == 0
        assert all(medians == actual == repeat and arrays_match
                   for medians, actual, repeat, arrays_match in results)
        assert results[0][0] != results[1][0]
        cache = Path(experiment_config["output"]).parent/"prepared-cache"
        assert len([p for p in cache.iterdir() if p.is_dir()]) == 2
    finally:
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
                worker.join()
        queue.close()



@pytest.mark.parametrize("populated", [False, True])
@pytest.mark.parametrize("kind", ["instance", "callable", "foreign", "inherited"])
def test_prepared_cache_custom_operations_bypass_cold_and_populated_roots(
        experiment_config, populated, kind):
    from pathlib import Path
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    exp, bands, arm, groups = _prepared_fixture(experiment_config)
    if populated:
        exp._prepared_arrays(bands, arm, groups, "pooled")
    root = Path(exp.config["prepared_cache"])
    before = set(root.iterdir()) if root.exists() else set()
    class Custom(CDFExperiment):
        def _arrays(self, *args):
            arrays, medians = super()._arrays(*args)
            return [a * 2 for a in arrays], medians
    class Child(Custom):
        pass
    class Callable:
        def __call__(self, *args):
            arrays, medians = exp._arrays(*args)
            return [a * 2 for a in arrays], medians
    if kind == "inherited":
        subject = Child(exp.config)
    else:
        subject = CDFExperiment(exp.config)
        if kind == "instance":
            base = subject._arrays
            subject._arrays = lambda *args: ([a * 2 for a in base(*args)[0]], base(*args)[1])
        elif kind == "foreign":
            subject._arrays = Custom(exp.config)._arrays
        else:
            subject._arrays = Callable()
    expected, medians = subject._arrays(bands, arm, groups, "pooled")
    actual, actual_medians = subject._prepared_arrays(bands, arm, groups, "pooled")
    assert actual_medians == medians
    for want, got in zip(expected, actual):
        np.testing.assert_array_equal(want, got)
    assert (set(root.iterdir()) if root.exists() else set()) == before


def test_prepared_cache_natural_inheritance_reuses_base(experiment_config):
    from dskit.pipeline.libs.cdf_experiment import CDFExperiment
    exp, bands, arm, groups = _prepared_fixture(experiment_config)
    class Child(CDFExperiment):
        pass
    expected, medians = exp._prepared_arrays(bands, arm, groups, "pooled")
    actual, actual_medians = Child(exp.config)._prepared_arrays(bands, arm, groups, "pooled")
    assert actual_medians == medians
    for want, got in zip(expected, actual):
        np.testing.assert_array_equal(want, got)
