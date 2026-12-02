"""The Julia mixture of DskitChain agrees with the Python MixtureCurve through one committed fixture."""

import json
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("scipy")

from dskit.pipeline.libs.predictive_cdf import MixtureCurve  # noqa: E402

FIXTURE = Path(__file__).resolve().parents[2] / "julia/DskitChain/test/fixtures/mixture_parity.json"
COMPONENTS = 45
Z_VALUES = [-3.0, -1.0, 0.0, 0.5, 2.0]
PROBABILITIES = [1e-6, 0.01, 0.5, 0.99, 1 - 1e-6]


def build():
    """Regenerate the fixture from the Python owner: 45 components, five points, five quantiles."""
    raw = np.arange(1, COMPONENTS + 1, dtype=float)
    weights, centres = raw / raw.sum(), np.linspace(-2, 2, COMPONENTS)
    widths = 0.5 + 0.02 * np.arange(COMPONENTS)
    curve = MixtureCurve([weights], [centres], [widths])
    return {"weights": weights.tolist(), "centres": centres.tolist(), "widths": widths.tolist(),
            "z": Z_VALUES, "cdf": curve.cdf(np.array(Z_VALUES))[0].tolist(),
            "q": PROBABILITIES, "quantile": curve.quantile(np.array(PROBABILITIES))[0].tolist()}


def test_committed_fixture_is_what_the_python_owner_gives():
    committed, rebuilt = json.loads(FIXTURE.read_text(encoding="utf-8")), build()
    assert committed.keys() == rebuilt.keys()
    for key in rebuilt:
        np.testing.assert_allclose(committed[key], rebuilt[key], rtol=0, atol=1e-14, err_msg=key)


# --- ADR-0332 section 9 (U6b): the centring check is the Julia kernel's rule -----------------------

FIXTURES = FIXTURE.parent
JULIA_TEST = FIXTURE.parents[1] / "runtests.jl"
#: The sha256 of the two fixtures as U5a committed them (84982fb5); runtests.jl pins the same bytes.
SIGN_TEST_SHA256 = {"sign_test_parity.json": "45be90cbdf3fe340c6866b587ba05c818d8d6b050d3cf5b7936d6466fc9badba",
                    "sign_test_selection.json": "e281b694a94e883f416cff40da9a9037114a7b7820d0ba918a65c22370f74f4d"}


def _cases(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))["cases"]


def test_the_shared_fixtures_are_the_bytes_both_languages_pin():
    import hashlib
    julia = JULIA_TEST.read_text(encoding="utf-8")
    for name, digest in SIGN_TEST_SHA256.items():
        assert hashlib.sha256((FIXTURES / name).read_bytes()).hexdigest() == digest, name
        assert digest in julia, f"runtests.jl does not pin {name}"


def test_the_python_sign_test_reproduces_the_parity_fixture():
    from dskit.pipeline.copula_diagnostics import PitCentringCheck
    cases = _cases("sign_test_parity.json")
    assert cases
    for case in cases:
        assert abs(PitCentringCheck.p_value(case["k"], case["n"]) - case["p"]) <= 1e-12, case


def test_the_python_sample_reproduces_every_selection_case():
    from dskit.pipeline.copula_diagnostics import PitCentringCheck
    cases = {case["name"]: case for case in _cases("sign_test_selection.json")}
    assert set(cases) >= {"forty", "forty_shifted", "ragged", "no_horizon"}
    for case in cases.values():
        rows = [(origin, w) for origin, cell, w in case["rows"] if cell == case["cell"]]
        assert len(rows) == case["m"], case["name"]
        kept = PitCentringCheck.sample(rows, case["hmax"])
        assert [origin for origin, _ in kept] == case["kept_origins"], case["name"]
        assert len(kept) == case["n"] and PitCentringCheck.upper_count(kept) == case["k"], case["name"]
        assert abs(PitCentringCheck.check(rows, case["hmax"])["p"] - case["p"]) <= 1e-12, case["name"]
        assert PitCentringCheck.sample(list(reversed(rows)), case["hmax"]) == kept, case["name"]
    assert cases["forty"]["kept_origins"] == [1, 6, 11, 16, 21, 26, 31, 36]
    assert (cases["forty"]["k"], cases["forty_shifted"]["k"]) == (2, 8)
