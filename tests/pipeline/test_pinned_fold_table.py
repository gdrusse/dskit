"""ADR-0332 owner answer 4 (unit U6a): the pinned fold-table reader is public.

``kinds_split.PinnedFoldTable`` owns the spec and row checks that were
``libs.predictive_cdf._FoldPlan``'s; ``_FoldPlan`` reads through it. Every table
here is synthetic and written by the test, in the shape of the 2019 two-fold table.
"""

import hashlib
import json

import pytest

from dskit.pipeline import kinds_split
from dskit.pipeline.kinds_split import PinnedFoldTable

#: A synthetic table of the 2019 two-fold shape: fold 1 forecasts the first half,
#: fold 2 (trained through the end of fold 1's window) the second half.
TWO_FOLDS = [
    {"fold": 1, "role": "warmup", "train_start": "2016-01-04", "train_end": "2018-12-31",
     "val_start": "2019-01-02", "val_end": "2019-06-28"},
    {"fold": 2, "role": "scored", "train_start": "2016-01-04", "train_end": "2019-06-28",
     "val_start": "2019-07-01", "val_end": "2019-12-31"},
]


def _write(tmp_path, rows, **over):
    path = tmp_path / "folds.jsonl"
    path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    spec = {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "holdout_start": "2024-01-01", "cal_n": 20, "roles": ["warmup", "scored"]}
    return path, {**spec, **over}


def test_the_two_fold_shape_loads(tmp_path):
    _, spec = _write(tmp_path, TWO_FOLDS)
    table = PinnedFoldTable(spec, PinnedFoldTable.ROLES)
    assert sorted(table.folds) == [1, 2]
    assert table.scored_start == "2019-07-01"
    assert table.warmup_ids == [1] and table.scored_ids == [2]
    assert table.rows() == TWO_FOLDS


def test_validation_window_returns_the_table_dates(tmp_path):
    _, spec = _write(tmp_path, TWO_FOLDS)
    table = PinnedFoldTable(spec, PinnedFoldTable.ROLES)
    assert table.validation_window(2) == ("2019-07-01", "2019-12-31")
    assert table.validation_window(1) == ("2019-01-02", "2019-06-28")
    with pytest.raises(ValueError, match="no fold 3"):
        table.validation_window(3)


def test_rows_are_copies(tmp_path):
    _, spec = _write(tmp_path, TWO_FOLDS)
    table = PinnedFoldTable(spec, PinnedFoldTable.ROLES)
    table.rows()[0]["val_end"] = "2030-01-01"
    assert table.validation_window(1) == ("2019-01-02", "2019-06-28")


def test_a_changed_byte_refuses_on_sha256(tmp_path):
    path, spec = _write(tmp_path, TWO_FOLDS)
    path.write_bytes(path.read_bytes().replace(b"2019-12-31", b"2019-12-30"))
    with pytest.raises(ValueError, match="sha256 mismatch"):
        PinnedFoldTable(spec, PinnedFoldTable.ROLES)


@pytest.mark.parametrize("holdout", ["2019-12-31", "2019-11-01"])
def test_a_fold_validating_on_or_after_holdout_start_refuses(tmp_path, holdout):
    _, spec = _write(tmp_path, TWO_FOLDS, holdout_start=holdout)
    with pytest.raises(ValueError, match="on or after holdout_start"):
        PinnedFoldTable(spec, PinnedFoldTable.ROLES)


def test_a_malformed_spec_refuses_before_any_read(tmp_path):
    with pytest.raises(ValueError, match="invalid fold_table"):
        PinnedFoldTable({"path": str(tmp_path / "absent.jsonl")}, PinnedFoldTable.ROLES)
    with pytest.raises(ValueError, match="invalid fold_table"):
        PinnedFoldTable.check_spec("folds.jsonl", PinnedFoldTable.ROLES)


@pytest.mark.parametrize("roles", [(), ("scored", "warmup"), ("warmup",), ("validation",),
                                   ("scored", "scored")])
def test_the_role_vocabulary_must_be_an_ordered_subset_with_a_scored_role(tmp_path, roles):
    _, spec = _write(tmp_path, TWO_FOLDS)
    with pytest.raises(ValueError, match="role vocabulary"):
        PinnedFoldTable(spec, roles)


def test_the_vocabulary_is_the_plan_kind_constants():
    assert PinnedFoldTable.ROLES == (kinds_split._ROLE_WARMUP, kinds_split._ROLE_SCORED)


def test_fold_plan_reads_through_the_public_table():
    from dskit.pipeline.libs import predictive_cdf
    assert predictive_cdf._FoldPlan.ROLES is PinnedFoldTable.ROLES
    assert issubclass(predictive_cdf._PlanFoldTable, PinnedFoldTable)
    source = open(predictive_cdf.__file__).read()
    # A move, not a copy: the checks live only in kinds_split.
    assert "fold table row is not a rolling-origin-plan fold" not in source
    assert "sha256 must be 64 lowercase hex digits" not in source
