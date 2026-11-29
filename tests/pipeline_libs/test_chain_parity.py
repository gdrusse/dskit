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
