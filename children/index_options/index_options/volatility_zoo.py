"""The fit documents and stage manifests of the volatility-correction zoo (ADR-0335; plan sections 4 to 7).

One settings file (``configs/volatility-correction-zoo/settings.json``) declares everything that can change:
the recorded fl21 template and its pin, the panel and its metadata pins, the fold table, the published grid's
value hash, seeds, the tuned training values, the encoders, the input sets, the losses, the families, the
locations and each stage's cells. This module holds mechanism only. A document is the recorded template with
the cell's overrides; every key that differs from the recorded document is listed in the cell's manifest entry
and in the document's ``study.notes`` (ADR-0330 Amendment 3, Decision 10; a ``CDFExperiment`` document has no
top-level ``notes``). The documents and manifests beside the settings file are this module's output and are
pinned to it by test: change the settings and run ``write``, never edit them by hand.

The rules the generator and :meth:`VolatilityZoo.audit` enforce (the scorer is to call ``audit`` too): every
document states ``capacity.pooled.ticker_heads``, true exactly for the settings' heads input set (ADR-0335 R1;
ADR-0330 Amendment 1 Decision 4 and Amendment 3 Decision 9 for every other arm); a document whose losses name
a listed term (``CDFExperiment.LISTED_TERMS``) declares ``study.decision_context`` and routes every local term
through ``training.context_sources``, and one that names none declares neither (R2 as restored in Revision 3);
every document carries ``reference_population`` (R4); no input in the panel's removed or fill-gate lists is
used and every arm lists its inputs in ``complete_columns``, so nothing is filled. A document that would name a
listed term while the listed-context asset is unbuilt is not generated: its cell is ``blocked``.

Nothing here fits, scores, launches or calls a storage or compute tool. The only reads are the settings file
and the small pinned JSON/text files it names, each verified by sha256; no panel row is read.

CLI (from ``children/index_options``)::

    python -m index_options.volatility_zoo write SETTINGS   # regenerate every document and manifest
    python -m index_options.volatility_zoo check SETTINGS   # 0 same, 3 same but cells blocked, 1 differs/refused
    python -m index_options.volatility_zoo plan SETTINGS    # print the units and what each needs; writes nothing
"""

import copy
import fnmatch
import hashlib
import importlib.metadata
import json
import math
import sys
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from dskit.pipeline.base import value_hash

__all__ = ["VolatilityZoo", "main"]

#: The module's import name, also under ``python -m`` (where ``__name__`` is ``__main__``).
MODULE = __spec__.name if __spec__ is not None else __name__
#: What a manifest says about a unit that is not a fit (pools and the market-neutral reference are scorer-side).
NO_FIT = "no fit"
#: The blocking reason of a cell whose listed context has no built asset.
LISTED_UNBUILT = "listed-context asset not built"
GENERATED, BLOCKED, REUSE = "generated", "blocked", "reuse"

_PIN = ("path", "sha256")
_SCHEMA = {
    (): ("name", "provenance", "template", "panel", "reference_population", "listed_context", "grid",
         "fold_table", "date_upper_exclusive", "end_upper_exclusive", "output_root", "source_pins",
         "dependencies", "training", "local_multiplier", "encoders", "input_sets", "losses", "families",
         "locations", "files", "stages"),
    ("provenance",): ("original_generator", "original_settings"),
    ("provenance", "original_generator"): _PIN,
    ("provenance", "original_settings"): _PIN,
    ("template",): ("path", "sha256", "arm", "input_set", "loss"),
    ("panel",): ("path", "sha256", "symbols", "tickers_sha256", "inputs_removed", "acceptance"),
    ("panel", "symbols"): _PIN,
    ("panel", "inputs_removed"): _PIN,
    ("panel", "acceptance"): _PIN,
    ("reference_population",): ("eligible",),
    ("listed_context",): ("column", "planned_panel", "panel", "panel_sha256"),
    ("grid",): ("path", "block", "value_hash"),
    ("fold_table",): ("path", "sha256", "holdout_start", "cal_n", "roles", "folds_by_role"),
    ("source_pins",): ("root", "files"),
    ("training",): ("seeds", "learning_rate", "dropout", "weight_decay", "epochs", "patience"),
    ("input_sets",): ("heads", "sets"),
    ("files",): ("manifest", "document", "output"),
    ("stages",): ("1", "2", "3"),
    ("stages", "1"): ("input_sets", "losses", "family", "location", "encoder"),
    ("stages", "2"): ("cells", "families", "locations"),
    ("stages", "3"): ("loss", "input_set", "encoders", "control", "pool_candidate", "market_weights"),
}
#: Named maps: every entry (``notes`` aside) has exactly these keys.
_ENTRIES = {("encoders",): ("from", "params", "sequence"), ("input_sets", "sets"): ("extends", "columns"),
            ("losses",): ("global", "local"), ("families",): ("components", "family"), ("locations",): None}


def _where(path):
    return ".".join(path) or "top level"


def _exact(block, path, keys):
    """Refuse a settings block whose keys are not exactly ``keys`` (``notes`` is always allowed)."""
    if not isinstance(block, dict):
        raise ValueError(f"settings {_where(path)} must be an object")
    unknown, missing = sorted(set(block) - set(keys) - {"notes"}), sorted(set(keys) - set(block))
    if unknown or missing:
        raise ValueError(f"settings {_where(path)}: unknown keys {unknown}, missing keys {missing}")


def _lookup(value, path):
    for key in path:
        value = value[key]
    return value


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _hex64(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _summary(value):
    """Render a changed value briefly for a change list."""
    if isinstance(value, (list, dict)) and len(value) > 8:
        return f"{len(value)} entries"
    if isinstance(value, dict) and len(json.dumps(value)) > 120:
        return f"{len(value)} keys: {', '.join(map(str, value))}"[:120]
    text = json.dumps(value, sort_keys=True)
    return text if len(text) <= 120 else text[:117] + "..."


def _nested(before, after):
    """Say whether two values are compared member by member: objects sharing a key, or equal-length lists."""
    if isinstance(before, dict) and isinstance(after, dict):
        return bool(set(before) & set(after))
    return (isinstance(before, list) and isinstance(after, list) and len(before) == len(after)
            and all(isinstance(v, (dict, list)) for v in [*before, *after]))


def _changes(before, after, prefix=()):
    """Every dotted key whose value differs between two documents, ``notes`` keys ignored.

    Objects sharing a key and equal-length lists of objects are compared member by member; anything else (a
    table re-keyed wholesale, such as source pins under another checkout) is one change.
    """
    if isinstance(before, list):
        before, after = dict(enumerate(before)), dict(enumerate(after))
    out = []
    for key in [*before, *(k for k in after if k not in before)]:
        if key == "notes":
            continue
        path = ".".join(map(str, (*prefix, key)))
        if key not in after:
            out.append(f"{path}: removed")
        elif key not in before:
            out.append(f"{path}: added {_summary(after[key])}")
        elif _nested(before[key], after[key]):
            out += _changes(before[key], after[key], (*prefix, key))
        elif before[key] != after[key]:
            out.append(f"{path}: {_summary(after[key])} (recorded {_summary(before[key])})")
    return out


def _dump(obj):
    return json.dumps(obj, indent=2) + "\n"


@dataclass(frozen=True)
class _Cell:
    """One unit of a stage: what it fits, or which earlier cell it reuses."""

    id: str
    stage: str
    input_set: str
    loss: str
    family: str
    location: str
    encoder: str
    reuses: str = None
    after: str = None


class _Stage(ABC):
    """One stage of the plan: its cells (fit documents) and its post-hoc units (no fit)."""

    key = ""

    def settings(self, zoo):
        """Return this stage's settings block."""
        return zoo.settings["stages"][self.key]

    def open(self, zoo):
        """Say whether the stage has anything chosen to generate (Stage 1 always does)."""
        return True

    @abstractmethod
    def cells(self, zoo):
        """Return this stage's cells in manifest order."""

    def post_hoc(self, zoo):
        """Return this stage's scorer-side units (no document, no fit)."""
        return []

    def needs(self, cell):
        """Return the ids a cell's unit waits for."""
        return [cell.reuses or cell.after] if cell.reuses or cell.after else []


class _StageOne(_Stage):
    """Input sets by losses on the fixed encoder, family and location."""

    key = "1"

    def cells(self, zoo):
        s = self.settings(zoo)
        return [_Cell(f"s{self.key}-{i}-{loss}".lower(), self.key, i, loss, s["family"], s["location"],
                      s["encoder"]) for i in s["input_sets"] for loss in s["losses"]]


class _StageTwo(_Stage):
    """Every family by location for the chosen Stage 1 cells; the one equal to its base is reused."""

    key = "2"

    def open(self, zoo):
        return bool(self.settings(zoo)["cells"])

    def cells(self, zoo):
        s, first, out = self.settings(zoo), zoo.stage_one(), []
        for base_id in s["cells"]:
            if base_id not in first:
                raise ValueError(f"stage 2 cell {base_id}: not a Stage 1 cell")
            base = first[base_id]
            for family in s["families"]:
                for location in s["locations"]:
                    same = (family, location) == (base.family, base.location)
                    out.append(_Cell(f"s{self.key}-{base.input_set}-{base.loss}-{family}-{location}".lower(),
                                     self.key, base.input_set, base.loss, family, location, base.encoder,
                                     base.id if same else None, base.id))
        return out


class _StageThree(_Stage):
    """The sequence-encoder controls on one input set, the fl21 control and the fixed market-neutral pools."""

    key = "3"
    REFERENCE = "market-neutral"

    def open(self, zoo):
        s = self.settings(zoo)
        return s["loss"] is not None or s["pool_candidate"] is not None

    def cells(self, zoo):
        s, first = self.settings(zoo), zoo.stage_one()
        if s["control"] not in first:
            raise ValueError(f"stage 3 control {s['control']}: not a Stage 1 cell")
        control = first[s["control"]]
        out = [_Cell(f"s{self.key}-control", self.key, control.input_set, control.loss, control.family,
                     control.location, control.encoder, control.id)]
        if s["loss"] is not None:
            one = zoo.settings["stages"]["1"]
            out += [_Cell(f"s{self.key}-{s['input_set']}-{s['loss']}-{encoder}".lower(), self.key, s["input_set"],
                          s["loss"], one["family"], one["location"], encoder) for encoder in s["encoders"]]
        return out

    def post_hoc(self, zoo):
        s = self.settings(zoo)
        units = [{"id": f"s{self.key}-{self.REFERENCE}", "kind": "reference", "candidate": None,
                  "market_weight": None, "fit": NO_FIT, "needs": [],
                  "notes": "The market curve through the centre-neutral map, alone (plan Stage 3)."}]
        candidate = s["pool_candidate"]
        if candidate is not None:
            if candidate not in zoo.known_cells():
                raise ValueError(f"stage 3 pool_candidate {candidate}: not a generated cell")
            units += [{"id": f"s{self.key}-pool-{candidate}-{weight:g}", "kind": "pool", "candidate": candidate,
                       "market_weight": weight, "fit": NO_FIT, "needs": [candidate],
                       "notes": "Fixed ConvexCurve: the candidate (left) after its seed pool and centre-neutral "
                                "map, the market-neutral curve (right) at market_weight; nothing learned "
                                "(ADR-0335 R8b)."} for weight in s["market_weights"]]
        return units


_STAGES = (_StageOne(), _StageTwo(), _StageThree())


class VolatilityZoo:
    """Generate, check and plan the zoo's fit documents and stage manifests from one settings file.

    Parameters
    ----------
    settings : dict
        The settings document (schema in ``configs/volatility-correction-zoo/settings.json``); unknown keys
        refuse at every level.
    base : pathlib.Path
        The settings file's directory: relative settings paths resolve against it and generated files go in it.
    source : str
        The settings file's path, for reports.

    Raises
    ------
    ValueError
        A malformed settings document.

    Examples
    --------
    Regenerate the committed documents in memory and compare them with the files on disk::

        zoo = VolatilityZoo.from_file("configs/volatility-correction-zoo/settings.json")
        files = zoo.files()          # {file name: JSON object}
        code = zoo.check()           # 0, 3 (cells blocked) or 1
    """

    def __init__(self, settings, base, source=""):
        self.settings, self.base, self.source = copy.deepcopy(settings), Path(base), str(source)
        self._validate()
        self._cache = {}

    @classmethod
    def from_file(cls, path):
        """Return the zoo of one settings file.

        Parameters
        ----------
        path : str or pathlib.Path
            The settings JSON.

        Returns
        -------
        VolatilityZoo

        Raises
        ------
        ValueError
            An unreadable or malformed settings file.
        """
        path = Path(path)
        try:
            settings = json.loads(path.read_text())
        except (OSError, ValueError) as error:
            raise ValueError(f"settings {path} cannot be read: {error}") from None
        return cls(settings, path.resolve().parent, path)

    # -- settings ----------------------------------------------------------------------------------------------

    def _validate(self):
        """Refuse unknown or missing keys and malformed values before anything is read."""
        s = self.settings
        for path, keys in _SCHEMA.items():
            _exact(_lookup(s, path), path, keys)
        for path, keys in _ENTRIES.items():
            block = _lookup(s, path)
            if not isinstance(block, dict):
                raise ValueError(f"settings {_where(path)} must be an object")
            for name, entry in block.items():
                if name == "notes" or keys is None:
                    continue
                _exact(entry, (*path, name), keys)
        for name, spec in s["encoders"].items():
            if name != "notes" and spec["from"] is not None:
                _exact(spec["from"], ("encoders", name, "from"), _PIN)
        multiplier = s["local_multiplier"]
        if type(multiplier) not in (int, float) or not math.isfinite(multiplier) or multiplier <= 0:
            raise ValueError("settings local_multiplier must be a finite number above zero")
        if any(type(v) is not bool for k, v in s["locations"].items() if k != "notes"):
            raise ValueError("settings locations: each value is the document's training.fixed_location (a bool)")
        listed = s["listed_context"]
        if (listed["panel"] is None) != (listed["panel_sha256"] is None) or (
                listed["panel_sha256"] is not None and not _hex64(listed["panel_sha256"])):
            raise ValueError("settings listed_context: panel and panel_sha256 are set together (64 hex) or both null")
        if not _hex64(s["grid"]["value_hash"]):
            raise ValueError("settings grid.value_hash must be 64 lowercase hex digits")
        names = {"input set": s["input_sets"]["sets"], "loss": s["losses"], "family": s["families"],
                 "location": s["locations"], "encoder": s["encoders"]}
        one, two, three = (s["stages"][k] for k in ("1", "2", "3"))
        uses = [("input set", v) for v in [*one["input_sets"], three["input_set"], s["template"]["input_set"],
                                           s["input_sets"]["heads"]]]
        uses += [("loss", v) for v in [*one["losses"], s["template"]["loss"]] + [three["loss"]] * (three["loss"] is not None)]
        uses += [("family", v) for v in [one["family"], *two["families"]]]
        uses += [("location", v) for v in [one["location"], *two["locations"]]]
        uses += [("encoder", v) for v in [one["encoder"], *three["encoders"]]]
        for kind, value in uses:
            if value == "notes" or value not in names[kind]:
                raise ValueError(f"settings name an unknown {kind}: {value!r}")
        for weight in three["market_weights"]:
            if type(weight) not in (int, float) or not 0 < weight < 1:
                raise ValueError("settings stages.3.market_weights are numbers strictly between 0 and 1")

    def _path(self, value):
        return self.base / value

    def _pinned(self, pin, where):
        """Return a pinned file's bytes, refusing an unreadable file or a sha256 mismatch."""
        try:
            raw = self._path(pin["path"]).read_bytes()
        except OSError as error:
            raise ValueError(f"{where} cannot be read: {pin['path']} ({error.strerror})") from None
        if _sha(raw) != pin["sha256"]:
            raise ValueError(f"{where} sha256 mismatch: {pin['path']} is not the pinned file")
        return raw

    def _pinned_json(self, pin, where):
        key = ("json", where)
        if key not in self._cache:
            self._cache[key] = json.loads(self._pinned(pin, where))
        return copy.deepcopy(self._cache[key])

    # -- pinned facts ------------------------------------------------------------------------------------------

    def template(self):
        """Return the recorded template document after its pin and shape are checked."""
        t = self.settings["template"]
        doc = self._pinned_json(t, "template")
        if list(doc.get("arms", {})) != [t["arm"]]:
            raise ValueError(f"template: expected the one arm {t['arm']!r}")
        control = self.settings["losses"][t["loss"]]
        kinds = [term["kind"] for term in doc["training"]["losses"]]
        if kinds != [control["global"], *control["local"]] or len(control["local"]) != 1:
            raise ValueError(f"template: its loss terms {kinds} are not the control loss {t['loss']} "
                             "(one global and one local term)")
        return doc

    def removed_inputs(self):
        """Return the inputs no document may use: the removed list and the fill-gate failures."""
        p = self.settings["panel"]
        removed = self._pinned_json(p["inputs_removed"], "panel.inputs_removed")
        accepted = self._pinned_json(p["acceptance"], "panel.acceptance")
        if accepted.get("passes") is not True:
            raise ValueError("panel.acceptance: the panel has not passed its acceptance")
        names = {n for key, values in removed.items() if key != "notes" for n in values}
        return names | set(accepted["kept_inputs"]["failing_the_fill_gate"])

    def tickers(self):
        """Return the sorted authorized names, refusing a list whose hash is not the pinned one."""
        p = self.settings["panel"]
        names = sorted(self._pinned_json(p["symbols"], "panel.symbols"))
        if _sha(json.dumps(names, separators=(",", ":")).encode()) != p["tickers_sha256"]:
            raise ValueError("panel.symbols: the tickers do not hash to panel.tickers_sha256")
        return names

    def grid(self):
        """Return the published grid block, refusing one whose value hash is not the pinned one."""
        g = self.settings["grid"]
        try:
            block = json.loads(self._path(g["path"]).read_text())[g["block"]]
        except (OSError, ValueError, KeyError) as error:
            raise ValueError(f"grid: {g['path']} block {g['block']!r} cannot be read ({error})") from None
        if value_hash(block) != g["value_hash"]:
            raise ValueError(f"grid: the {g['block']!r} block of {g['path']} has value hash {value_hash(block)}, "
                             f"not the pinned {g['value_hash']}")
        return block

    def _fold_roles(self):
        """Check the fold file's folds by role against the settings' ``folds_by_role``."""
        f = self.settings["fold_table"]
        rows = [json.loads(line) for line in self._pinned(f, "fold_table").decode().splitlines() if line]
        found = {}
        for row in rows:
            found.setdefault(row["role"], []).append(row["fold"])
        if {role: sorted(folds) for role, folds in found.items()} != f["folds_by_role"]:
            raise ValueError(f"fold_table folds by role {found} are not the settings' folds_by_role")

    def _source_hashes(self):
        pins = self.settings["source_pins"]
        root, out = Path(pins["root"]), {}
        for relative in pins["files"]:
            try:
                out[str(root / relative)] = _sha((root / relative).read_bytes())
            except OSError as error:
                raise ValueError(f"source_pins: {root / relative} cannot be read ({error.strerror})") from None
        return out

    def _dependencies(self):
        try:
            return {name: importlib.metadata.version(name) for name in self.settings["dependencies"]}
        except importlib.metadata.PackageNotFoundError as error:
            raise ValueError(f"dependencies: {error} is not installed") from None

    def _provenance(self):
        p = self.settings["provenance"]
        for key in ("original_generator", "original_settings"):
            self._pinned(p[key], f"provenance.{key}")
        return {key: dict(p[key]) for key in ("original_generator", "original_settings")}

    def _candidate(self, encoder, template):
        """Return the encoder's candidate: the template's or the recorded one, with the settings' params."""
        spec = self.settings["encoders"][encoder]
        source = template if spec["from"] is None else self._pinned_json(spec["from"], f"encoders.{encoder}.from")
        if len(source["candidates"]) != 1:
            raise ValueError(f"encoders.{encoder}: the recorded document must hold exactly one candidate")
        candidate = copy.deepcopy(source["candidates"][0])
        for adapters in candidate["adapters"].values():
            for adapter in adapters:
                self._merge(adapter["params"], spec["params"])
        return candidate

    @staticmethod
    def _merge(target, overrides):
        for key, value in overrides.items():
            if isinstance(value, dict) and isinstance(target.get(key), dict):
                VolatilityZoo._merge(target[key], value)
            else:
                target[key] = copy.deepcopy(value)

    @staticmethod
    def _listed_terms():
        from dskit.pipeline.libs.cdf_experiment import CDFExperiment
        return CDFExperiment.LISTED_TERMS

    # -- input sets and losses ---------------------------------------------------------------------------------

    def input_sets(self):
        """Return every input set's columns, refusing duplicates, cycles and inputs no document may use.

        Returns
        -------
        dict
            Input set name to its ordered list of columns (the extended set's first).

        Raises
        ------
        ValueError
            A duplicated, removed, fill-gate-failing or non-panel input, or an unknown or cyclic ``extends``.
        """
        if "input_sets" in self._cache:
            return copy.deepcopy(self._cache["input_sets"])
        sets = {k: v for k, v in self.settings["input_sets"]["sets"].items() if k != "notes"}
        removed, columns = self.removed_inputs(), set(self.template()["study"]["features"])
        out = {}

        def resolve(name, seen):
            if name in out:
                return out[name]
            if name in seen or name not in sets:
                raise ValueError(f"input set {name}: unknown or cyclic extends")
            parent = sets[name]["extends"]
            cols = [*(resolve(parent, seen | {name}) if parent is not None else []), *sets[name]["columns"]]
            if len(set(cols)) != len(cols):
                raise ValueError(f"input set {name}: an input is listed twice")
            refused = sorted(set(cols) & removed)
            if refused:
                raise ValueError(f"input set {name}: removed or fill-gate-failing inputs {refused}")
            unknown = sorted(set(cols) - columns)
            if unknown:
                raise ValueError(f"input set {name}: inputs that are not panel columns {unknown}")
            out[name] = cols
            return cols

        for name in sets:
            resolve(name, set())
        self._cache["input_sets"] = out
        return copy.deepcopy(out)

    def _arm(self, input_set, encoder):
        """Return the arm keys of one input set laid out for one encoder (sequence first, then context)."""
        cols, sequence = self.input_sets()[input_set], self.settings["encoders"][encoder]["sequence"]
        missing = [c for c in sequence if c not in cols]
        if missing:
            raise ValueError(f"encoder {encoder} on input set {input_set}: sequence inputs not in the set {missing}")
        features = [*sequence, *(c for c in cols if c not in sequence)]
        return {"features": features, "sequence_indices": [[i] for i in range(len(sequence))],
                "context_indices": list(range(len(sequence), len(features))), "complete_columns": list(features)}

    def terms(self, loss):
        """Return one loss's terms with the ADR-0335 R2 weights.

        The global term takes the control loss's global weight in the template; every local term the
        control's local weight times ``local_multiplier``. The terms are checked by ``TorchCDF``'s own rule.

        Parameters
        ----------
        loss : str
            A loss name of the settings.

        Returns
        -------
        list of dict
            ``{"kind", "weight"}`` terms, global first.

        Raises
        ------
        ValueError
            Terms the composite loss refuses (for example no global term).
        """
        key = ("terms", loss)
        if key not in self._cache:
            recorded = {t["kind"]: t["weight"] for t in self.template()["training"]["losses"]}
            control = self.settings["losses"][self.settings["template"]["loss"]]
            spec = self.settings["losses"][loss]
            local = recorded[control["local"][0]] * self.settings["local_multiplier"]
            terms = [{"kind": spec["global"], "weight": recorded[control["global"]]},
                     *({"kind": kind, "weight": local} for kind in spec["local"])]
            from dskit.pipeline.libs.predictive_cdf import TorchCDF
            try:
                TorchCDF(encoder={"kind": "mlp"}, losses=terms, device="cpu")
            except ValueError as error:
                raise ValueError(f"loss {loss}: {error}") from None
            self._cache[key] = terms
        return copy.deepcopy(self._cache[key])

    def _binding(self, loss):
        """Return ``(context_sources, decision_context)`` of one loss: both None without a listed term."""
        spec, listed = self.settings["losses"][loss], self._listed_terms()
        if not set(spec["local"]) & set(listed):
            return None, None
        sources = {kind: "declared" if kind in listed else "fixed" for kind in spec["local"]}
        return sources, self.settings["listed_context"]["column"]

    # -- cells, documents, manifests ---------------------------------------------------------------------------

    def stage_one(self):
        """Return Stage 1's cells by id."""
        return {cell.id: cell for cell in _STAGES[0].cells(self)}

    def known_cells(self):
        """Return the ids of every cell of every open stage."""
        return {cell.id for stage in _STAGES if stage.open(self) for cell in stage.cells(self)}

    def _heads(self, input_set):
        return input_set == self.settings["input_sets"]["heads"]

    def _entry(self, cell, output=None, label=None):
        """Return a fit cell's manifest entry and its document (None when blocked)."""
        s = self.settings
        sources, field = self._binding(cell.loss)
        family = s["families"][cell.family]
        listed = s["listed_context"]
        panel = ({"path": listed["panel"], "sha256": listed["panel_sha256"]} if field
                 else {"path": s["panel"]["path"], "sha256": s["panel"]["sha256"]})
        blocked = [LISTED_UNBUILT] if field and listed["panel"] is None else []
        entry = {"id": cell.id, "stage": cell.stage, "kind": "fit", "input_set": cell.input_set,
                 "inputs": len(self.input_sets()[cell.input_set]), "loss": cell.loss, "terms": self.terms(cell.loss),
                 "local_multiplier": s["local_multiplier"], "encoder": cell.encoder, "family": cell.family,
                 "family_config": family["family"], "components": family["components"],
                 "location": cell.location, "fixed_location": s["locations"][cell.location],
                 "ticker_heads": self._heads(cell.input_set), "context_sources": sources,
                 "decision_context": field, "reference_population": {"eligible": s["reference_population"]["eligible"]},
                 "panel": None if blocked else panel, "status": BLOCKED if blocked else GENERATED,
                 "blocked_by": blocked, "reuses": None, "document": None, "document_identity": None,
                 "output": None, "changed": []}
        if blocked:
            return entry, None
        document = self._document(cell, entry, output)
        entry.update(document=s["files"]["document"].format(cell=cell.id), document_identity=value_hash(document),
                     output=document["output"], changed=_changes(self.template(), document))
        document["study"]["notes"] = self._notes(cell, entry, label)
        self.audit(document, entry)
        return entry, document

    def _document(self, cell, entry, output=None):
        """Return the template with one cell's overrides (notes are written by the caller)."""
        s, template = self.settings, self.template()
        d = copy.deepcopy(template)
        d["arms"][s["template"]["arm"]].update(self._arm(cell.input_set, cell.encoder))
        candidate = self._candidate(cell.encoder, template)
        candidate["name"] = cell.id
        d["candidates"] = [candidate]
        d["capacity"]["pooled"]["ticker_heads"] = entry["ticker_heads"]
        d["panel"], d["panel_sha256"] = entry["panel"]["path"], entry["panel"]["sha256"]
        d["output"] = output if output is not None else (
            f"{s['output_root']}/{s['files']['output'].format(stage=cell.stage, cell=cell.id)}")
        # Keep the template's own relation between the experiment's and the study's output directories.
        suffix = template["study"]["output"][len(template["output"]):]
        if template["study"]["output"] != template["output"] + suffix:
            raise ValueError("template: study.output does not extend output; the relation cannot be kept")
        study = d["study"]
        study["output"] = d["output"] + suffix
        folds = s["fold_table"]
        study["fold_table"] = {"path": folds["path"], "sha256": folds["sha256"],
                               "holdout_start": folds["holdout_start"], "cal_n": folds["cal_n"],
                               "roles": list(folds["roles"]), "notes": folds.get("notes", "")}
        study.pop("decision_context", None)
        if entry["decision_context"]:
            study["decision_context"] = entry["decision_context"]
        d["date_upper_exclusive"], d["end_upper_exclusive"] = s["date_upper_exclusive"], s["end_upper_exclusive"]
        d["tickers"] = self.tickers()
        d["tickers_sha256"] = s["panel"]["tickers_sha256"]
        d["source_hashes"], d["dependencies"] = self._source_hashes(), self._dependencies()
        d["reference_population"] = copy.deepcopy(entry["reference_population"])
        training = d["training"]
        training.update({k: copy.deepcopy(v) for k, v in s["training"].items() if k != "notes"})
        training["components"] = entry["components"]
        training.pop("family", None)
        if entry["family_config"] is not None:
            training["family"] = copy.deepcopy(entry["family_config"])
        training["fixed_location"] = entry["fixed_location"]
        training["losses"] = copy.deepcopy(entry["terms"])
        training.pop("context_sources", None)
        if entry["context_sources"]:
            training["context_sources"] = copy.deepcopy(entry["context_sources"])
        return d

    def _notes(self, cell, entry, label=None):
        recorded = self.template()["study"].get("notes", "")
        origin = label if label is not None else (
            f"GENERATED by {MODULE} from {Path(self.source).name or 'its settings'} beside this document; never "
            "hand-edit.")
        return (f"{self.settings['name']}, Stage {cell.stage} cell {cell.id} (input set {cell.input_set}, loss "
                f"{cell.loss}, {cell.family}, {cell.location} location, encoder {cell.encoder}): {origin} "
                f"Changed from the recorded "
                f"document {self.settings['template']['path']}: " + "; ".join(entry["changed"])
                + ". Recorded notes: " + recorded)

    def variant(self, cell_id, overrides, *, output, label):
        """Return one generated cell's manifest entry and document with setting overrides (nothing is written).

        A caller that tunes a cell (the Stage 5 tuner) names what to change by target, relative to the cell: a
        target's first segment is ``training``, ``local_multiplier``, ``encoder`` (the cell's encoder entry) or
        ``family`` (the cell's family entry), and the rest is the key path inside that settings block, which
        must already exist. The document is built by the same rules as every generated one, from a copy of the
        settings carrying the overrides (so the settings refusals apply), and passes :meth:`audit` against the
        returned entry.

        Parameters
        ----------
        cell_id : str
            A generated (not reused, not blocked) cell of an open stage.
        overrides : dict
            Target to value; :attr:`KEEP` keeps (and records) the cell's own value.
        output : str
            The document's output directory (its study output keeps the template's relation to it).
        label : str
            The sentence that replaces "GENERATED by ... beside this document" in ``study.notes``.

        Returns
        -------
        tuple of (dict, dict)
            The entry (with ``document`` None, for the caller to fill, and ``overrides``: target to
            ``{"value", "recorded"}``) and the document.

        Raises
        ------
        ValueError
            An unknown, reused or blocked cell, an unknown or absent target, or anything the settings, the
            generator or the audit refuse.
        """
        cells = {cell.id: cell for stage in _STAGES if stage.open(self) for cell in stage.cells(self)}
        if cell_id not in cells:
            raise ValueError(f"variant: unknown cell {cell_id!r}")
        cell = cells[cell_id]
        if cell.reuses:
            raise ValueError(f"variant: cell {cell_id} reuses {cell.reuses}; build the variant of that cell")
        settings, recorded = copy.deepcopy(self.settings), {}
        for target, value in overrides.items():
            head, *rest = target.split(".")
            if head not in self._TARGETS or (head != "local_multiplier") != bool(rest):
                raise ValueError(f"variant: target {target!r} must start with one of {sorted(self._TARGETS)} "
                                 "and name a key inside it (local_multiplier alone)")
            path = (*self._TARGETS[head](cell), *rest)
            parent = settings
            for key in path[:-1]:
                parent = parent.get(key) if isinstance(parent, dict) else None
            if not isinstance(parent, dict) or path[-1] not in parent:
                raise ValueError(f"variant: target {target!r} is absent from cell {cell_id}'s settings")
            recorded[target] = copy.deepcopy(parent[path[-1]])
            if value is not self.KEEP:
                parent[path[-1]] = copy.deepcopy(value)
        zoo = VolatilityZoo(settings, self.base, self.source)
        zoo._fold_roles()
        zoo._check_template_arm()
        entry, document = zoo._entry(cell, output=output, label=label)
        if document is None:
            raise ValueError(f"variant: cell {cell_id} is blocked: {entry['blocked_by']}")
        entry["document"] = None
        entry["overrides"] = {t: {"value": recorded[t] if v is self.KEEP else copy.deepcopy(v),
                                  "recorded": recorded[t]} for t, v in overrides.items()}
        return entry, document

    #: The override value that keeps a target's own value (recorded, unchanged).
    KEEP = object()
    #: A variant target's first segment and the settings path it starts from, for one cell.
    _TARGETS = {"training": lambda cell: ("training",), "local_multiplier": lambda cell: ("local_multiplier",),
                "encoder": lambda cell: ("encoders", cell.encoder), "family": lambda cell: ("families", cell.family)}

    def _reused(self, cell, entries):
        """Return the entry of a cell that reuses an earlier one: the earlier document, unchanged."""
        base = entries[cell.reuses]
        return {**copy.deepcopy(base), "id": cell.id, "stage": cell.stage, "kind": REUSE,
                "status": BLOCKED if base["status"] == BLOCKED else REUSE, "reuses": cell.reuses, "changed": []}

    def audit(self, document, entry):
        """Refuse a document that does not match its manifest entry or breaks a zoo rule.

        Parameters
        ----------
        document : dict
            A fit document.
        entry : dict
            Its stage-manifest cell.

        Raises
        ------
        ValueError
            The document's identity, losses, context binding, heads, reference population or inputs disagree
            with the entry or the rules (ADR-0335 R1, R2, R4).
        """
        name = entry["id"]
        pooled = document["capacity"]["pooled"]
        heads = self._heads(entry["input_set"])
        if "ticker_heads" not in pooled:
            raise ValueError(f"{name}: capacity.pooled.ticker_heads is absent; every zoo document states it")
        if pooled["ticker_heads"] is not heads or entry["ticker_heads"] is not heads:
            raise ValueError(f"{name}: ticker_heads must be {heads} for input set {entry['input_set']} "
                             f"(heads set {self.settings['input_sets']['heads']})")
        kinds = {t["kind"] for t in document["training"]["losses"]}
        field = document["study"].get("decision_context")
        listed = kinds & set(self._listed_terms())
        if listed and not field:
            raise ValueError(f"{name}: names {sorted(listed)} without study.decision_context")
        if field and not listed:
            raise ValueError(f"{name}: declares study.decision_context but names no listed term")
        if (document["training"].get("context_sources") != entry["context_sources"]
                or field != entry["decision_context"]):
            raise ValueError(f"{name}: context_sources or decision_context differ from the manifest")
        if document["training"]["losses"] != entry["terms"]:
            raise ValueError(f"{name}: loss terms differ from the manifest")
        if document.get("reference_population") != entry["reference_population"]:
            raise ValueError(f"{name}: reference_population differs from the manifest")
        arm = document["arms"][self.settings["template"]["arm"]]
        refused = sorted(set(arm["features"]) & self.removed_inputs())
        if refused or arm.get("complete_columns") != arm["features"] or len(arm["features"]) != entry["inputs"]:
            raise ValueError(f"{name}: inputs differ from the manifest or use refused inputs {refused}")
        if value_hash(document) != entry["document_identity"]:
            raise ValueError(f"{name}: document identity {value_hash(document)} is not the manifest's "
                             f"{entry['document_identity']}")

    def _check_template_arm(self):
        """Refuse settings whose control input set does not reproduce the recorded arm."""
        t, one = self.settings["template"], self.settings["stages"]["1"]
        recorded, built = self.template()["arms"][t["arm"]], self._arm(t["input_set"], one["encoder"])
        keys = ("features", "sequence_indices", "context_indices")
        if any(recorded[k] != built[k] for k in keys):
            raise ValueError(f"input set {t['input_set']} with encoder {one['encoder']} is not the template's arm")

    def _pins(self):
        s = self.settings
        listed = {k: v for k, v in s["listed_context"].items() if k != "notes"}
        folds = s["fold_table"]
        return {"generator": {"module": MODULE, "source_sha256": _sha(Path(__file__).read_bytes())},
                "settings_sha256": value_hash(s), **self._provenance(),
                "template": {"path": s["template"]["path"], "sha256": s["template"]["sha256"]},
                "panel": {"path": s["panel"]["path"], "sha256": s["panel"]["sha256"]},
                "tickers_sha256": s["panel"]["tickers_sha256"], "tickers": self.tickers(),
                "inputs_removed": dict(s["panel"]["inputs_removed"]), "acceptance": dict(s["panel"]["acceptance"]),
                "fold_table": {k: copy.deepcopy(folds[k]) for k in _SCHEMA[("fold_table",)]},
                "grid": {"source": s["grid"]["path"], "key": s["grid"]["block"], "block": self.grid(),
                         "value_hash": s["grid"]["value_hash"]},
                "listed_context": listed,
                "encoders": {k: v["from"] for k, v in s["encoders"].items() if k != "notes"}}

    def _build(self):
        """Return ``{file name: object}`` and the per-stage entries and post-hoc units."""
        if "build" in self._cache:
            return self._cache["build"]
        self._fold_roles()
        self._check_template_arm()
        pins, files, entries, stages = self._pins(), {}, {}, []
        for stage in _STAGES:
            if not stage.open(self):
                continue
            cells = []
            for cell in stage.cells(self):
                if cell.id in entries:
                    raise ValueError(f"cell {cell.id} is generated twice")
                if cell.reuses:
                    entry = self._reused(cell, entries)
                else:
                    entry, document = self._entry(cell)
                    if document is not None:
                        files[entry["document"]] = document
                entry["needs"] = stage.needs(cell)
                entries[cell.id] = entry
                cells.append(entry)
            post = stage.post_hoc(self)
            name = self.settings["files"]["manifest"].format(stage=stage.key)
            files[name] = {
                "notes": f"Stage {stage.key} manifest of {self.settings['name']}: GENERATED by {MODULE}; never "
                         "hand-edit. Every cell with its document and identity hash; a scorer checks each document "
                         "against its cell (VolatilityZoo.audit) and every pin below before scoring. Post-hoc units "
                         "are scorer-side and fit nothing.",
                "name": self.settings["name"], "stage": stage.key, "pins": pins,
                "seeds": list(self.settings["training"]["seeds"]),
                "local_multiplier": self.settings["local_multiplier"],
                "heads_input_set": self.settings["input_sets"]["heads"],
                "cells": cells, "post_hoc": post,
                "blocked": [c["id"] for c in cells if c["status"] == BLOCKED]}
            stages.append((stage, cells, post))
        self._cache["build"] = (files, stages)
        return self._cache["build"]

    def files(self):
        """Return every generated file of the open stages.

        Returns
        -------
        dict
            File name (beside the settings file) to its JSON object: fit documents and stage manifests.

        Raises
        ------
        ValueError
            Any refusal of the settings, a pin or a rule.
        """
        return copy.deepcopy(self._build()[0])

    def blocked(self):
        """Return ``[{id, blocked_by}]`` of every blocked cell."""
        return [{"id": c["id"], "blocked_by": c["blocked_by"]} for _, cells, _ in self._build()[1]
                for c in cells if c["status"] == BLOCKED]

    def write(self):
        """Write every generated file beside the settings file and return the blocked cells."""
        for name, obj in self.files().items():
            (self.base / name).write_text(_dump(obj))
        return self.blocked()

    def owns(self, name):
        """Say whether a file name beside the settings is this generator's to write (its ``files`` patterns).

        Other owners keep files in the same directory (score documents, run documents, tuner settings); only
        names matching the fit-document and stage-manifest patterns are compared, audited or reported as stray.

        Parameters
        ----------
        name : str
            A file name.

        Returns
        -------
        bool
        """
        patterns = [self.settings["files"]["document"].format(cell="*"),
                    self.settings["files"]["manifest"].format(stage="*")]
        return any(fnmatch.fnmatch(name, pattern) for pattern in patterns)

    def _generated_names(self):
        return sorted(p.name for p in self.base.iterdir() if self.owns(p.name))

    def _audit_disk(self, expected):
        """Audit every document on disk against the manifest on disk; return the problems."""
        problems, pattern = [], self.settings["files"]["manifest"].format(stage="*")
        for name in expected:
            path = self.base / name
            if not (fnmatch.fnmatch(name, pattern) and path.exists()):
                continue
            try:
                manifest = json.loads(path.read_text())
                for cell in manifest["cells"]:
                    if cell["status"] == GENERATED:
                        self.audit(json.loads((self.base / cell["document"]).read_text()), cell)
            except (OSError, ValueError, KeyError, TypeError) as error:
                problems.append(f"{name}: {error}")
        return problems

    def check(self):
        """Compare the files on disk with the generator, audit them, and print a report.

        Returns
        -------
        int
            0 when every file is the generator's and no cell is blocked; 3 when they are but cells are blocked
            (a precondition, not a failure); 1 when a file is not the generator's or fails its audit.
        """
        expected = {name: _dump(obj) for name, obj in self.files().items()}
        problems = []
        for name, text in expected.items():
            path = self.base / name
            if not path.exists() or path.read_text() != text:
                problems.append(f"{name}: not the generator's output")
        problems += [f"{name}: not generated by these settings" for name in self._generated_names()
                     if name not in expected]
        problems += self._audit_disk(expected)
        blocked = self.blocked()
        print(json.dumps({"settings": self.source, "problems": problems, "blocked": blocked}, indent=1))
        return 1 if problems else 3 if blocked else 0

    def plan(self):
        """Return every unit with its status and what it needs; nothing is written or launched."""
        units = []
        for stage, cells, post in self._build()[1]:
            units += [{"id": c["id"], "stage": stage.key, "kind": c["kind"], "status": c["status"],
                       "needs": c["needs"], "document": c["document"], "blocked_by": c["blocked_by"]}
                      for c in cells]
            units += [{"id": u["id"], "stage": stage.key, "kind": u["kind"], "status": NO_FIT,
                       "needs": u["needs"], "document": None, "blocked_by": []} for u in post]
        return {"settings": self.source, "units": units, "blocked": self.blocked()}


def main(argv=None):
    """Run ``write``, ``check`` or ``plan`` on one settings file.

    Parameters
    ----------
    argv : list of str, optional
        ``[verb, settings path]``; otherwise the process arguments.

    Returns
    -------
    int
        0 done; 3 done with blocked cells (check and plan); 1 a refusal, a difference or a usage error.
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 2 or argv[0] not in ("write", "check", "plan"):
        print(__doc__)
        return 1
    verb, path = argv
    try:
        zoo = VolatilityZoo.from_file(path)
        if verb == "write":
            print(json.dumps({"written": sorted(zoo.files()), "blocked": zoo.write()}, indent=1))
            return 0
        if verb == "check":
            return zoo.check()
        report = zoo.plan()
        print(json.dumps(report, indent=1))
        return 3 if report["blocked"] else 0
    except ValueError as error:
        print(f"refused: {error}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
