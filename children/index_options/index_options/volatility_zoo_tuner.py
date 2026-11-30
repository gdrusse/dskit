"""The Stage 5 tuner of the volatility-correction zoo: suggest a trial, record its outcome (ADR-0335; plan section 5).

One settings file (``configs/volatility-correction-zoo/tune-settings.json``) declares everything that can
change: the zoo cell being tuned and its pins (the stage manifest's document identity and the frozen comparison
roster's digest), the objective's direction and the evaluator key that holds it, the search space (each
dimension's kind, bounds, legal range and the zoo setting it targets), the proposer's rules, the trial budget,
the tuning, edge and confirmation seeds, the edge rule, the tuning root and its file patterns, the trial ids,
how a trial is found in the evaluator's output, and the commands a caller runs. Unknown keys refuse at every
level. This module holds mechanism only:

* the search itself is :mod:`dskit.pipeline.libs.gp_search` (a typed space, the Gaussian-process proposer and
  the locked state file): the untuned cell first, then seeded Sobol points, then expected improvement, none
  within the minimum distance of a done or running trial, running trials at the constant-liar value;
* a trial's fit document is :meth:`VolatilityZoo.variant` of the tuned cell with the trial's values and seeds,
  audited against the per-trial manifest entry written beside it (the zoo's rules are never restated here);
* outcomes come from the evaluator (:mod:`index_options.volatility_zoo_scores`): its P, every gate, its
  eligibility, the roster's rows and digest. A result on another roster refuses (ADR-0335 R7: the roster is
  frozen before the first suggestion); a trial the evaluator records as failed, for instance one that cannot
  forecast every roster row, is failed and never scored.

The surrogate learns from every scored trial; the winner is the best-P trial the evaluator marks ELIGIBLE (G1
to G5, A0005, A0007; Revision 3 "Stage 5 winner"), ties to the lower trial id, and none eligible stops for the
owner. ``edge`` then writes the plan's edge cells where the winner sits on a bound of a continuous or integer
dimension (categorical ends are reported), and ``confirm`` writes the winner and the untuned cell on fresh
seeds. The tuner computes no statistic: intervals are the evaluator's.

Nothing here fits, scores, launches or calls a storage or compute tool. The reads are the settings file, the
zoo's settings and manifest and the small files they pin, the recorded original tuner (hashed, never imported
or run), the state file and the evaluator's JSON outputs; the writes are the state file and the trial
documents under the tuning root, which must already exist (it is planned and registered by the caller).

CLI (from ``children/index_options``)::

    python -m index_options.volatility_zoo_tuner suggest SETTINGS              # propose and write one trial
    python -m index_options.volatility_zoo_tuner tell SETTINGS TRIAL GATES.json  # record the evaluator's result
    python -m index_options.volatility_zoo_tuner tell SETTINGS TRIAL --failed REASON
    python -m index_options.volatility_zoo_tuner report|winner|edge|confirm|check SETTINGS

Exit codes (the evaluator's): 0 done; 1 usage; 3 halted (the budget is spent, no eligible winner, or a failed
check); 5 refused.
"""

import copy
import json
import math
import sys
from pathlib import Path

from dskit.pipeline.base import value_hash
from dskit.pipeline.node import atomic_write, reject_unknown_params

from index_options.volatility_zoo_scores import EXIT_ERROR, EXIT_HALTED, EXIT_OK, EXIT_REFUSED

__all__ = ["TunerHalt", "TunerRefusal", "VolatilityZooTuner", "main"]

#: The module's import name, also under ``python -m``.
MODULE = __spec__.name if __spec__ is not None else __name__
SCHEMA = "volatility-zoo-tuner/v1"
STATE_SCHEMA = "volatility-zoo-tuner-state/v1"
TUNE, EDGE, CONFIRM = "tune", "edge", "confirm"
RUNNING, DONE, FAILED = "running", "done", "failed"
#: The batch name of the one evaluator run that scores both confirmation trials.
CONFIRM_BATCH = CONFIRM

_PIN = ("path", "sha256")
_SCHEMA = {
    (): ("schema", "name", "provenance", "candidate", "objective", "space", "proposer", "trials", "seeds", "edge",
         "root", "files", "ids", "result", "commands", "report"),
    ("provenance",): ("original_tuner", "original_follow_up", "changed"),
    ("provenance", "original_tuner"): _PIN,
    ("provenance", "original_follow_up"): _PIN,
    ("candidate",): ("zoo_settings", "manifest", "cell", "document_identity", "roster_digest"),
    ("objective",): ("direction", "record"),
    ("seeds",): ("target", TUNE, EDGE, CONFIRM),
    ("edge",): ("tolerance", "fraction", "points"),
    ("files",): ("state", "lock", "document", "cell", "output", "score_document", "result"),
    ("ids",): (TUNE, EDGE, CONFIRM),
    ("result",): ("candidate", "census"),
    ("commands",): ("steps",),
    ("report",): ("top",),
}
#: The space entry keys this module reads; the rest is the dimension spec of ``gp_search``.
_DIMENSION_KEYS = ("name", "target", "when")
#: The placeholders a file pattern or a command may use, and which patterns take a trial or a batch.
_PLACES = ("settings", "trial", "batch", "document", "output", "score_document", "result")
_BY_TRIAL, _BY_BATCH = ("document", "cell", "output"), ("score_document", "result")
#: The evaluator's candidate-record keys a scored trial must carry (besides the objective's own key).
_RECORD = ("eligible", "gates", "gates_pass", "skill_gate", "eligibility_gate", "se", "month_interval")
_PASS = "pass"


class TunerRefusal(ValueError):
    """A precondition the tuner refuses on: settings, pins, roster, state or a trial's status.

    Examples
    --------
    ::

        raise TunerRefusal("the comparison roster is not frozen: candidate.roster_digest is null")
    """


class TunerHalt(Exception):
    """A result that stops the caller: the budget is spent or no trial is eligible (stopped for the owner).

    Examples
    --------
    ::

        raise TunerHalt("no eligible trial: stopped for the owner")
    """


def _where(path):
    return ".".join(path) or "top level"


def _block(value, path, keys):
    """Refuse a settings block whose keys are not exactly ``keys`` (``notes`` is always allowed)."""
    if not isinstance(value, dict):
        raise TunerRefusal(f"settings {_where(path)} must be an object")
    problems = []
    reject_unknown_params(problems, value, (*keys, "notes"))
    missing = sorted(set(keys) - set(value))
    if problems or missing:
        raise TunerRefusal(f"settings {_where(path)}: {'; '.join(problems)} missing keys {missing}")


def _lookup(value, path):
    for key in path:
        value = value[key]
    return value


def _hex64(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _seed_list(value):
    return (isinstance(value, list) and value and all(type(v) is int and v >= 0 for v in value)
            and len(set(value)) == len(value))


def _dump(obj):
    return json.dumps(obj, indent=2) + "\n"


class VolatilityZooTuner:
    """Suggest and record the trials of one Stage 5 search from one settings file.

    Parameters
    ----------
    settings : dict
        The settings document (schema in ``configs/volatility-correction-zoo/tune-settings.json``).
    base : pathlib.Path
        The settings file's directory: relative zoo paths resolve against it.
    source : str
        The settings file's path, written into the printed commands and the state.

    Raises
    ------
    TunerRefusal
        A malformed settings document (unknown or missing keys, overlapping seeds, unknown placeholders).
    ValueError
        A malformed search space or proposer block (``gp_search``'s refusals).

    Examples
    --------
    Propose the next trial and print the commands to run it::

        tuner = VolatilityZooTuner.from_file("configs/volatility-correction-zoo/tune-settings.json")
        out = tuner.suggest()      # {"trial": "t000", "phase": "first", "params": {...}, "commands": [...]}
        tuner.tell("t000", "/path/to/scores/t000/gates.json")
    """

    def __init__(self, settings, base, source=""):
        self.settings, self.base, self.source = copy.deepcopy(settings), Path(base), str(source)
        self._validate()
        self._cache = {}

    @classmethod
    def from_file(cls, path):
        """Return the tuner of one settings file.

        Parameters
        ----------
        path : str or pathlib.Path

        Returns
        -------
        VolatilityZooTuner

        Raises
        ------
        TunerRefusal
            An unreadable or malformed settings file.
        """
        path = Path(path)
        try:
            settings = json.loads(path.read_text())
        except (OSError, ValueError) as error:
            raise TunerRefusal(f"settings {path} cannot be read: {error}") from None
        return cls(settings, path.resolve().parent, path.resolve())

    # -- settings ----------------------------------------------------------------------------------------------

    def _validate(self):
        """Refuse unknown or missing keys and malformed values before anything is read."""
        from dskit.pipeline.libs.gp_search import SearchSpace

        s = self.settings
        for path, keys in _SCHEMA.items():
            _block(_lookup(s, path), path, keys)
        if s["schema"] != SCHEMA:
            raise TunerRefusal(f"settings schema must be {SCHEMA!r}")
        c = s["candidate"]
        if not _hex64(c["document_identity"]) or not (c["roster_digest"] is None or _hex64(c["roster_digest"])):
            raise TunerRefusal("settings candidate: document_identity is 64 hex digits, roster_digest too or null")
        if not isinstance(s["space"], list) or not s["space"]:
            raise TunerRefusal("settings space must be a non-empty list of dimensions")
        for entry in s["space"]:
            if not isinstance(entry, dict) or any(k not in entry for k in _DIMENSION_KEYS):
                raise TunerRefusal(f"settings space: every dimension carries {list(_DIMENSION_KEYS)}")
            when = entry["when"]
            if when is not None:
                _block(when, ("space", entry["name"], "when"), ("path", "equals"))
        SearchSpace([self._spec(entry) for entry in s["space"]])
        targets = [e["target"] for e in s["space"]] + [s["seeds"]["target"]]
        if len(set(targets)) != len(targets):
            raise TunerRefusal(f"settings: dimension and seed targets must be distinct: {targets}")
        if "direction" in s["proposer"]:
            raise TunerRefusal("settings proposer.direction: the direction is objective.direction's alone")
        self.proposer()
        if type(s["trials"]) is not int or s["trials"] < 1:
            raise TunerRefusal("settings trials must be an integer >= 1")
        seeds = s["seeds"]
        if not all(_seed_list(seeds[k]) for k in (TUNE, EDGE, CONFIRM)):
            raise TunerRefusal("settings seeds: each list holds distinct integers >= 0")
        for a, b in ((TUNE, EDGE), (TUNE, CONFIRM), (EDGE, CONFIRM)):
            if set(seeds[a]) & set(seeds[b]):
                raise TunerRefusal(f"settings seeds: the {b} seeds must be fresh (none shared with {a})")
        e = s["edge"]
        if not (type(e["tolerance"]) in (int, float) and 0 <= e["tolerance"] < 0.5
                and type(e["fraction"]) in (int, float) and math.isfinite(e["fraction"]) and e["fraction"] > 0
                and type(e["points"]) is int and e["points"] >= 1):
            raise TunerRefusal("settings edge: tolerance in [0, 0.5), fraction above zero, points an integer >= 1")
        if not isinstance(s["root"], str) or not Path(s["root"]).is_absolute():
            raise TunerRefusal("settings root must be an absolute path")
        ids = s["ids"]
        try:
            made = [ids[k].format(index=i) for k in (TUNE, EDGE, CONFIRM) for i in (0, 1)]
        except (KeyError, IndexError, ValueError, AttributeError) as error:
            raise TunerRefusal(f"settings ids: {error}") from None
        if len(set(made)) != len(made):
            raise TunerRefusal("settings ids: every stage's ids must differ from every other's")
        dummy = {k: k for k in _PLACES}
        try:
            for k in (*_BY_TRIAL, *_BY_BATCH, "state", "lock"):
                s["files"][k].format(**dummy)
            s["result"]["candidate"].format(**dummy)
            for step in s["commands"]["steps"]:
                _block(step, ("commands", "steps"), ("step", "command"))
                step["command"].format(**dummy)
        except (KeyError, IndexError, ValueError, AttributeError, TypeError) as error:
            raise TunerRefusal(f"settings files, result or commands: unknown placeholder {error}") from None
        if type(s["report"]["top"]) is not int or s["report"]["top"] < 1:
            raise TunerRefusal("settings report.top must be an integer >= 1")
        if s["objective"]["direction"] not in ("maximize", "minimize") or not s["objective"]["record"]:
            raise TunerRefusal("settings objective: direction maximize or minimize, record a key name")

    @staticmethod
    def _spec(entry):
        return {k: v for k, v in entry.items() if k not in _DIMENSION_KEYS[1:]}

    def proposer(self):
        """Return the Gaussian-process proposer of these settings, in the objective's direction.

        Returns
        -------
        dskit.pipeline.libs.gp_search.GaussianProcessProposer
        """
        from dskit.pipeline.libs.gp_search import GaussianProcessProposer

        direction = self.settings["objective"]["direction"]
        return GaussianProcessProposer({**self.settings["proposer"], "direction": direction})

    def _sign(self):
        return self.proposer().sign

    # -- pins: the zoo cell and the original tuner --------------------------------------------------------------

    def _path(self, value):
        return self.base / value

    def zoo(self):
        """Return the zoo whose cell is tuned.

        Returns
        -------
        index_options.volatility_zoo.VolatilityZoo
        """
        from index_options.volatility_zoo import VolatilityZoo

        if "zoo" not in self._cache:
            self._cache["zoo"] = VolatilityZoo.from_file(self._path(self.settings["candidate"]["zoo_settings"]))
        return self._cache["zoo"]

    def cell(self):
        """Return the tuned cell's manifest entry after its pins are checked.

        Returns
        -------
        dict
            The stage manifest's entry of ``candidate.cell``.

        Raises
        ------
        TunerRefusal
            The manifest is unreadable, the cell is absent or not generated, its document identity is not the
            pinned one, or the live generator no longer reproduces it.
        """
        if "cell" in self._cache:
            return copy.deepcopy(self._cache["cell"])
        c = self.settings["candidate"]
        path = self._path(c["manifest"])
        try:
            manifest = json.loads(path.read_text())
        except (OSError, ValueError) as error:
            raise TunerRefusal(f"candidate.manifest {path} cannot be read: {error}") from None
        entry = next((x for x in manifest.get("cells", []) if x.get("id") == c["cell"]), None)
        if entry is None or entry.get("status") != "generated":
            raise TunerRefusal(f"candidate.cell {c['cell']} is not a generated cell of {path.name}")
        if entry["document_identity"] != c["document_identity"]:
            raise TunerRefusal(f"candidate.cell {c['cell']}: the manifest's document identity "
                               f"{entry['document_identity']} is not the pinned {c['document_identity']}")
        live = self.zoo().files().get(path.name, {}).get("cells", [])
        if next((x["document_identity"] for x in live if x["id"] == c["cell"]), None) != c["document_identity"]:
            raise TunerRefusal(f"candidate.cell {c['cell']}: the zoo generator no longer reproduces the pinned "
                               "document identity (its settings or pinned sources moved); regenerate and re-pin")
        self._cache["cell"] = entry
        return copy.deepcopy(entry)

    def _provenance(self):
        """Verify the recorded original tuner's hashes and return the provenance record."""
        import hashlib

        p = self.settings["provenance"]
        for key in ("original_tuner", "original_follow_up"):
            try:
                raw = Path(p[key]["path"]).read_bytes()
            except OSError as error:
                raise TunerRefusal(f"provenance.{key} cannot be read: {p[key]['path']} ({error.strerror})") from None
            if hashlib.sha256(raw).hexdigest() != p[key]["sha256"]:
                raise TunerRefusal(f"provenance.{key} sha256 mismatch: {p[key]['path']} is not the recorded file")
        return {"original_tuner": dict(p["original_tuner"]), "original_follow_up": dict(p["original_follow_up"]),
                "changed": list(p["changed"])}

    # -- the space ---------------------------------------------------------------------------------------------

    def space(self):
        """Return the active search space and each dimension's zoo target.

        A dimension with ``when`` is active only when the tuned cell's manifest entry holds ``when.equals`` at
        ``when.path`` (for example Student degrees for a Student head).

        Returns
        -------
        tuple of (dskit.pipeline.libs.gp_search.SearchSpace, dict)
        """
        from dskit.pipeline.libs.gp_search import SearchSpace

        entry, active = self.cell(), []
        for d in self.settings["space"]:
            when = d["when"]
            if when is not None:
                try:
                    if _lookup(entry, when["path"].split(".")) != when["equals"]:
                        continue
                except (KeyError, TypeError):
                    continue
            active.append(d)
        return SearchSpace([self._spec(d) for d in active]), {d["name"]: d["target"] for d in active}

    def _untuned(self):
        """Return the tuned cell's own values of the active dimensions (the first trial)."""
        from index_options.volatility_zoo import VolatilityZoo

        space, targets = self.space()
        entry, _ = self.zoo().variant(self.settings["candidate"]["cell"],
                                      {t: VolatilityZoo.KEEP for t in targets.values()},
                                      output=str(self._root()), label="probe")
        params = {name: entry["overrides"][t]["recorded"] for name, t in targets.items()}
        for d in space.dimensions:
            if not d.contains(params[d.name]):
                raise TunerRefusal(f"the untuned {d.name} {params[d.name]!r} is outside its search range")
        return params

    # -- files, documents, commands ----------------------------------------------------------------------------

    def _root(self):
        return Path(self.settings["root"])

    def _file(self, key, **values):
        return self._root() / self.settings["files"][key].format(**{**{k: k for k in _PLACES}, **values})

    def _store(self):
        from dskit.pipeline.libs.gp_search import LockedJsonState

        if not self._root().is_dir():
            raise TunerRefusal(f"the tuning root {self._root()} does not exist: plan, register and create it first")
        return LockedJsonState(self._file("state"), self._file("lock"))

    def commands(self, trial, batch):
        """Return the caller's commands for one trial, in order (printed, never run).

        Parameters
        ----------
        trial : str
            The trial id.
        batch : str
            The evaluator batch (the trial id, or the confirmation batch).

        Returns
        -------
        list of dict
            ``{"step", "command"}``.
        """
        values = {"settings": self.source, "trial": trial, "batch": batch,
                  "document": str(self._file("document", trial=trial)), "output": str(self._file("output", trial=trial)),
                  "score_document": str(self._file("score_document", batch=batch)),
                  "result": str(self._file("result", batch=batch))}
        return [{"step": s["step"], "command": s["command"].format(**values)}
                for s in self.settings["commands"]["steps"]]

    def write_trial(self, trial, stage, role, params, seeds):
        """Write one trial's fit document and manifest entry under the root; return its state record.

        Parameters
        ----------
        trial : str
            The trial id.
        stage : str
            ``tune``, ``edge`` or ``confirm``.
        role : str
            The proposer phase or the edge/confirmation role.
        params : dict
            One value per active dimension.
        seeds : list of int
            The trial's seeds.

        Returns
        -------
        dict
            The trial's record, status ``running``.

        Raises
        ------
        ValueError
            Anything the zoo's variant or its audit refuse.
        """
        _, targets = self.space()
        overrides = {targets[name]: value for name, value in params.items()}
        overrides[self.settings["seeds"]["target"]] = list(seeds)
        output = str(self._file("output", trial=trial))
        cell_id = self.settings["candidate"]["cell"]
        label = (f"{self.settings['name']}: Stage 5 {stage} trial {trial} ({role}) of cell {cell_id}, WRITTEN by "
                 f"{MODULE} under its tuning root; never hand-edit.")
        entry, document = self.zoo().variant(cell_id, overrides, output=output, label=label)
        doc_path, cell_path = self._file("document", trial=trial), self._file("cell", trial=trial)
        entry["document"] = str(doc_path)
        for path in (doc_path, cell_path):
            path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(str(doc_path), _dump(document).encode())
        atomic_write(str(cell_path), _dump({
            "notes": f"The manifest entry of {stage} trial {trial} of {self.settings['name']}, written by {MODULE}: "
                     "the trial's document is audited against it (VolatilityZoo.audit).",
            "tuner": self.settings["name"], "trial": trial, "stage": stage, "role": role, "cell": entry}).encode())
        return {"id": trial, "stage": stage, "role": role, "params": dict(params), "params_hash": value_hash(params),
                "seeds": list(seeds), "document": str(doc_path), "document_identity": entry["document_identity"],
                "cell_file": str(cell_path), "output": output, "status": RUNNING, "P": None, "gates": None,
                "eligible": None, "rows": None, "roster_digest": None, "reason": None, "evaluator": None}

    # -- state -------------------------------------------------------------------------------------------------

    def _new_state(self):
        c = self.settings["candidate"]
        self.cell()
        return {"schema": STATE_SCHEMA, "settings_hash": value_hash(self.settings), "settings": self.source,
                "name": self.settings["name"], "cell": {"id": c["cell"], "manifest": c["manifest"],
                                                        "document_identity": c["document_identity"]},
                "roster_digest": c["roster_digest"], "direction": self.settings["objective"]["direction"],
                "provenance": self._provenance(), "untuned": self._untuned(), "trials": []}

    def _checked(self, state):
        """Refuse a missing state, another schema, or a state made by different settings."""
        if state is None:
            raise TunerRefusal("no tuning state yet: run suggest first")
        if state.get("schema") != STATE_SCHEMA:
            raise TunerRefusal(f"the state's schema {state.get('schema')!r} is not {STATE_SCHEMA!r}")
        if state["settings_hash"] != value_hash(self.settings):
            raise TunerRefusal("the state was made by different settings (settings hash "
                               f"{state['settings_hash']}, now {value_hash(self.settings)}); use a new root")
        return state

    def _frozen(self):
        digest = self.settings["candidate"]["roster_digest"]
        if digest is None:
            raise TunerRefusal("the comparison roster is not frozen: candidate.roster_digest is null (ADR-0335 R7: "
                               "freeze it before the first suggestion)")
        return digest

    @staticmethod
    def _of(state, stage):
        return [t for t in state["trials"] if t["stage"] == stage]

    def history(self, state):
        """Return the tuning trials as the proposer reads them.

        Parameters
        ----------
        state : dict

        Returns
        -------
        list of dict
            ``{"params", "status", "value"}`` (value is P, None unless done) in trial order.
        """
        return [{"params": t["params"], "status": t["status"], "value": t["P"]} for t in self._of(state, TUNE)]

    def _assigned(self, state):
        return sum(t["status"] in (RUNNING, DONE) for t in self._of(state, TUNE))

    def _winner(self, state):
        eligible = [t for t in self._of(state, TUNE) if t["status"] == DONE and t["eligible"] is True]
        sign = self._sign()
        return min(eligible, key=lambda t: (-sign * t["P"], t["id"])) if eligible else None

    def _searched(self, state):
        """Refuse until the search is finished; return its winner, halting when none is eligible."""
        tune = self._of(state, TUNE)
        running = [t["id"] for t in tune if t["status"] == RUNNING]
        if running or self._assigned(state) < self.settings["trials"]:
            raise TunerRefusal(f"the search is not finished: {self._assigned(state)} of {self.settings['trials']} "
                               f"trials assigned, running {running}")
        winner = self._winner(state)
        if winner is None:
            raise TunerHalt(f"no eligible trial among {len(tune)}: stopped for the owner")
        return winner

    @staticmethod
    def _summary(t):
        return {k: t[k] for k in ("id", "stage", "role", "params", "status", "P", "eligible", "rows", "reason")}

    # -- verbs -------------------------------------------------------------------------------------------------

    def suggest(self):
        """Propose the next tuning trial, write its document and record it as running.

        Returns
        -------
        dict
            ``trial``, ``stage``, ``phase``, ``params``, ``document`` and the caller's ``commands``.

        Raises
        ------
        TunerRefusal
            No frozen roster, no root, a pin or settings mismatch.
        TunerHalt
            The budget of trials is assigned.
        """
        self._frozen()
        with self._store().locked() as held:
            state = self._checked(held.value if held.value is not None else self._new_state())
            if self._assigned(state) >= self.settings["trials"]:
                raise TunerHalt(f"the search's {self.settings['trials']} trials are assigned")
            space, _ = self.space()
            out = self.proposer().propose(space, self.history(state), state["untuned"])
            trial = self.settings["ids"][TUNE].format(index=len(self._of(state, TUNE)))
            record = self.write_trial(trial, TUNE, out["phase"], out["params"], self.settings["seeds"][TUNE])
            record["phase"] = out["phase"]
            state["trials"].append(record)
            held.value = state
        return {"trial": trial, "stage": TUNE, "phase": out["phase"], "params": out["params"],
                "document": record["document"], "commands": self.commands(trial, trial)}

    def _outcome(self, trial, result):
        """Return a trial's update from the evaluator's output (its gates.json and the census beside it)."""
        path = Path(result)
        try:
            gates = json.loads(path.read_text())
        except (OSError, ValueError) as error:
            raise TunerRefusal(f"result {path} cannot be read: {error}") from None
        if not isinstance(gates, dict) or "roster_digest" not in gates or "candidates" not in gates:
            raise TunerRefusal(f"result {path} is not the evaluator's gates.json (roster_digest, candidates)")
        frozen = self._frozen()
        if gates["roster_digest"] != frozen:
            raise TunerRefusal(f"result {path} is on roster {gates['roster_digest']}, not the frozen {frozen}")
        name = self.settings["result"]["candidate"].format(**{**{k: k for k in _PLACES}, "trial": trial})
        record = gates["candidates"].get(name)
        if not isinstance(record, dict):
            raise TunerRefusal(f"result {path} has no candidate {name!r}")
        base = {"roster_digest": frozen, "evaluator": {"result": str(path)}}
        if record.get("status") == FAILED:
            return {**base, "status": FAILED, "reason": f"evaluator: {record.get('reason')}"}
        key = self.settings["objective"]["record"]
        if record.get("status") != "scored" or any(k not in record for k in (key, *_RECORD)):
            raise TunerRefusal(f"result {path}: candidate {name!r} is neither failed nor a complete scored record")
        consistent = record["gates_pass"] and record["skill_gate"].get("status") == _PASS and (
            record["eligibility_gate"].get("status") == _PASS)
        if type(record["eligible"]) is not bool or record["eligible"] != bool(consistent):
            raise TunerRefusal(f"result {path}: candidate {name!r} eligibility {record['eligible']!r} contradicts its "
                               "gates and sign gates")
        value = record[key]
        if type(value) not in (int, float) or not math.isfinite(value):
            return {**base, "status": FAILED, "reason": f"evaluator: no finite {key}"}
        try:
            census = json.loads((path.parent / self.settings["result"]["census"]).read_text())
            rows = census["roster_rows"]
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise TunerRefusal(f"result {path}: its census cannot be read ({error})") from None
        base["evaluator"].update(se=record["se"], se_units=record.get("se_units"),
                                 month_interval=record["month_interval"])
        return {**base, "status": DONE, "P": float(value), "eligible": record["eligible"], "rows": rows,
                "reason": None, "gates": {k: record[k] for k in ("gates", "gates_pass", "skill_gate",
                                                                 "eligibility_gate")}}

    def tell(self, trial, result=None, failure=None):
        """Record one running trial's outcome: the evaluator's result, or a failure with its reason.

        Parameters
        ----------
        trial : str
            The trial id.
        result : str, optional
            The evaluator's gates.json for the trial's batch.
        failure : str, optional
            The reason a trial failed before evaluation (exactly one of ``result`` and ``failure``).

        Returns
        -------
        dict
            The trial's summary.

        Raises
        ------
        TunerRefusal
            Another roster, an inconsistent or incomplete record, a settings mismatch, or a trial that is not
            running.
        """
        if (result is None) == (failure is None):
            raise TunerRefusal("tell takes a result or a failure reason, not both")
        update = self._outcome(trial, result) if result is not None else {
            "status": FAILED, "reason": str(failure), "roster_digest": None}
        with self._store().locked() as held:
            state = self._checked(held.value)
            record = next((t for t in state["trials"] if t["id"] == trial), None)
            if record is None or record["status"] != RUNNING:
                raise TunerRefusal(f"trial {trial} is not a running trial "
                                   f"({'unknown' if record is None else record['status']})")
            record.update(update)
            held.value = state
        return self._summary(record)

    def winner(self):
        """Return the best eligible tuning trial.

        Returns
        -------
        dict

        Raises
        ------
        TunerHalt
            No trial is eligible: stopped for the owner.
        """
        state = self._checked(self._store().read())
        winner = self._winner(state)
        if winner is None:
            raise TunerHalt(f"no eligible trial among {len(self._of(state, TUNE))}: stopped for the owner")
        return {"winner": {**self._summary(winner), "gates": winner["gates"], "evaluator": winner["evaluator"]}}

    def _emit(self, state, stage, cells):
        """Write and record ``(role, params)`` cells of one stage; return their printed records."""
        if self._of(state, stage):
            raise TunerRefusal(f"the {stage} cells are already emitted")
        out = []
        for index, (role, params) in enumerate(cells):
            trial = self.settings["ids"][stage].format(index=index)
            record = self.write_trial(trial, stage, role, params, self.settings["seeds"][stage])
            record["phase"] = stage
            state["trials"].append(record)
            batch = CONFIRM_BATCH if stage == CONFIRM else trial
            out.append({"trial": trial, "role": role, "params": params, "document": record["document"],
                        "commands": self.commands(trial, batch)})
        return out

    def edge(self):
        """Write the edge cells where the winner sits on a bound; report categorical ends and illegal points.

        Returns
        -------
        dict
            ``winner``, ``cells`` (the winner on the edge seeds first, as ``base``, when any cell steps past a
            bound) and ``reported``.

        Raises
        ------
        TunerRefusal
            The search is not finished or the edge cells exist.
        TunerHalt
            No eligible winner.
        """
        e = self.settings["edge"]
        with self._store().locked() as held:
            state = self._checked(held.value)
            winner = self._searched(state)
            space, _ = self.space()
            cells, reported = [], []
            for d in space.dimensions:
                value = winner["params"][d.name]
                side = d.bound_side(value, e["tolerance"])
                if side is None:
                    continue
                if not d.extendable:
                    reported.append({"dimension": d.name, "side": side, "value": value,
                                     "reason": f"{d.KIND} end: reported, not extended"})
                    continue
                seen = {value}
                for k in range(1, e["points"] + 1):
                    past = d.past(side, e["fraction"] * k / e["points"])
                    if past is None:
                        reported.append({"dimension": d.name, "side": side, "value": value,
                                         "reason": f"step {k} lies outside the legal range {list(d.legal)}"})
                    elif past not in seen:
                        seen.add(past)
                        cells.append((f"{d.name}-{side}-{k}", {**winner["params"], d.name: past}))
            out = self._emit(state, EDGE, [("base", dict(winner["params"]))] + cells) if cells else []
            held.value = state
        return {"winner": winner["id"], "cells": out, "reported": reported}

    def confirm(self):
        """Write the winner and the untuned cell on the confirmation seeds.

        Returns
        -------
        dict
            ``winner`` and the two ``cells`` (roles ``winner`` and ``untuned``), scored by one evaluator run.

        Raises
        ------
        TunerRefusal
            The search is not finished or the confirmation cells exist.
        TunerHalt
            No eligible winner.
        """
        with self._store().locked() as held:
            state = self._checked(held.value)
            winner = self._searched(state)
            out = self._emit(state, CONFIRM, [("winner", dict(winner["params"])), ("untuned", dict(state["untuned"]))])
            held.value = state
        return {"winner": winner["id"], "same_params": winner["params"] == state["untuned"], "cells": out}

    def report(self):
        """Return the counts, the best tuning trials, the winner, the edge cells and the confirmation.

        Returns
        -------
        dict
        """
        state = self._checked(self._store().read())
        sign = self._sign()
        counts = {stage: {s: sum(t["status"] == s for t in self._of(state, stage)) for s in (DONE, FAILED, RUNNING)}
                  for stage in (TUNE, EDGE, CONFIRM)}
        done = sorted((t for t in self._of(state, TUNE) if t["status"] == DONE), key=lambda t: (-sign * t["P"], t["id"]))
        winner = self._winner(state)
        confirm = self._of(state, CONFIRM)
        by_role = {t["role"]: t for t in confirm}
        difference = None
        if {"winner", "untuned"} <= set(by_role) and all(by_role[r]["status"] == DONE for r in ("winner", "untuned")):
            difference = {"winner_minus_untuned": by_role["winner"]["P"] - by_role["untuned"]["P"], "interval": None,
                          "interval_reason": "the evaluator reports each trial's own interval against the market "
                                             "(below), not a paired winner-minus-untuned interval; the tuner "
                                             "computes no statistic"}
        return {"name": state["name"], "cell": state["cell"], "roster_digest": state["roster_digest"],
                "direction": state["direction"], "counts": counts,
                "best": [self._summary(t) for t in done[:self.settings["report"]["top"]]],
                "winner": None if winner is None else self._summary(winner),
                "edge": [self._summary(t) for t in self._of(state, EDGE)],
                "confirm": {"trials": [{**self._summary(t), "se": (t["evaluator"] or {}).get("se"),
                                        "month_interval": (t["evaluator"] or {}).get("month_interval")}
                                       for t in confirm], "difference": difference}}

    def check(self):
        """Compare the state with its documents, their manifest entries and the settings' pins.

        Returns
        -------
        dict
            ``problems`` (empty when everything agrees) and the trial count.
        """
        problems = []
        try:
            state = self._checked(self._store().read())
            self.cell()
        except TunerRefusal as error:
            return {"problems": [str(error)], "trials": 0}
        if state["roster_digest"] != self.settings["candidate"]["roster_digest"]:
            problems.append("the state's roster digest is not the settings'")
        target = self.settings["seeds"]["target"]
        for t in state["trials"]:
            try:
                document = json.loads(Path(t["document"]).read_text())
                entry = json.loads(Path(t["cell_file"]).read_text())["cell"]
                if value_hash(document) != t["document_identity"] or entry["document_identity"] != t["document_identity"]:
                    raise ValueError("document identity differs from the state")
                self.zoo().audit(document, entry)
                if value_hash(t["params"]) != t["params_hash"]:
                    raise ValueError("params hash differs")
                if entry["overrides"][target]["value"] != self.settings["seeds"][t["stage"]]:
                    raise ValueError(f"seeds are not the {t['stage']} seeds")
            except (OSError, ValueError, KeyError, TypeError) as error:
                problems.append(f"{t['id']}: {error}")
        return {"problems": problems, "trials": len(state["trials"])}


_USAGE = ("usage: python -m index_options.volatility_zoo_tuner suggest SETTINGS | tell SETTINGS TRIAL GATES.json | "
          "tell SETTINGS TRIAL --failed REASON | report SETTINGS | winner SETTINGS | edge SETTINGS | "
          "confirm SETTINGS | check SETTINGS")
_VERBS = ("suggest", "report", "winner", "edge", "confirm", "check")


def main(argv=None):
    """Run one verb and print its JSON report.

    Parameters
    ----------
    argv : list of str, optional
        A verb, the settings path and the verb's arguments; otherwise the process arguments.

    Returns
    -------
    int
        0 done; 1 usage; 3 halted (budget spent, no eligible winner, a failed check); 5 refused.
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    tell = len(argv) == 4 and argv[0] == "tell" or len(argv) == 5 and argv[0] == "tell" and argv[3] == "--failed"
    if not (tell or len(argv) == 2 and argv[0] in _VERBS):
        print(_USAGE, file=sys.stderr)
        return EXIT_ERROR
    try:
        tuner = VolatilityZooTuner.from_file(argv[1])
        if argv[0] == "tell":
            report = tuner.tell(argv[2], failure=argv[4]) if len(argv) == 5 else tuner.tell(argv[2], argv[3])
        else:
            report = getattr(tuner, argv[0])()
        print(_dump(report), end="")
        return EXIT_HALTED if argv[0] == "check" and report["problems"] else EXIT_OK
    except TunerHalt as halt:
        print(_dump({"status": "halted", "reason": str(halt)}), end="")
        return EXIT_HALTED
    except ValueError as error:
        print(_dump({"status": "refused", "reason": str(error)}), end="")
        return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())
