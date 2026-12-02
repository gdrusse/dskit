"""Choosing copula settings without peeking: screen, gate and confirm (ADR-0332).

A procedure that picks a dependence model from scored history needs four steps, each with
its own object:

* :class:`StrengthScreen` picks a correction strength ``zeta`` from a declared grid by the
  Brier score of each forecast's own issued map (:class:`ThresholdMapDistribution`, scored by
  :class:`~dskit.pipeline.distribution_scores.ThresholdBrier`; the map's values are read from
  the chain's output, never recomputed here).
* :class:`NominatingScreen` ranks candidates on the unit sums it is handed and records every
  candidate in an :class:`~dskit.pipeline.attempts.AttemptRegistry`; it gives no verdict.
* :class:`FeasibilityGate` decides, before any confirmation data is read, whether the test
  could decide at all: the certified dependence bounds and the power.
* :class:`ConfirmationLadder` tests a fixed family of keys once, in a conditional order,
  under a :class:`~dskit.pipeline.attempts.FixedFamilyLedger` written before the first fit,
  and writes a verdict only with a ``lineage_overlap`` statement.

Import cost: stdlib only.
"""

import hashlib
import json
import math
import pathlib

from dskit.pipeline.attempts import FixedFamilyLedger
from dskit.pipeline.distribution_scores import ThresholdBrier
from dskit.pipeline.node import atomic_write
from dskit.pipeline.records import number_ok

__all__ = ["ConfirmationLadder", "FeasibilityGate", "NominatingScreen", "StrengthScreen",
           "ThresholdMapDistribution"]


def _finite(owner, name, value):
    """Return ``value`` as a float, refusing anything but a finite number."""
    if not number_ok(value):
        raise ValueError(f"{owner}: {name} must be a finite number, got {value!r}")
    return float(value)


class ThresholdMapDistribution:
    """A correction map as a forecast distribution known only at its thresholds.

    ``cdf(t)`` is the map's value at threshold ``t``; any other ``t`` refuses, so a score
    can only evaluate the map where the chain stated it.

    Parameters
    ----------
    thresholds : sequence of float
        Strictly increasing, inside (0, 1).
    values : sequence of float
        One per threshold, non-decreasing, inside [0, 1].
    """

    def __init__(self, thresholds, values):
        t, v = [float(x) for x in thresholds], [float(x) for x in values]
        if len(t) != len(v) or not t:
            raise ValueError("a map needs one value per threshold and at least one threshold")
        if any(not 0 < x < 1 for x in t) or any(b <= a for a, b in zip(t, t[1:])):
            raise ValueError(f"map thresholds must be strictly increasing inside (0, 1), got {t}")
        if any(not number_ok(y) or not 0 <= y <= 1 for y in v) or any(b < a for a, b in zip(v, v[1:])):
            raise ValueError(f"map values must be non-decreasing inside [0, 1], got {v}")
        self._at = dict(zip(t, v))

    def cdf(self, t):
        """Return the map's value at threshold ``t``; a ``t`` that is not a threshold refuses."""
        if t not in self._at:
            raise ValueError(f"{t} is not a threshold of this map ({sorted(self._at)})")
        return self._at[t]


class StrengthScreen:
    """Pick the correction strength ``zeta`` by the Brier score of each forecast's issued map.

    A row is one scored forecast: ``origin``, ``stamped_at`` (the cutoff that stamped its map
    version), ``values`` (the map at the thresholds) and ``u`` (the raw PIT). Its score is
    ``ThresholdBrier(thresholds)`` of the map against ``u``. The zeta with the lowest mean is
    picked; ties go to the larger zeta.

    Parameters
    ----------
    thresholds : sequence of float
        The map's thresholds.
    grid : sequence of float
        The declared zeta values, unique and at least 0.
    """

    ROW_FIELDS = ("origin", "stamped_at", "values", "u")

    def __init__(self, thresholds, grid):
        owner = type(self).__name__
        self.rule = ThresholdBrier(list(thresholds))
        self.thresholds = self.rule.thresholds
        values = list(grid) if isinstance(grid, (list, tuple)) else []
        if not values or len(set(values)) != len(values):
            raise ValueError(f"{owner}: grid must be a nonempty list of unique zeta values")
        self.grid = tuple(_finite(owner, "a zeta", z) for z in values)
        if any(z < 0 for z in self.grid):
            raise ValueError(f"{owner}: zeta must be at least 0")

    def _row_score(self, row):
        missing = [f for f in self.ROW_FIELDS if f not in row]
        if missing:
            raise ValueError(f"a screen row lacks {missing}")
        if row["stamped_at"] > row["origin"]:
            raise ValueError(f"origin {row['origin']}: its map was stamped at {row['stamped_at']}, after the "
                             "origin; a forecast is scored only by a map issued by then")
        dist = ThresholdMapDistribution(self.thresholds, row["values"])
        return self.rule.score(dist, _finite(type(self).__name__, "u", row["u"]))

    def score(self, rows):
        """Return the mean score of ``rows``; no row refuses."""
        scores = [self._row_score(row) for row in rows]
        if not scores:
            raise ValueError("no row to score")
        return math.fsum(scores) / len(scores)

    def pick(self, rows_by_zeta):
        """Return ``{zeta, means}``: the lowest mean (ties to the larger zeta) over the whole grid."""
        given = {float(z) for z in rows_by_zeta}
        if given != set(self.grid):
            raise ValueError(f"rows must be given for exactly the grid {list(self.grid)}, got {sorted(given)}")
        means = {z: self.score(rows) for z, rows in rows_by_zeta.items()}
        zeta = min(means, key=lambda z: (means[z], -z))
        return {"zeta": zeta, "means": means}


class NominatingScreen:
    """Rank candidates on their unit sums, record every attempt, and nominate one (no verdict).

    Each candidate is recorded in ``registry`` under a key of :attr:`KEY_FIELDS` (the context
    plus its own settings), so every setting ever screened is counted. The candidate with the
    highest mean unit sum is nominated; an exact tie goes to the simpler candidate, the one
    earlier in ``simplicity``.

    Parameters
    ----------
    registry : AttemptRegistry
        Where the attempts are appended.
    simplicity : sequence of str
        Every candidate id, simplest first.
    """

    KEY_FIELDS = ("window", "epsilon", "band", "block", "gap", "zeta", "recipe_sha256", "term", "settings")

    def __init__(self, registry, simplicity):
        ids = list(simplicity) if isinstance(simplicity, (list, tuple)) else []
        if not ids or len(set(ids)) != len(ids) or any(not isinstance(i, str) or not i for i in ids):
            raise ValueError("simplicity must list every candidate id once, simplest first")
        self.registry, self.simplicity = registry, tuple(ids)

    def nominate(self, unit_sums, settings, context):
        """Return ``{nominated, ranking, means}`` and record one attempt per candidate.

        Parameters
        ----------
        unit_sums : mapping of str to mapping
            Candidate id to its unit sums (unit name to sum); every candidate has the same units.
        settings : mapping of str to dict
            Candidate id to its settings (stored in the attempt key).
        context : dict
            Every field of :attr:`KEY_FIELDS` but ``settings``.
        """
        fields = [f for f in self.KEY_FIELDS if f != "settings"]
        missing = [f for f in fields if f not in context]
        if missing or set(context) - set(fields):
            raise ValueError(f"context must hold exactly {fields}; missing {missing}")
        if set(unit_sums) != set(self.simplicity) or set(settings) != set(self.simplicity):
            raise ValueError(f"unit sums and settings must name exactly the candidates {list(self.simplicity)}")
        units = {cid: set(sums) for cid, sums in unit_sums.items()}
        first = units[self.simplicity[0]]
        if not first or any(u != first for u in units.values()):
            raise ValueError("every candidate must be summed over the same nonempty units")
        means = {}
        for cid in self.simplicity:
            sums = unit_sums[cid]
            means[cid] = math.fsum(_finite("NominatingScreen", "a unit sum", sums[u]) for u in sorted(first)) / len(first)
        ranking = sorted(self.simplicity, key=lambda cid: (-means[cid], self.simplicity.index(cid)))
        for cid in self.simplicity:
            self.registry.record({**context, "settings": {"id": cid, **settings[cid]}},
                                 mean=means[cid], units=len(first), rank=ranking.index(cid) + 1)
        return {"nominated": ranking[0], "ranking": ranking, "means": means}


class FeasibilityGate:
    """Whether a confirmation could decide, judged before its data is read.

    Open only if all three hold, checked in this order: (a) the unit rule's dependence bound
    ``rho_upper <= rho_cert``; (b) the gap-scale autocorrelation bound ``phi_upper <=
    phi_cert``; (c) the ladder's ``power >= min_power``. Otherwise "infeasible, control kept",
    naming every failing condition, the first one first.

    Parameters
    ----------
    rho_cert, phi_cert : float
        The certified values (from the certification run).
    min_power : float
        The least power, in (0, 1].
    """

    CONFIG_KEYS = ("certification", "rho_cert", "phi_cert", "min_power")

    def __init__(self, rho_cert, phi_cert, min_power):
        owner = type(self).__name__
        self.rho_cert = _finite(owner, "rho_cert", rho_cert)
        self.phi_cert = _finite(owner, "phi_cert", phi_cert)
        self.min_power = _finite(owner, "min_power", min_power)
        if not 0 < self.min_power <= 1:
            raise ValueError(f"{owner}: min_power must lie in (0, 1]")

    @classmethod
    def from_config(cls, block, base):
        """Build from a config block {certification {path, sha256}, rho_cert, phi_cert, min_power}.

        The certification file is read only after its sha256 matches; its ``rho_cert`` and
        ``phi_cert`` must be numbers equal to the block's. A null anywhere refuses.
        """
        if not isinstance(block, dict) or set(block) != set(cls.CONFIG_KEYS):
            raise ValueError(f"the feasibility block must hold exactly {list(cls.CONFIG_KEYS)}")
        nulls = [k for k in cls.CONFIG_KEYS if block[k] is None]
        if nulls:
            raise ValueError(f"the feasibility block has null {nulls}: the certification has not been run")
        ref = block["certification"]
        if not isinstance(ref, dict) or set(ref) != {"path", "sha256"} or None in ref.values():
            raise ValueError("certification must be a file reference {path, sha256}")
        path = pathlib.Path(base) / ref["path"]
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != ref["sha256"]:
            raise ValueError(f"the certification {path} does not match its sha256")
        certified = json.loads(raw)
        for key in ("rho_cert", "phi_cert"):
            if certified.get(key) is None:
                raise ValueError(f"the certification {path} certifies no {key}")
            if certified[key] != block[key]:
                raise ValueError(f"{key} {block[key]} is not the certification's {certified[key]}")
        return cls(block["rho_cert"], block["phi_cert"], block["min_power"])

    def decide(self, rho_upper, phi_upper, power):
        """Return ``{status, failing, outcome}``: "open", or "infeasible" with the failing conditions."""
        owner = type(self).__name__
        rho_upper, phi_upper = _finite(owner, "rho_upper", rho_upper), _finite(owner, "phi_upper", phi_upper)
        power = _finite(owner, "power", power)
        failing = []
        if rho_upper > self.rho_cert:
            failing.append(f"unit rule: rho_upper {rho_upper} exceeds rho_cert {self.rho_cert}")
        if phi_upper > self.phi_cert:
            failing.append(f"gap dependence: phi_upper {phi_upper} exceeds phi_cert {self.phi_cert}")
        if power < self.min_power:
            failing.append(f"power: {power} is below {self.min_power}")
        if failing:
            return {"status": "infeasible", "failing": failing, "outcome": "infeasible, control kept"}
        return {"status": "open", "failing": [], "outcome": "open"}


class _LineageLedger(FixedFamilyLedger):
    """A fixed-family ledger whose header also carries the lineage statement."""

    def __init__(self, path, family, keys, alpha, lineage):
        super().__init__(path, family, keys, alpha)
        self.lineage = lineage

    def _header(self):
        return {**super()._header(), "lineage_overlap": self.lineage}

    def started(self):
        """Say whether this family already has a row in the file."""
        return bool(self._rows())


class ConfirmationLadder:
    """A fixed family of keys tested once, in a conditional order, and its verdict.

    The first key is the gate (a candidate against the control); the others are tested only
    if it passes. Each key holds ``alpha / len(keys)`` (Bonferroni, arbitrary dependence).
    The ledger header, with the lineage statement, is written before the first test, and a
    second run on the same ledger refuses.

    Parameters
    ----------
    ledger_path : str or path
        The ledger file.
    family : str
        The family's name in the ledger.
    keys : sequence of str
        Every key, gate first.
    alpha : float
        The family's error level.
    lineage_overlap : dict
        ``recipe_sha256``, ``quarters`` (nonempty list) and ``statement`` (nonempty text):
        which recipe, which quarters, and which selection work already read them.
    comparisons : mapping of str to (str, str)
        Key to (candidate family, control family).
    band : int
        The largest horizon, in sessions, the verdict covers.
    """

    PROMOTED = "promotion on development evidence"
    KEPT = "control kept"
    LINEAGE_KEYS = ("recipe_sha256", "quarters", "statement")

    def __init__(self, ledger_path, family, keys, alpha, lineage_overlap, comparisons, band):
        self.lineage = self.checked_lineage(lineage_overlap)
        keys = list(keys) if isinstance(keys, (list, tuple)) else []
        if set(comparisons) != set(keys) or any(len(tuple(comparisons[k])) != 2 for k in keys):
            raise ValueError("comparisons must give (candidate, control) for exactly the keys")
        if type(band) is not int or band < 0:
            raise ValueError(f"band must be an integer >= 0, got {band!r}")
        self.ledger = _LineageLedger(ledger_path, family, keys, alpha, self.lineage)
        self.keys, self.band = tuple(keys), band
        self.comparisons = {k: tuple(comparisons[k]) for k in keys}

    @classmethod
    def checked_lineage(cls, lineage):
        """Return ``lineage`` when it names a recipe hash, quarters and a statement; refuse otherwise."""
        if (not isinstance(lineage, dict) or set(lineage) != set(cls.LINEAGE_KEYS)
                or not isinstance(lineage["statement"], str) or not lineage["statement"].strip()
                or not isinstance(lineage["quarters"], list) or not lineage["quarters"]
                or not isinstance(lineage["recipe_sha256"], str) or len(lineage["recipe_sha256"]) != 64):
            raise ValueError("lineage_overlap must hold recipe_sha256 (64 hex), quarters (nonempty) and a nonempty "
                             "statement naming the selection work that read those quarters")
        return json.loads(json.dumps(lineage))

    def run(self, test_key):
        """Test the keys in order and return ``{key: ledger row}`` of those tested.

        ``test_key(key)`` returns a p-value, or a dict with ``p_value`` and evidence to store.
        """
        if self.ledger.started():
            raise ValueError(f"the ledger {self.ledger.path} already holds family {self.ledger.family!r}: "
                             "a confirmation runs once")
        pathlib.Path(self.ledger.path).parent.mkdir(parents=True, exist_ok=True)
        self.ledger.prepare()
        reserved = {"record_kind", "family", "key", "p_value", "adjusted_p", "allocation", "passes"}
        results = {}
        for key in self.keys:
            if key != self.keys[0] and not results[self.keys[0]]["passes"]:
                break
            outcome = test_key(key)
            if isinstance(outcome, dict):
                evidence = {k: v for k, v in outcome.items() if k not in reserved}
                results[key] = self.ledger.record(key, outcome["p_value"], **evidence)
            else:
                results[key] = self.ledger.record(key, outcome)
        return results

    def verdict(self, results, lineage_overlap, term, path):
        """Write and return the verdict record at ``path`` (which must not exist yet).

        Refuses, writing nothing, without a lineage statement or with one that is not the
        ledger's. The outcome is :attr:`PROMOTED` when the gate key passed, else :attr:`KEPT`;
        ``family`` is the passing conditional key's candidate with the smallest p (ties in key
        order), else the gate's candidate, and ``control`` what that family was tested against.
        """
        lineage = self.checked_lineage(lineage_overlap)
        if lineage != self.lineage:
            raise ValueError("lineage_overlap is not the statement the ledger was prepared with")
        if not isinstance(term, str) or not term:
            raise ValueError("term must name the column the unit sums were built from")
        path = pathlib.Path(path)
        if path.exists():
            raise ValueError(f"a verdict already exists at {path}")
        gate = self.keys[0]
        if gate not in results:
            raise ValueError(f"the gate key {gate!r} has no result")
        passed = [k for k in self.keys[1:] if k in results and results[k]["passes"]]
        if not results[gate]["passes"]:
            outcome, family, control = self.KEPT, self.comparisons[gate][1], self.comparisons[gate][1]
        elif passed:
            best = min(passed, key=lambda k: (results[k]["p_value"], self.keys.index(k)))
            outcome, (family, control) = self.PROMOTED, self.comparisons[best]
        else:
            outcome, (family, control) = self.PROMOTED, self.comparisons[gate]
        record = {"outcome": outcome, "family": family, "control": control, "band": self.band, "term": term,
                  "lineage_overlap": lineage, "ledger_family": self.ledger.family,
                  "keys": {k: {"p_value": r["p_value"], "passes": r["passes"]} for k, r in results.items()}}
        text = json.dumps(record, indent=1, sort_keys=True, allow_nan=False) + "\n"
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(str(path), text.encode("utf-8"))
        return record
