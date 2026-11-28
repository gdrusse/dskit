"""No-fit contracts for the ADR-0330 panel-source document.

``configs/panel-source-rule-fixes.json`` is ``strike-screen-panel-source.json`` with exactly two
``raw_chain`` keys added (``proxy_quote_fields`` and ``proxy_estimator``), ``data.min_dte`` added
(ADR-0330 Amendment 1) and its two ``notes`` rewritten.
These tests pin that duplication; nothing here opens a store, reads market data or fits.

The third panel's documents (ADR-0330 Amendments 2 and 3) are pinned the same way:
``panel-source-corrections.json`` is the document above plus ``raw_chain.null_open_interest``,
``data.curve_limits`` and the stock-volume source that ends before 2024;
``run-theta-exact-expiry-tables-corrections.json`` is ``run-theta-exact-expiry-tables.json`` plus four
surface options; ``run-stock-volume-pre2024.json`` is ``run-universe-liquidity-20261008.json`` cut to the
panel's stocks with every reader bounded before 2024.

The fourth panel's document (ADR-0330 Amendment 4) is ``panel-source-corrections.json`` with the one key
``data.raw_chain.proxy_estimator`` changed; it is pinned to it by test, and so is every other difference.
"""
import copy
import json
from pathlib import Path

from index_options.cdf_study import RawChainFeatureBuilder, panel_curve_limit_problems
from index_options.theta_exact_expiry import ThetaExactExpiryTables

CONFIGS = Path(__file__).resolve().parents[1] / "configs"
BASE, NEW = "strike-screen-panel-source.json", "panel-source-rule-fixes.json"
FIELDS = ("bid_size", "ask_size", "implied_volatility")
ESTIMATOR = "dskit.pipeline.libs.predictive_cdf:InnerBlockOptionPriceCDF"
OPTIONS = ("proxy_quote_fields", "proxy_estimator")
CORRECTED = "panel-source-corrections.json"
TAILS = "panel-source-tails.json"
TAIL_ESTIMATOR = "dskit.pipeline.libs.predictive_cdf:TailCompletedOptionPriceCDF"
TABLES, TABLES_CORRECTED = "run-theta-exact-expiry-tables.json", "run-theta-exact-expiry-tables-corrections.json"
LIQUIDITY, VOLUME = "run-universe-liquidity-20261008.json", "run-stock-volume-pre2024.json"
VOLUME_SOURCE = "stock-volume-pre2024-20261128"
SEALED_FROM = "2024-01-01"
CURVE_LIMITS = {"min_interior_mass": 0.5, "min_central_width": 0.5, "max_abs_median": 1.0}
SURFACE_OPTIONS = {"wing_fallback": "interpolate", "atm_fallback": "interpolate", "put_call_ratio": "smoothed",
                   "implied_vol_max": 100}


def _json(name):
    return json.loads((CONFIGS / name).read_text())


def _without(document, options=(), floor=False):
    """Return a copy of ``document`` without its two ``notes``, the named ``raw_chain`` keys and,
    when ``floor``, ``data.min_dte``."""
    document = copy.deepcopy(document)
    document.pop("notes")
    document["data"].pop("notes")
    for name in options:
        document["data"]["raw_chain"].pop(name)
    if floor:
        document["data"].pop("min_dte")
    return document


def test_the_document_is_the_base_plus_the_two_options_and_the_min_dte_floor():
    assert _without(_json(NEW), OPTIONS, floor=True) == _without(_json(BASE))


def test_the_min_dte_floor_is_the_owner_ruling_of_eight_days_and_the_base_has_none():
    assert _json(NEW)["data"]["min_dte"] == 8
    assert "min_dte" not in _json(BASE)["data"]
    assert "min_dte" in _json(NEW)["data"]["notes"] and "min_dte" in _json(NEW)["notes"]


def test_the_data_notes_extend_the_base_notes():
    assert _json(NEW)["data"]["notes"].startswith(_json(BASE)["data"]["notes"])


def test_the_raw_chain_block_builds_with_both_options_on():
    builder = RawChainFeatureBuilder(**_json(NEW)["data"]["raw_chain"])
    assert builder.proxy_quote_fields == FIELDS
    assert builder.proxy_estimator == ESTIMATOR
    assert builder.proxy_diagnostics is False


def test_the_base_document_keeps_the_class_defaults():
    builder = RawChainFeatureBuilder(**_json(BASE)["data"]["raw_chain"])
    assert builder.proxy_quote_fields == RawChainFeatureBuilder.QUOTE_FIELDS
    assert builder.proxy_estimator == RawChainFeatureBuilder.PROXY_ESTIMATOR
    assert builder.proxy_diagnostics is False


def test_the_option_names_live_only_under_raw_chain():
    document = _json(NEW)
    document["data"]["raw_chain"] = {key: value for key, value in document["data"]["raw_chain"].items()
                                     if key not in OPTIONS}
    text = json.dumps(_without(document))
    assert not any(name in text for name in OPTIONS)


# -- ADR-0330 Amendments 2 and 3: the third panel's documents ------------------------------------

def test_the_corrections_document_is_the_rule_fixes_document_plus_the_amendment_keys():
    new, old = _json(CORRECTED), _json(NEW)
    stripped = _without(new)
    assert stripped["data"]["raw_chain"].pop("null_open_interest") == "zero"
    assert stripped["data"].pop("curve_limits") == CURVE_LIMITS
    for name, table in stripped["data"]["keyed_tables"]["tables"].items():
        parent = old["data"]["keyed_tables"]["tables"][name]
        assert table["source"] == VOLUME_SOURCE and table["root"] == new["data"]["root"]   # the build's own store
        table["source"], table["root"] = parent["source"], parent["root"]
    assert stripped == _without(old)


def test_the_corrections_notes_extend_the_rule_fixes_notes_and_name_each_addition():
    new, old = _json(CORRECTED), _json(NEW)
    assert new["notes"].startswith(old["notes"]) and new["data"]["notes"].startswith(old["data"]["notes"])
    added = new["data"]["notes"][len(old["data"]["notes"]):]
    assert all(name in added for name in ("null_open_interest", "curve_limits", VOLUME_SOURCE))


def test_the_corrections_raw_chain_block_builds_with_the_decode_on_and_the_parent_keeps_the_default():
    builder = RawChainFeatureBuilder(**_json(CORRECTED)["data"]["raw_chain"])
    assert builder.null_open_interest == "zero"
    assert builder.proxy_quote_fields == FIELDS and builder.proxy_estimator == ESTIMATOR
    parent = RawChainFeatureBuilder(**_json(NEW)["data"]["raw_chain"])
    assert parent.null_open_interest == RawChainFeatureBuilder.NULL_OPEN_INTEREST


def test_the_corrections_curve_limits_validate_and_the_parent_has_none():
    assert panel_curve_limit_problems(_json(CORRECTED)["data"]) == []
    assert "curve_limits" not in _json(NEW)["data"]


def test_the_corrected_tables_document_is_the_tables_document_plus_four_surface_options():
    new, old = _json(TABLES_CORRECTED), _json(TABLES)
    params = new["pipeline"]["tables"]["params"]
    assert {name: params[name] for name in SURFACE_OPTIONS} == SURFACE_OPTIONS
    assert not set(SURFACE_OPTIONS) & set(old["pipeline"]["tables"]["params"])
    stripped, base = copy.deepcopy(new), copy.deepcopy(old)
    for name in SURFACE_OPTIONS:
        stripped["pipeline"]["tables"]["params"].pop(name)
    stripped.pop("notes"), base.pop("notes")
    assert stripped == base and new["notes"].startswith(old["notes"])
    assert ThetaExactExpiryTables.validate_params(params) == []


def test_the_stock_volume_document_is_the_liquidity_document_cut_to_the_panel_stocks_and_sealed_before_2024():
    new, old = _json(VOLUME), _json(LIQUIDITY)
    readers = {name: node for name, node in new["pipeline"].items() if name.startswith("prices_")}
    assert len(readers) == 35 and set(readers) <= set(old["pipeline"])
    # Everything the parent has, but for the intended differences, which are stated here and nowhere else.
    want = {name: copy.deepcopy(old["pipeline"][name]) for name in readers}
    for node in want.values():
        node["params"]["read_bounds"] = {"date": {"end_before": SEALED_FROM}}
    assert all(old["pipeline"][name]["params"]["read_bounds"]["date"]["end_before"] > SEALED_FROM
               for name in readers)                                             # the parent reads the sealed years
    want["bars"] = copy.deepcopy(old["pipeline"]["bars"])
    want["bars"]["inputs"] = {name[len("prices_"):]: old["pipeline"]["bars"]["inputs"][name[len("prices_"):]]
                              for name in readers}                              # the parent's wiring, 35 of its inputs
    for name in ("volume22", "volume66"):
        want[name] = copy.deepcopy(old["pipeline"][name])
        want[name + "_write"] = copy.deepcopy(old["pipeline"][name + "_write"])
        written, parent_written = new["pipeline"][name + "_write"]["params"], want[name + "_write"]["params"]
        assert written["path"] != parent_written["path"] and written["source"] != parent_written["source"]
        assert Path(written["path"]).name == Path(parent_written["path"]).name        # the same file, elsewhere
        assert LIQUIDITY in written["source"] and "Amendment 3" in written["source"]
        parent_written.update(path=written["path"], source=written["source"])
    assert new["pipeline"] == want                                                # nothing else differs, in any node
    for symbol, wired in new["pipeline"]["bars"]["inputs"].items():
        assert wired == f"$prices_{symbol}.records"                               # each bars input reads its own symbol
        assert readers["prices_" + symbol]["params"]["key"].lower() == symbol
    for name in ("volume22", "volume66"):
        assert new["pipeline"][name]["inputs"] == {"bars": "$bars.merged"}        # both read the one merged output
        assert new["pipeline"][name + "_write"]["inputs"] == {"records": f"${name}.records"}
    assert set(new) == set(old) == {"name", "notes", "pipeline", "outputs"}
    assert set(new["outputs"]) == set(old["outputs"]) and new["outputs"] != old["outputs"]
    assert LIQUIDITY in new["notes"] and SEALED_FROM in new["notes"]


def test_the_panel_reads_the_stream_the_stock_volume_document_writes_under_its_own_name():
    run, tables = _json(VOLUME), _json(CORRECTED)["data"]["keyed_tables"]["tables"]
    assert run["name"] == VOLUME_SOURCE                                           # the build's registered source name
    assert set(tables) == {"volume22", "volume66"}
    for stream, table in tables.items():
        write = run["pipeline"][stream + "_write"]["params"]
        fields = run["pipeline"][stream]["params"]["volume_liquidity"]["fields"]
        assert table["source"] == run["name"] and table["stream"] == stream == Path(write["path"]).stem
        assert set(table["columns"].values()) == set(table["columns"]) == set(fields.values())
    assert VOLUME_SOURCE in _json(CORRECTED)["data"]["notes"]


# -- ADR-0330 Amendment 4: the fourth panel's document -------------------------------------------

def test_the_tails_document_is_the_corrections_document_with_only_the_estimator_changed():
    new, old = _json(TAILS), _json(CORRECTED)
    assert old["data"]["raw_chain"]["proxy_estimator"] == ESTIMATOR
    assert new["data"]["raw_chain"].pop("proxy_estimator") == TAIL_ESTIMATOR
    old["data"]["raw_chain"].pop("proxy_estimator")
    assert _without(new) == _without(old)                                    # any other difference, in any key, fails


def test_the_tails_notes_extend_the_corrections_notes_with_one_sentence_naming_the_class():
    new, old = _json(TAILS), _json(CORRECTED)
    assert new["notes"].startswith(old["notes"]) and new["data"]["notes"].startswith(old["data"]["notes"])
    for added in (new["notes"][len(old["notes"]):], new["data"]["notes"][len(old["data"]["notes"]):]):
        assert added.strip().count(". ") == 0 and added.strip().endswith(".")      # one sentence
        assert "Amendment 4" in added and "TailCompletedOptionPriceCDF" in added and CORRECTED in added


def test_the_tails_raw_chain_block_builds_with_the_tail_completed_estimator_and_the_rest_as_before():
    new = RawChainFeatureBuilder(**_json(TAILS)["data"]["raw_chain"])
    old = RawChainFeatureBuilder(**_json(CORRECTED)["data"]["raw_chain"])
    assert new.proxy_estimator == TAIL_ESTIMATOR and old.proxy_estimator == ESTIMATOR
    assert {**new._proxy_options(), "estimator": ESTIMATOR} == old._proxy_options()
    assert new._proxy_class.__name__ == "TailCompletedOptionPriceCDF"


# -- ADR-0330 Amendment 5: quote quality and median-based tail cap -------------------------------

def test_quote_quality_document_changes_only_the_three_approved_curve_options():
    path = CONFIGS / "panel-source-quote-quality.json"
    assert path.exists(), "the approved quote-quality panel document is missing"
    new, old = _json(path.name), _json(TAILS)
    stripped = _without(new)
    options = stripped["data"]["raw_chain"]
    assert options.pop("max_proxy_relative_spread") == 1.0
    assert options["min_wing_nodes"] == 3
    assert options["proxy_estimator"] == "dskit.pipeline.libs.predictive_cdf:MedianTailCompletedOptionPriceCDF"
    options["min_wing_nodes"] = old["data"]["raw_chain"]["min_wing_nodes"]
    options["proxy_estimator"] = old["data"]["raw_chain"]["proxy_estimator"]
    assert stripped == _without(old)


def test_quote_quality_document_constructs_the_declared_builder():
    path = CONFIGS / "panel-source-quote-quality.json"
    assert path.exists(), "the approved quote-quality panel document is missing"
    builder = RawChainFeatureBuilder(**_json(path.name)["data"]["raw_chain"])
    assert builder.max_proxy_relative_spread == 1.0
    assert builder.min_wing_nodes == 3
    assert builder.proxy_estimator.endswith(":MedianTailCompletedOptionPriceCDF")
