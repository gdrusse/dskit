"""The shipped synthetic hedge-policy config validates and runs end to end (ADR-0339 item 4)."""

import json
from pathlib import Path

from dskit.pipeline.document import PipelineDocument
from dskit.pipeline.driver import run_document
from dskit.pipeline.planner import plan


def _document(child_root, run_root):
    obj = json.loads((child_root / "configs/run-hedge-policy-synthetic.json").read_text())
    obj["outputs"]["run_root"] = str(run_root)
    return PipelineDocument.from_obj(obj)


def test_config_plans_with_every_node(child_root, tmp_path):
    the_plan = plan(_document(child_root, tmp_path))
    assert {"paths", "chain", "orders", "compare"} <= set(the_plan.order)


def test_the_run_finishes_every_node_and_compares_the_policies(child_root, tmp_path):
    result = run_document(_document(child_root, tmp_path), asof="2026-12-01", journal=False)
    states = json.loads((Path(result.run_dir) / "result.json").read_text())
    assert states["exit_code"] == 0 and states["halted_at"] == ""
    assert states["node_states"] and set(states["node_states"].values()) == {"ok"}
    carry = json.loads((Path(result.run_dir) / "carry.json").read_text())
    assert len(carry["compare"]["policies"]) >= 2
