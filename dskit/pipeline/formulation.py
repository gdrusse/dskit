"""Check the declarations of one parameterized optimization model.

The grammar in ADR-0329 records symbols, dependencies and index scopes. Formula
text stays opaque so the same declaration can describe a linear or nonlinear
formulation without becoming an executable language.
"""

import argparse
from collections import deque
from copy import deepcopy
from decimal import Decimal
from fractions import Fraction
import math
import operator
import re
import sys

from .base import ConfigError, value_hash
from .document import _load_strict_json

__all__ = ["Algebra", "Declaration", "load_declaration", "validate_formulation"]

_VERSION = 1
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_MISSING = object()
_DECLARATION_FIELDS = {
    "sets": ("id", "indices", "definition"),
    "given": ("id", "axes", "domain", "units", "definition"),
    "decisions": ("id", "axes", "domain", "units", "lower", "upper", "definition"),
    "derived": ("id", "axes", "units", "expression"),
    "constraints": ("id", "forall", "lhs", "relation", "rhs", "definition"),
}
_ROOT_FIELDS = ("schema_version", "purpose", *_DECLARATION_FIELDS, "objective")
_REFERENCE_KINDS = {"sets", "given", "decisions", "derived"}
_DOMAINS = ("real", "integer", "binary")
_RELATIONS = ("<=", "=", ">=", "<", ">", "in")


def _parse_integer(token):
    """Convert an exact signed JSON integer without changing global limits."""
    return int(Decimal(token))


def _finite_number(value):
    """Check a JSON number without coercing an arbitrary-size integer to float."""
    return type(value) is int or (type(value) is float and math.isfinite(value))


class _Validator:
    """Collect shape and reference problems for one declaration.

    `_validate` is a template: the root, the registration of every id, then one hook
    per section in a fixed order. A later grammar version overrides hooks, never the
    template; `_ROOT` and `_VERSION` name its root keys and its version.
    """

    _SECTIONS = _DECLARATION_FIELDS
    _OPTIONAL = {}
    _ROOT = _ROOT_FIELDS
    _VERSION = _VERSION
    _DEFINED = ("sets", "given", "decisions", "constraints")

    def __init__(self):
        self.errors = []
        self.symbols = {}

    def _object(self, obj, path, fields, optional=()):
        """Report bad object type and missing or unknown fields."""
        if obj is _MISSING:
            return False
        if not isinstance(obj, dict):
            self.errors.append(f"{path}: expected an object")
            return False
        for field in fields:
            if field not in obj:
                self.errors.append(f"{path}.{field}: is required")
        for field in obj:
            if field not in fields and field not in optional:
                self.errors.append(f"{path}.{field}: unknown field")
        return True

    def _array(self, value, path, *, nonempty=False):
        """Return an array to inspect or an empty sequence after a type error."""
        if value is _MISSING:
            return ()
        if not isinstance(value, list):
            self.errors.append(f"{path}: expected an array")
            return ()
        if nonempty and not value:
            self.errors.append(f"{path}: expected at least one decision")
        return value

    def _text(self, value, path):
        """Require a nonblank string when present."""
        if value is not _MISSING and (not isinstance(value, str) or not value.strip()):
            self.errors.append(f"{path}: expected nonblank text")

    def _enum(self, value, path, choices):
        """Report values outside a declared vocabulary."""
        if value is not _MISSING and (not isinstance(value, str) or value not in choices):
            self.errors.append(f"{path}: expected one of {', '.join(choices)}")

    def _identifier(self, value, path):
        """Return a valid identifier, leaving missing-field errors to the object check."""
        if value is _MISSING:
            return None
        if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
            self.errors.append(f"{path}: expected an ASCII identifier")
            return None
        return value

    def _names(self, value, path):
        """Read distinct valid names with their element locations."""
        seen = set()
        for index, item in enumerate(self._array(value, path)):
            location = f"{path}[{index}]"
            name = self._identifier(item, location)
            if name is None:
                continue
            if name in seen:
                self.errors.append(f"{location}: duplicate identifier {name!r}")
                continue
            seen.add(name)
            yield name, location

    def _declare(self, name, path, kind):
        """Reserve a name once within the global namespace."""
        if name is None:
            return None
        if name in self.symbols:
            self.errors.append(f"{path}: duplicate declaration of {name!r}")
            return None
        self.symbols[name] = kind
        return name

    def _register(self, obj):
        """Read declaration shapes and index all IDs before checking references."""
        declarations = {}
        for section, fields in self._SECTIONS.items():
            path = f"$.{section}"
            declarations[section] = records = []
            entries = self._array(obj.get(section, _MISSING), path, nonempty=section == "decisions")
            for index, entry in enumerate(entries):
                location = f"{path}[{index}]"
                if not self._object(entry, location, fields, self._OPTIONAL.get(section, ())):
                    continue
                id_path = f"{location}.id"
                name = self._identifier(entry.get("id", _MISSING), id_path)
                name = self._declare(name, id_path, section)
                records.append((entry, location, name))
                if section == "sets":
                    aliases = self._names(entry.get("indices", _MISSING), f"{location}.indices")
                    for alias, alias_path in aliases:
                        self._declare(alias, alias_path, "indices")
        return declarations

    def _indices(self, value, path, outer=()):
        """Read declared index IDs and refuse locally bound names that shadow outer ones."""
        indices = set()
        for name, location in self._names(value, path):
            if self.symbols.get(name) != "indices":
                self.errors.append(f"{location}: unknown index ID {name!r}")
            elif name in outer:
                self.errors.append(f"{location}: local index {name!r} shadows an outer index")
            else:
                indices.add(name)
        return indices

    def _expression(self, obj, path, outer=()):
        """Check expression metadata and keep dependencies for the fixed-bound pass."""
        if not self._object(obj, path, ("text", "refs", "over")):
            return []
        self._text(obj.get("text", _MISSING), f"{path}.text")
        self._indices(obj.get("over", _MISSING), f"{path}.over", outer)
        dependencies = []
        for name, location in self._names(obj.get("refs", _MISSING), f"{path}.refs"):
            kind = self.symbols.get(name)
            if kind is None:
                self.errors.append(f"{location}: unknown reference {name!r}")
            elif kind not in _REFERENCE_KINDS:
                self.errors.append(f"{location}: reference to {name!r} is forbidden in an expression")
            else:
                dependencies.append((name, location))
        return dependencies

    def _bounds(self, entry, path, axes):
        """Check numeric, open and expression bounds and return dependencies."""
        lower = entry.get("lower", _MISSING)
        upper = entry.get("upper", _MISSING)
        dependencies = []
        for value, side in ((lower, "lower"), (upper, "upper")):
            location = f"{path}.{side}"
            if isinstance(value, dict):
                dependencies.extend(self._expression(value, location, axes))
            elif value is not _MISSING and value is not None and not _finite_number(value):
                self.errors.append(f"{location}: expected a finite number, null, or an expression")
        if _finite_number(lower) and _finite_number(upper) and lower > upper:
            self.errors.append(f"{path}.lower: must be no greater than {path}.upper")
        return dependencies

    def _derived_dependencies(self, definitions):
        """Find cyclic dependencies and propagate decision dependence through reverse edges."""
        dependents = {name: [] for name in definitions}
        remaining = dict.fromkeys(definitions, 0)
        dependent = set()
        for name, (_, refs) in definitions.items():
            for ref, _ in refs:
                if ref in definitions:
                    dependents[ref].append(name)
                    remaining[name] += 1
                elif self.symbols[ref] == "decisions":
                    dependent.add(name)

        # Peel definitions whose derived inputs have all been checked.
        ready = deque(name for name, count in remaining.items() if not count)
        while ready:
            for name in dependents[ready.popleft()]:
                remaining[name] -= 1
                if not remaining[name]:
                    ready.append(name)
        for name, count in remaining.items():
            if count:
                path, _ = definitions[name]
                self.errors.append(f"{path}.refs: derived dependency reaches a cycle")

        # Traverse independently so a decision dependency remains visible
        # even if it also passes through a malformed cyclic subgraph.
        ready = deque(dependent)
        while ready:
            for name in dependents[ready.popleft()]:
                if name not in dependent:
                    dependent.add(name)
                    ready.append(name)
        return dependent

    def _validate(self, obj):
        """Inspect the declaration in structural, scope and dependency passes (the template)."""
        if not self._check_root(obj):
            return
        declarations = self._register(obj)
        self._check_definitions(declarations)
        self._check_given(declarations["given"])
        self._check_sections(obj, declarations)
        bounds = self._check_decisions(declarations["decisions"])
        definitions = self._check_derived(declarations["derived"])
        self._check_objective(obj)
        self._check_constraints(declarations["constraints"])
        self._check_bound_dependencies(definitions, bounds)

    def _check_root(self, obj):
        """Check the root keys, the version and the purpose; False when there is nothing to walk."""
        if not self._object(obj, "$", self._ROOT):
            return False
        version = obj.get("schema_version", _MISSING)
        if version is not _MISSING and (type(version) is not int or version != self._VERSION):
            self.errors.append(f"$.schema_version: expected integer {self._VERSION}")
        self._text(obj.get("purpose", _MISSING), "$.purpose")
        return True

    def _check_definitions(self, declarations):
        """Require definition text on every entry of the sections that carry one."""
        for section in self._DEFINED:
            for entry, location, _ in declarations[section]:
                self._text(entry.get("definition", _MISSING), f"{location}.definition")

    def _check_given(self, entries):
        """Check the axes, domain and units of every given."""
        for entry, location, _ in entries:
            self._indices(entry.get("axes", _MISSING), f"{location}.axes")
            for field in ("domain", "units"):
                self._text(entry.get(field, _MISSING), f"{location}.{field}")

    def _check_sections(self, obj, declarations):
        """Check the sections a later version adds; version 1 has none."""

    def _check_decisions(self, entries):
        """Check every decision and return the (id, location) dependencies of its bounds."""
        bounds = []
        for entry, location, _ in entries:
            axes = self._indices(entry.get("axes", _MISSING), f"{location}.axes")
            self._enum(entry.get("domain", _MISSING), f"{location}.domain", _DOMAINS)
            self._text(entry.get("units", _MISSING), f"{location}.units")
            bounds.extend(self._bounds(entry, location, axes))
        return bounds

    def _check_derived(self, entries):
        """Check every derived entry and return ``{id: (path, dependencies)}``."""
        definitions = {}
        for entry, location, name in entries:
            axes = self._indices(entry.get("axes", _MISSING), f"{location}.axes")
            self._text(entry.get("units", _MISSING), f"{location}.units")
            path = f"{location}.expression"
            dependencies = self._expression(entry.get("expression", _MISSING), path, axes)
            if name is not None:
                definitions[name] = path, dependencies
        return definitions

    def _check_objective(self, obj):
        """Check the one objective of version 1."""
        objective = obj.get("objective", _MISSING)
        if self._object(objective, "$.objective", ("sense", "units", "expression", "definition")):
            self._objective_fields(objective, "$.objective")

    def _objective_fields(self, entry, path):
        """Check the sense, units, definition and expression of one objective."""
        self._enum(entry.get("sense", _MISSING), f"{path}.sense", ("min", "max"))
        self._text(entry.get("units", _MISSING), f"{path}.units")
        self._text(entry.get("definition", _MISSING), f"{path}.definition")
        self._expression(entry.get("expression", _MISSING), f"{path}.expression")

    def _check_constraints(self, entries):
        """Check the scope, relation and both sides of every constraint."""
        for entry, location, _ in entries:
            scope = self._indices(entry.get("forall", _MISSING), f"{location}.forall")
            self._enum(entry.get("relation", _MISSING), f"{location}.relation", _RELATIONS)
            for side in ("lhs", "rhs"):
                self._expression(entry.get(side, _MISSING), f"{location}.{side}", scope)

    def _check_bound_dependencies(self, definitions, bounds):
        """Refuse a bound that reaches a decision directly or through derived entries."""
        decision_dependent = self._derived_dependencies(definitions)
        for name, location in bounds:
            if self.symbols[name] == "decisions" or name in decision_dependent:
                self.errors.append(f"{location}: bound depends on a decision through {name!r}")



class Algebra:
    """The closed expression tree of version 2, and the one place that knows its nodes.

    A node is an object whose first key names its kind: ``num``, ``ref`` (``at``,
    ``when``), ``op`` (``args``), ``sum`` and ``count`` (``over``, ``where``), ``size``,
    ``cmp`` (``args``), ``and``, ``cases`` (``else``), ``call`` (``args``), ``union``,
    ``rows`` (``over``, ``where``) and ``outcome``. Nothing here evaluates a node.
    """

    SHAPES = {
        "num": ((), ()),
        "ref": ((), ("at", "when")),
        "op": (("args",), ()),
        "sum": (("over",), ("where",)),
        "count": (("over",), ("where",)),
        "size": ((), ()),
        "cmp": (("args",), ()),
        "and": ((), ()),
        "cases": (("else",), ()),
        "call": (("args",), ()),
        "union": ((), ()),
        "rows": (("over",), ("where",)),
        "outcome": ((), ()),
    }
    OPS = ("+", "-", "*", "/", "neg")
    COMPARISONS = ("<", "<=", "=", ">=", ">", "!=")
    FIXED_CALLS = ("ln", "exp", "sqrt", "max", "min", "sin", "Phi")

    @classmethod
    def kind(cls, node):
        """Return the node's kind, or None when it is not a node of this grammar."""
        if not isinstance(node, dict):
            return None
        for kind in cls.SHAPES:
            if kind in node:
                return kind
        return None

    @classmethod
    def children(cls, node):
        """Return the child nodes of one node, in reading order."""
        kind = cls.kind(node)
        if kind in ("op", "cmp", "call"):
            return list(node["args"])
        if kind in ("sum", "count", "rows"):
            return [node[kind]] + ([node["where"]] if "where" in node else [])
        if kind in ("and", "union"):
            return list(node[kind])
        if kind == "cases":
            return [branch[key] for branch in node["cases"] for key in ("when", "value")] + [node["else"]]
        return []

    @classmethod
    def dispatch(cls, node, handler):
        """Return ``handler.on_<kind>(node)`` for the node's kind: the one way a walk acts per kind.

        Raises
        ------
        ValueError
            The value is not a node of this grammar.
        """
        kind = cls.kind(node)
        if kind is None:
            raise ValueError(f"not an algebra node: {node!r}")
        return getattr(handler, "on_" + kind)(node)

    @classmethod
    def walk(cls, node):
        """Yield the node and every node below it, depth first."""
        yield node
        for child in cls.children(node):
            yield from cls.walk(child)

    @classmethod
    def refs(cls, expression):
        """Distinct ids an expression refers to, in first-use order (either grammar)."""
        found = []
        if isinstance(expression, dict) and "algebra" in expression:
            for node in cls.walk(expression["algebra"]):
                if cls.kind(node) == "ref" and node["ref"] not in found:
                    found.append(node["ref"])
        elif isinstance(expression, dict):
            found.extend(expression.get("refs", []))
        return found


_GIVEN_TYPES = ("float64", "int64", "string", "bool")
_FIELD_TYPES = ("int64", "float64", "string", "bool", "date", "list_float64")
_ROLES = ("data", "param")
_STATE_DOMAINS = ("real", "integer", "binary", "record")
_RETENTION = {
    "carried": (),
    "append_only": ("fields",),
    "versioned": ("version_by", "retire_when"),
    "keyed": ("key", "fields", "retire_when"),
}
_DISPOSITIONS = ("issued", "held", "dropped")
_OWNERS = ("python", "julia", "jump")
_TRIGGERS = ("every_cutoff", "at_settlement", "at_period_start", "at_solve")
_READ_AT = ("cut", "next")
_RANGE_FIELDS = ("min", "max", "min_open", "max_open")
#: The retire rules of revision 1 and the fields each one needs besides `rule`.
_RETIRE_RULES = {"settled": (), "no_pending_key": ("state", "axis")}
#: The one rule each retiring retention takes; carried and append-only states never retire.
_RETIRE_ON = {"keyed": "settled", "versioned": "no_pending_key"}
_SLACK_COMPARISONS = (">=", "<=")


class _ChainValidator(_Validator):
    """Check a version 2 declaration: version 1's hooks extended, plus the chain sections."""

    _SPELLING = ("tex", "ascii")
    _OPTIONAL = {
        "sets": ("size", "labels", *_SPELLING),
        "given": ("type", "role", "range", "column", *_SPELLING),
        "decisions": ("component", "report", *_SPELLING),
        "derived": ("definition", "range", *_SPELLING),
        "constraints": ("component", "record", *_SPELLING),
    }
    _ROOT = ("schema_version", "name", "purpose", *_DECLARATION_FIELDS, "objectives", "components",
             "counts", "clock", "state", "kernels", "boundary", "updates")
    _VERSION = 2

    def __init__(self):
        super().__init__()
        self.axes = {}
        self.sets = {}
        self.set_of = {}
        self.components = set()
        self.kernels = {}
        self.columns = {}
        self.params = {}
        self._given_entries = []
        self._periods = set()

    # --- shared small checks ------------------------------------------------------

    def _strict(self, obj, path, fields, optional=()):
        """Like `_object`, but false when a required field is missing, so callers can index it."""
        before = len(self.errors)
        ok = self._object(obj, path, fields, optional)
        return ok and not self._required_missing(before)

    def _required_missing(self, before):
        """Whether a missing required field was reported since error number `before`."""
        return any(" is required" in e for e in self.errors[before:])

    def _range(self, spec, path):
        """Check a ``{min, max, min_open, max_open}`` range of a given or a derived entry."""
        if not self._strict(spec, path, (), _RANGE_FIELDS):
            return
        for key in ("min", "max"):
            if key in spec and not _finite_number(spec[key]):
                self.errors.append(f"{path}.{key}: expected a finite number")
        for key in ("min_open", "max_open"):
            self._flag(spec.get(key, _MISSING), f"{path}.{key}")
        if _finite_number(spec.get("min")) and _finite_number(spec.get("max")) and spec["min"] > spec["max"]:
            self.errors.append(f"{path}.min: must be no greater than {path}.max")

    def _flag(self, value, path):
        if value is not _MISSING and type(value) is not bool:
            self.errors.append(f"{path}: expected true or false")

    def _declared(self, value, path, kinds, label):
        """Require a declared ID of one of `kinds`; return it or None."""
        name = self._identifier(value, path)
        if name is not None and self.symbols.get(name) not in kinds:
            self.errors.append(f"{path}: unknown {label} {name!r}")
            return None
        return name

    def _id_list(self, value, path, kinds, label):
        """Distinct declared IDs of `kinds`, in order."""
        found = []
        for name, location in self._names(value, path):
            if self.symbols.get(name) in kinds:
                found.append(name)
            else:
                self.errors.append(f"{location}: unknown {label} {name!r}")
        return found

    def _unique(self, entries, path, namespace=None):
        """Declare the ids of an object array once; return (entry, location, id) triples."""
        seen = {}
        triples = []
        for index, entry in enumerate(self._array(entries, path)):
            location = f"{path}[{index}]"
            name = self._identifier(entry.get("id", _MISSING), f"{location}.id") if isinstance(entry, dict) else None
            if name is not None:
                if name in seen:
                    self.errors.append(f"{location}.id: duplicate identifier {name!r}")
                    name = None
                else:
                    seen[name] = location
                    if namespace is not None:
                        self._declare(name, f"{location}.id", namespace)
            triples.append((entry, location, name))
        return triples

    # --- expressions --------------------------------------------------------------

    def _expression(self, obj, path, outer=(), context="program"):
        """Check an opaque `{text, refs, over}` or an `{algebra}` expression."""
        if isinstance(obj, dict) and "algebra" in obj:
            if self._strict(obj, path, ("algebra",)):
                return self._node(obj["algebra"], f"{path}.algebra", set(outer), context)
            return []
        return super()._expression(obj, path, outer)

    def _node(self, node, path, scope, context):
        """Walk one algebra node; return the (id, location) references it makes."""
        kind = Algebra.kind(node)
        if kind is None:
            self.errors.append(f"{path}: expected an algebra node")
            return []
        required, optional = Algebra.SHAPES[kind]
        if not self._strict(node, path, (kind, *required), optional):
            return []
        deps = []
        local = set(scope)
        if kind in ("sum", "count", "rows"):
            for name in self._id_list(node.get("over"), f"{path}.over", ("indices",), "index ID"):
                if name in scope:
                    self.errors.append(f"{path}.over: local index {name!r} shadows an outer index")
                local.add(name)
        if kind == "num":
            if not _finite_number(node["num"]):
                self.errors.append(f"{path}.num: expected a finite number")
        elif kind == "ref":
            deps.extend(self._reference(node, path, scope, context))
        elif kind == "size":
            self._declared(node["size"], f"{path}.size", ("sets",), "set")
        elif kind == "op":
            self._enum(node["op"], f"{path}.op", Algebra.OPS)
            self._arity(node, path, 1 if node["op"] == "neg" else 2)
        elif kind == "cmp":
            self._enum(node["cmp"], f"{path}.cmp", Algebra.COMPARISONS)
            self._arity(node, path, 2)
        elif kind == "call":
            name = node["call"]
            if name not in Algebra.FIXED_CALLS and self.symbols.get(name) != "kernels":
                self.errors.append(f"{path}.call: unknown call {name!r}")
            if not isinstance(node["args"], list):
                self.errors.append(f"{path}.args: expected an array")
        elif kind == "outcome":
            if context != "guard":
                self.errors.append(f"{path}: outcome is allowed only in a guard")
            self._identifier(node["outcome"], f"{path}.outcome")
        elif kind == "cases":
            for index, branch in enumerate(node["cases"] if isinstance(node["cases"], list) else []):
                if self._strict(branch, f"{path}.cases[{index}]", ("when", "value")):
                    deps.extend(self._node(branch["when"], f"{path}.cases[{index}].when", scope, context))
                    deps.extend(self._node(branch["value"], f"{path}.cases[{index}].value", scope, context))
            deps.extend(self._node(node["else"], f"{path}.else", scope, context))
        if kind in ("op", "cmp", "call"):
            for index, child in enumerate(node["args"] if isinstance(node["args"], list) else []):
                deps.extend(self._node(child, f"{path}.args[{index}]", scope, context))
        elif kind in ("sum", "count", "rows"):
            deps.extend(self._node(node[kind], f"{path}.{kind}", local, context))
            if "where" in node:
                deps.extend(self._node(node["where"], f"{path}.where", local, context))
        elif kind in ("and", "union"):
            for index, child in enumerate(node[kind] if isinstance(node[kind], list) else []):
                deps.extend(self._node(child, f"{path}.{kind}[{index}]", scope, context))
        return deps

    def _arity(self, node, path, count):
        args = node["args"]
        if isinstance(args, list) and len(args) != count:
            self.errors.append(f"{path}.args: expected {count} argument{'s' if count != 1 else ''}")

    def _reference(self, node, path, scope, context):
        """Check one `ref` node: its kind, its `at` against the axes and its `when`."""
        name = node["ref"]
        kind = self.symbols.get(name)
        if kind == "indices":
            if name not in scope or len(node) > 1:
                self.errors.append(f"{path}.ref: index {name!r} is not in scope")
            return []
        allowed = {"update": ("given", "derived", "state"), "guard": ("given",)}.get(
            context, ("given", "decisions", "derived"))
        if kind not in allowed:
            self.errors.append(f"{path}.ref: reference to {name!r} is not allowed here")
            return []
        at = node.get("at", [])
        axes = self.axes.get(name, [])
        if not isinstance(at, list):
            self.errors.append(f"{path}.at: expected an array")
        else:
            if len(at) != len(axes):
                self.errors.append(f"{path}.at: expected {len(axes)} indices for {name!r}, got {len(at)}")
            for index, item in enumerate(at):
                if item not in scope:
                    self.errors.append(f"{path}.at[{index}]: index {item!r} is not in scope")
        when = node.get("when")
        if kind == "state" and when not in _READ_AT:
            self.errors.append(f"{path}.when: a state reference needs when = cut or next")
        elif kind != "state" and "when" in node:
            self.errors.append(f"{path}.when: only a state reference has when")
        return [(name, path)]

    # --- the hooks of the version 1 template ---------------------------------------
    # Each runs its version 1 part through `super()` and adds the version 2 checks. Every
    # section is `_guarded`: a structure too malformed to walk adds one error, never removes one.

    def _check_root(self, obj):
        """Version 1's root checks and the name; a missing root key stops the walk."""
        before = len(self.errors)
        if not super()._check_root(obj):
            return False
        self._identifier(obj.get("name", _MISSING), "$.name")
        return not self._required_missing(before)

    def _register(self, obj):
        """Version 1's registration, and the axes of every given, decision and derived id."""
        declarations = self._guarded("$", super()._register, obj, default={k: [] for k in self._SECTIONS})
        for section in ("given", "decisions", "derived"):
            for entry, _, name in declarations[section]:
                if name is not None:
                    self.axes[name] = list(entry["axes"]) if isinstance(entry.get("axes"), list) else []
        return declarations

    def _check_given(self, entries):
        self._guarded("$.given", self._givens, entries)

    def _check_sections(self, obj, declarations):
        """Check the chain sections in dependency order: what a later section refers to comes first."""
        self._guarded("$.sets", self._sets, declarations["sets"])
        self._guarded("$.components", self._components, obj.get("components", _MISSING))
        self._guarded("$.kernels", self._kernels, obj.get("kernels", _MISSING))
        states = self._guarded("$.state", self._states, obj.get("state", _MISSING), default={})
        self._guarded("$.given", self._columns, states)
        boundary = self._guarded("$.boundary", self._boundary, obj.get("boundary", _MISSING), default={})
        self._periods = self._guarded("$.clock", self._clock, obj.get("clock", _MISSING), default=set())
        self._guarded("$.counts", self._counts, obj.get("counts", _MISSING))
        self._guarded("$.updates", self._updates, obj.get("updates", _MISSING), states, boundary)

    def _check_decisions(self, entries):
        return self._guarded("$.decisions", self._decisions, entries, default=[])

    def _check_derived(self, entries):
        return self._guarded("$.derived", self._derived, entries, default={})

    def _check_objective(self, obj):
        objectives = self._guarded("$.objectives", self._objectives, obj.get("objectives", _MISSING), default={})
        self._guarded("$.objectives", self._guards, obj, objectives)

    def _check_constraints(self, entries):
        self._guarded("$.constraints", self._constraints, entries)

    def _check_bound_dependencies(self, definitions, bounds):
        self._guarded("$.derived", super()._check_bound_dependencies, definitions, bounds)

    def _guarded(self, path, check, *args, default=None):
        """Run one section check; a structure too malformed to walk becomes one located error."""
        try:
            return check(*args)
        except (AttributeError, IndexError, KeyError, TypeError, ValueError) as exc:
            self.errors.append(f"{path}: malformed structure ({type(exc).__name__}: {exc})")
            return default

    # --- the sections ---------------------------------------------------------------

    def _sets(self, entries):
        for entry, location, name in entries:
            self.sets[name] = entry
            for index in entry.get("indices", []) if isinstance(entry.get("indices"), list) else []:
                self.set_of[index] = name
            size = entry.get("size", None)
            if "size" in entry:
                valid = (type(size) is int and size >= 0) or size is None or (
                    isinstance(size, dict) and list(size) == ["at_most"]
                    and type(size["at_most"]) is int and size["at_most"] >= 0)
                if not valid:
                    self.errors.append(f"{location}.size: expected an integer >= 0, an at_most object or null")
            self._spelling(entry, location)
        for entry, location, name in entries:
            indices = entry.get("indices", [])
            label = entry.get("labels", _MISSING)
            if label is not _MISSING:
                given = self._declared(label, f"{location}.labels", ("given",), "given")
                spec = next((g for g, _, n in self._given_entries if n == given), None)
                if spec is not None and (spec.get("type") != "string" or spec.get("axes") != indices[:1]
                                         or len(indices) != 1):
                    self.errors.append(f"{location}.labels: {given!r} must be a string given over this set's index")

    def _spelling(self, entry, location):
        for key in self._SPELLING:
            if key in entry:
                self._text(entry[key], f"{location}.{key}")

    def _givens(self, entries):
        self._given_entries = entries
        super()._check_given(entries)
        for entry, location, name in entries:
            self._spelling(entry, location)
            if "type" in entry:
                self._enum(entry["type"], f"{location}.type", _GIVEN_TYPES)
            if "role" in entry:
                self._enum(entry["role"], f"{location}.role", _ROLES)
            if entry.get("role") == "param" and (entry.get("axes") != [] or entry.get("type") not in ("float64", "int64")):
                self.errors.append(f"{location}.role: a param is a scalar float64 or int64 given")
            if "range" in entry:
                self._range(entry["range"], f"{location}.range")

    def _columns(self, states):
        """Check every given's `column` against the declared states.

        A column is a data given over one index that names one field of the rows an append-only
        state gains at the cutoff. One set indexes the rows of one state.
        """
        owners = {}
        for entry, location, name in self._given_entries:
            if "column" not in entry:
                continue
            path, spec = f"{location}.column", entry["column"]
            axes = entry.get("axes")
            if entry.get("role", "data") != "data" or not isinstance(axes, list) or len(axes) != 1:
                self.errors.append(f"{path}: a column is a data given over one index")
                continue
            if not self._strict(spec, path, ("state", "field")):
                continue
            record = states.get(spec["state"])
            if record is None or record.get("retention") != "append_only":
                self.errors.append(f"{path}.state: {spec['state']!r} is not an append_only state")
                continue
            field = next((f for f in record["fields"] if isinstance(f, dict) and f.get("id") == spec["field"]), None)
            if field is None:
                self.errors.append(f"{path}.field: {spec['field']!r} is not a field of {spec['state']!r}")
                continue
            if "type" in entry and field.get("type") != entry["type"]:
                self.errors.append(f"{path}.field: {spec['field']!r} is {field.get('type')}, the given is {entry['type']}")
            set_id = self.set_of.get(axes[0])
            if owners.setdefault(set_id, spec["state"]) != spec["state"]:
                self.errors.append(f"{path}.state: set {set_id!r} already indexes the rows of {owners[set_id]!r}")
            if name:
                self.columns[name] = spec["state"]

    def _components(self, value):
        for entry, location, name in self._unique(value, "$.components"):
            if self._strict(entry, location, ("id", "definition")):
                self._text(entry.get("definition", _MISSING), f"{location}.definition")
                if name:
                    self.components.add(name)

    def _kernels(self, value):
        for entry, location, name in self._unique(value, "$.kernels", "kernels"):
            if self._strict(entry, location, ("id", "language", "ref", "definition")):
                self._enum(entry["language"], f"{location}.language", ("python", "julia"))
                self._text(entry["ref"], f"{location}.ref")
                self._text(entry["definition"], f"{location}.definition")
                if name:
                    self.kernels[name] = entry

    def _decisions(self, entries):
        bounds = super()._check_decisions(entries)
        for entry, location, _ in entries:
            self._spelling(entry, location)
            if "component" in entry:
                self._component_ref(entry["component"], f"{location}.component")
            self._flag(entry.get("report", _MISSING), f"{location}.report")
        return bounds

    def _component_ref(self, value, path):
        if value not in self.components:
            self.errors.append(f"{path}: unknown component {value!r}")

    def _derived(self, entries):
        definitions = super()._check_derived(entries)
        for entry, location, _ in entries:
            self._spelling(entry, location)
            self._text(entry.get("definition", _MISSING), f"{location}.definition")
            if "range" in entry:
                self._range(entry["range"], f"{location}.range")
        return definitions

    def _constraints(self, entries):
        super()._check_constraints(entries)
        for entry, location, _ in entries:
            self._spelling(entry, location)
            if "component" in entry:
                self._component_ref(entry["component"], f"{location}.component")
            self._flag(entry.get("record", _MISSING), f"{location}.record")

    def _objectives(self, value):
        found = {}
        for entry, location, name in self._unique(value, "$.objectives"):
            if not self._strict(entry, location, ("id", "sense", "units", "expression", "definition", "components"),
                                ("guards",)):
                continue
            self._objective_fields(entry, location)
            for index, item in enumerate(self._array(entry["components"], f"{location}.components")):
                self._component_ref(item, f"{location}.components[{index}]")
            if name:
                found[name] = entry
        if not found and isinstance(value, list) and not value:
            self.errors.append("$.objectives: expected at least one objective")
        return found

    def _counts(self, value):
        for entry, location, _ in self._unique(value, "$.counts"):
            if self._strict(entry, location, ("id", "value", "bound", "definition")):
                self._enum(entry["bound"], f"{location}.bound", ("exact", "at_most"))
                self._text(entry["definition"], f"{location}.definition")
                self._node(entry["value"], f"{location}.value", set(), "program")
                for node in Algebra.walk(entry["value"]) if Algebra.kind(entry["value"]) else []:
                    kind = Algebra.kind(node)
                    if kind not in (None, "num", "size", "op") or (kind == "op" and node.get("op") == "/"):
                        self.errors.append(f"{location}.value: a count uses only num, size and op (+ - * neg)")
                        break

    def _clock(self, value):
        periods = set()
        if self._strict(value, "$.clock", ("cutoff", "next", "periods", "solve", "definition")):
            for key in ("cutoff", "next", "definition"):
                self._text(value[key], f"$.clock.{key}")
            if self._strict(value["solve"], "$.clock.solve", ("definition",)):
                self._text(value["solve"]["definition"], "$.clock.solve.definition")
            for entry, location, name in self._unique(value["periods"], "$.clock.periods"):
                if self._strict(entry, location, ("id", "definition")) and name:
                    periods.add(name)
        return periods

    def _fields(self, value, path, *, values_allowed=False):
        """Check a `[{id, type}]` field list; return the ids and types."""
        found = {}
        for entry, location, name in self._unique(value, path):
            optional = ("definition", "values") if values_allowed else ()
            if self._strict(entry, location, ("id", "type"), optional):
                self._enum(entry["type"], f"{location}.type", _FIELD_TYPES)
                if name:
                    found[name] = entry
        return found

    def _states(self, value):
        states = {}
        keyed = {}
        for entry, location, name in self._unique(value, "$.state", "state"):
            if not isinstance(entry, dict):
                continue
            retention = entry.get("retention", _MISSING)
            extra = _RETENTION.get(retention, ()) if isinstance(retention, str) else ()
            base = ("id", "axes", "domain", "units", "init", "retention", "definition")
            if not self._strict(entry, location, (*base, *extra), self._SPELLING):
                continue
            self._enum(retention, f"{location}.retention", tuple(_RETENTION))
            self._enum(entry["domain"], f"{location}.domain", _STATE_DOMAINS)
            self._text(entry["units"], f"{location}.units")
            self._text(entry["definition"], f"{location}.definition")
            self._spelling(entry, location)
            axes = self._id_list(entry["axes"], f"{location}.axes", ("indices",), "index ID")
            if name:
                self.axes[name] = axes
                states[name] = entry
            if "fields" in extra:
                self._fields(entry["fields"], f"{location}.fields")
            if "version_by" in extra:
                self._declared(entry["version_by"], f"{location}.version_by", ("sets",), "set")
            if "retire_when" in extra:
                self._retire(entry, f"{location}.retire_when", keyed)
            if "key" in extra:
                keys = self._id_list(entry["key"], f"{location}.key", ("indices",), "index ID")
                if keys and not set(keys) <= set(axes):
                    self.errors.append(f"{location}.key: every key index must be one of the state's axes")
                if name:
                    keyed[name] = keys
        return states

    def _retire(self, entry, path, keyed):
        """Check a retire rule: an object of the closed vocabulary, the one rule its retention takes.

        `keyed` holds the keyed states declared earlier, with their key indices.
        """
        spec = entry["retire_when"]
        if not isinstance(spec, dict):
            self.errors.append(f"{path}: expected an object with a rule ({', '.join(_RETIRE_RULES)})")
            return
        rule = spec.get("rule", _MISSING)
        if rule is _MISSING:
            self.errors.append(f"{path}.rule: is required")
        self._enum(rule, f"{path}.rule", tuple(_RETIRE_RULES))
        if not isinstance(rule, str) or rule not in _RETIRE_RULES:
            return
        expected = _RETIRE_ON[entry["retention"]]
        if rule != expected:
            self.errors.append(f"{path}.rule: a {entry['retention']} state retires by {expected!r}")
        elif self._strict(spec, path, ("rule", *_RETIRE_RULES[rule])):
            getattr(self, f"_retire_{rule}")(spec, path, entry, keyed)

    def _retire_settled(self, spec, path, entry, keyed):
        """Accept the rule: a row retired after the cutoff that settled its key needs nothing more."""

    def _retire_no_pending_key(self, spec, path, entry, keyed):
        """Check that the keyed state comes earlier and the axis is one of its keys, over the versioned set."""
        state, axis = spec["state"], spec["axis"]
        if state not in keyed:
            self.errors.append(f"{path}.state: {state!r} is not a keyed state declared earlier in state")
        elif axis not in keyed[state]:
            self.errors.append(f"{path}.axis: {axis!r} is not a key index of {state!r}")
        elif self.set_of.get(axis) != entry["version_by"]:
            self.errors.append(f"{path}.axis: the set of {axis!r} is {self.set_of.get(axis)!r}, "
                               f"not {entry['version_by']!r}, this state's version_by")

    def _boundary(self, value):
        found = {}
        for entry, location, name in self._unique(value, "$.boundary", "boundary"):
            fields = ("id", "writer", "keys", "date_fields", "bounded_date_fields", "fields", "definition")
            if not self._strict(entry, location, fields):
                continue
            self._enum(entry["writer"], f"{location}.writer", ("python",))
            self._text(entry["definition"], f"{location}.definition")
            ids = self._fields(entry["fields"], f"{location}.fields", values_allowed=True)
            for key in ("keys", "date_fields", "bounded_date_fields"):
                for index, item in enumerate(self._array(entry[key], f"{location}.{key}")):
                    if item not in ids:
                        self.errors.append(f"{location}.{key}[{index}]: {item!r} is not a field of this file")
            for key in ("date_fields",):
                for index, item in enumerate(entry[key] if isinstance(entry[key], list) else []):
                    if item in ids and ids[item]["type"] != "date":
                        self.errors.append(f"{location}.{key}[{index}]: {item!r} is not a date field")
            for index, item in enumerate(entry["bounded_date_fields"] if isinstance(entry["bounded_date_fields"], list) else []):
                if item in ids and item not in entry["date_fields"]:
                    self.errors.append(f"{location}.bounded_date_fields[{index}]: {item!r} is not a date field")
            for field_index, field in enumerate(entry["fields"] if isinstance(entry["fields"], list) else []):
                if isinstance(field, dict) and "values" in field:
                    self._values(field, f"{location}.fields[{field_index}]")
                elif isinstance(field, dict) and "definition" not in field:
                    self.errors.append(f"{location}.fields[{field_index}].definition: is required")
            if name:
                found[name] = entry
        return found

    def _values(self, field, path):
        issued = 0
        if field.get("type") != "string":
            self.errors.append(f"{path}.values: only a string field declares values")
        if "definition" not in field:
            self.errors.append(f"{path}.definition: is required")
        for entry, location, _ in self._unique(field["values"], f"{path}.values"):
            if self._strict(entry, location, ("id", "disposition", "definition")):
                self._enum(entry["disposition"], f"{location}.disposition", _DISPOSITIONS)
                issued += entry["disposition"] == "issued"
        if issued != 1:
            self.errors.append(f"{path}.values: expected exactly one issued value, found {issued}")

    def _updates(self, value, states, boundary):
        steps = self._unique(value, "$.updates")
        writers = {}
        order = {}
        names = set(states) | set(boundary)
        for position, (entry, location, name) in enumerate(steps):
            if not isinstance(entry, dict):
                continue
            fields = ("id", "label", "stage", "owner", "trigger", "forall", "reads", "writes", "assign",
                      "implementation", "definition", "tex")
            if not self._strict(entry, location, fields):
                continue
            order[name] = position
            self._text(entry["label"], f"{location}.label")
            self._text(entry["stage"], f"{location}.stage")
            self._text(entry["definition"], f"{location}.definition")
            self._enum(entry["owner"], f"{location}.owner", _OWNERS)
            self._trigger(entry["trigger"], f"{location}.trigger")
            self._indices(entry["forall"], f"{location}.forall")
            if self._strict(entry["tex"], f"{location}.tex", ("lead", "after")):
                self._text(entry["tex"]["lead"], f"{location}.tex.lead")
                if not isinstance(entry["tex"]["after"], str):
                    self.errors.append(f"{location}.tex.after: expected text")
            self._implementation(entry, location)
            for index, item in enumerate(self._array(entry["writes"], f"{location}.writes")):
                if item not in names:
                    self.errors.append(f"{location}.writes[{index}]: unknown state or boundary {item!r}")
                elif item in states:
                    writers.setdefault(item, []).append(position)
            for index, read in enumerate(self._array(entry["reads"], f"{location}.reads")):
                if self._strict(read, f"{location}.reads[{index}]", ("id", "at")):
                    if read["id"] not in names:
                        self.errors.append(f"{location}.reads[{index}].id: unknown state or boundary {read['id']!r}")
                    self._enum(read["at"], f"{location}.reads[{index}].at", _READ_AT)
        for name, positions in writers.items():
            if len(positions) > 1:
                self.errors.append(f"$.updates: state {name!r} has two writers")
        self._order_rules(steps, states, boundary, writers)
        for entry, location, name in steps:
            if isinstance(entry, dict) and name in order:
                self._assigns(entry, location, states)
                self._column_order(entry, location, order[name], writers)

    def _column_order(self, entry, location, position, writers):
        """Refuse a column of a record used by a step that comes before the record's writer."""
        for index, assign in enumerate(entry["assign"] if isinstance(entry["assign"], list) else []):
            value = assign.get("value") if isinstance(assign, dict) else None
            for node in Algebra.walk(value) if Algebra.kind(value) else []:
                record = self.columns.get(node["ref"]) if Algebra.kind(node) == "ref" else None
                if record in writers and position < writers[record][0]:
                    self.errors.append(f"{location}.assign[{index}].value: column {node['ref']!r} of {record!r} "
                                       f"is used before the step that writes {record!r}")
                    break

    def _trigger(self, value, path):
        if not self._strict(value, path, ("on",), ("period",)):
            return
        self._enum(value["on"], f"{path}.on", _TRIGGERS)
        if value["on"] == "at_period_start":
            if value.get("period") not in self._periods:
                self.errors.append(f"{path}.period: expected a declared clock period")
        elif "period" in value:
            self.errors.append(f"{path}.period: only at_period_start has a period")

    def _implementation(self, entry, location):
        if self._strict(entry["implementation"], f"{location}.implementation", ("ref",)):
            ref = entry["implementation"]["ref"]
            kernel = self.kernels.get(ref)
            if kernel is None:
                self.errors.append(f"{location}.implementation.ref: unknown kernel {ref!r}")
            elif (kernel["language"] == "python") != (entry["owner"] == "python"):
                self.errors.append(f"{location}.implementation.ref: kernel {ref!r} is {kernel['language']}, "
                                   f"the step is owned by {entry['owner']}")

    def _order_rules(self, steps, states, boundary, writers):
        julia_written = {s for s, positions in writers.items()
                         if any(steps[p][0].get("owner") != "python" for p in positions)}
        seen_other = False
        for position, (entry, location, _) in enumerate(steps):
            if not isinstance(entry, dict) or not isinstance(entry.get("owner"), str):
                continue
            if entry["owner"] == "python":
                if seen_other:
                    self.errors.append(f"{location}.owner: Python steps come first")
                for index, item in enumerate(entry.get("writes", []) if isinstance(entry.get("writes"), list) else []):
                    if item not in boundary:
                        self.errors.append(f"{location}.writes[{index}]: a python step writes only boundary files")
                for index, read in enumerate(entry.get("reads", []) if isinstance(entry.get("reads"), list) else []):
                    if isinstance(read, dict) and read.get("id") in julia_written:
                        self.errors.append(f"{location}.reads[{index}]: a python step reads no state written by Julia")
            else:
                seen_other = True
                for index, item in enumerate(entry.get("writes", []) if isinstance(entry.get("writes"), list) else []):
                    if item in boundary:
                        self.errors.append(f"{location}.writes[{index}]: a {entry['owner']} step never writes a boundary file")
            for index, read in enumerate(entry.get("reads", []) if isinstance(entry.get("reads"), list) else []):
                if not isinstance(read, dict) or read.get("id") not in writers or len(writers[read["id"]]) != 1:
                    continue
                writer = writers[read["id"]][0]
                if read.get("at") == "next" and position <= writer:
                    self.errors.append(f"{location}.reads[{index}]: {read['id']!r} is read at next but its writer comes later")
                if read.get("at") == "cut" and position > writer:
                    self.errors.append(f"{location}.reads[{index}]: {read['id']!r} is read at cut but its writer comes earlier")

    def _assigns(self, entry, location, states):
        scope = {i for i in entry["forall"] if isinstance(i, str)}
        reads = {(r.get("id"), r.get("at")) for r in entry["reads"] if isinstance(r, dict)}
        for index, assign in enumerate(self._array(entry["assign"], f"{location}.assign")):
            path = f"{location}.assign[{index}]"
            if not self._strict(assign, path, ("target", "value"), ("check",)):
                continue
            target = assign["target"]
            if self._strict(target, f"{path}.target", ("ref",), ("at",)):
                name = target["ref"]
                # A column is written through the record whose rows it fills.
                if self.columns.get(name, name) not in entry["writes"]:
                    self.errors.append(f"{path}.target: assign target {name!r} is not in writes")
                if name not in states and name not in self.columns:
                    self.errors.append(f"{path}.target.ref: {name!r} is not a state symbol or a column "
                                       f"of a written record")
                elif len(target.get("at", [])) != len(self.axes[name]):
                    self.errors.append(f"{path}.target.at: expected {len(self.axes[name])} indices for {name!r}")
                for item in target.get("at", []):
                    if item not in scope:
                        self.errors.append(f"{path}.target.at: index {item!r} is not in the step's forall")
            self._node(assign["value"], f"{path}.value", scope, "update")
            for node in Algebra.walk(assign["value"]) if Algebra.kind(assign["value"]) else []:
                if Algebra.kind(node) == "ref" and node["ref"] in states and (node["ref"], node.get("when")) not in reads:
                    self.errors.append(f"{path}.value: the step reads {node['ref']!r} at {node.get('when')} "
                                       f"but its reads do not say so")
            if "check" in assign:
                self._enum(assign["check"], f"{path}.check", ("elementwise",))
                if assign["check"] == "elementwise":
                    self._elementwise(assign["value"], f"{path}.value")

    def _elementwise(self, value, path):
        for node in Algebra.walk(value) if Algebra.kind(value) else []:
            kind = Algebra.kind(node)
            if kind in ("cases", "union", "rows", "outcome") or (
                    kind == "call" and node.get("call") not in Algebra.FIXED_CALLS):
                label = node.get("call", kind)
                self.errors.append(f"{path}: check elementwise cannot use {label!r}")

    # --- guards and params --------------------------------------------------------------

    def _guards(self, obj, objectives):
        sections = {}
        for objective_id, entry in objectives.items():
            params = _program_params(obj, entry)
            for index, guard in enumerate(entry.get("guards", [])):
                path = f"$.objectives[{self._objective_position(obj, objective_id)}].guards[{index}]"
                if not self._strict(guard, path, ("id", "check", "definition"), ("slack",)):
                    continue
                self._text(guard["definition"], f"{path}.definition")
                check = guard["check"]
                if Algebra.kind(check) != "cmp":
                    self.errors.append(f"{path}.check: expected a cmp node")
                if "slack" in guard:
                    self._slack(guard["slack"], check, f"{path}.slack")
                self._node(check, f"{path}.check", set(), "guard")
                for node in Algebra.walk(check) if Algebra.kind(check) else []:
                    if Algebra.kind(node) == "ref" and node["ref"] not in params:
                        self.errors.append(f"{path}.check: reference {node['ref']!r} is not a param of "
                                           f"objective {objective_id!r}")
            sections[objective_id] = params
        self.params = sections

    def _slack(self, slack, check, path):
        """Check a guard's relative slack: a finite number >= 0 on a >= or <= comparison."""
        if not (_finite_number(slack) and slack >= 0):
            self.errors.append(f"{path}: expected a finite number >= 0")
        if not isinstance(check, dict) or check.get("cmp") not in _SLACK_COMPARISONS:
            self.errors.append(f"{path}: a guard with slack compares with {' or '.join(_SLACK_COMPARISONS)}")

    @staticmethod
    def _objective_position(obj, objective_id):
        return [o.get("id") for o in obj["objectives"]].index(objective_id)


def _program_params(obj, objective):
    """Return the givens with role param that one objective's rows reference, in declaration order."""
    members = {None, *objective.get("components", [])}
    reached = []

    def take(expression):
        for ref in Algebra.refs(expression):
            if ref not in reached:
                reached.append(ref)

    take(objective["expression"])
    for decision in obj["decisions"]:
        if decision.get("component") in members:
            take(decision.get("lower")) if isinstance(decision.get("lower"), dict) else None
            take(decision.get("upper")) if isinstance(decision.get("upper"), dict) else None
    for row in obj["constraints"]:
        if row.get("component") in members:
            take(row["lhs"])
            take(row["rhs"])
    derived = {d["id"]: d for d in obj["derived"]}
    for ref in list(reached):
        if ref in derived:
            take(derived[ref]["expression"])
        # derived reached through derived are appended to `reached`, which the loop sees
    index = 0
    while index < len(reached):
        if reached[index] in derived:
            take(derived[reached[index]]["expression"])
        index += 1
    return tuple(g["id"] for g in obj["given"] if g.get("role") == "param" and g["id"] in reached)


_VALIDATORS = {1: _Validator, 2: _ChainValidator}

_COUNT_OPS = {"+": operator.add, "-": operator.sub, "*": operator.mul, "neg": operator.neg}


class _CountValue:
    """Evaluate a validated count tree (num, size and op only) exactly, through `Algebra.dispatch`.

    `bounded` turns true when a set of size ``{"at_most": n}`` was read at its bound.
    """

    def __init__(self, name, sizes):
        self.name, self.sizes, self.bounded = name, sizes, False

    def on_num(self, node):
        return Fraction(node["num"])

    def on_size(self, node):
        value = self.sizes[node["size"]]
        if value is None:
            raise ValueError(f"count {self.name!r}: set {node['size']!r} has no size")
        if isinstance(value, dict):
            self.bounded = True
            return Fraction(value["at_most"])
        return Fraction(value)

    def on_op(self, node):
        return _COUNT_OPS[node["op"]](*(Algebra.dispatch(arg, self) for arg in node["args"]))


class Declaration:
    """A validated version 2 declaration: read-only lookups over its sections."""

    def __init__(self, obj):
        self._obj = deepcopy(obj)
        self.hash = value_hash(self._obj)

    @property
    def name(self):
        """The declaration's name."""
        return self._obj["name"]

    def _section(self, key):
        return deepcopy(self._obj[key])

    sets = property(lambda self: self._section("sets"))
    given = property(lambda self: self._section("given"))
    decisions = property(lambda self: self._section("decisions"))
    derived = property(lambda self: self._section("derived"))
    objectives = property(lambda self: self._section("objectives"))
    constraints = property(lambda self: self._section("constraints"))
    components = property(lambda self: self._section("components"))
    counts = property(lambda self: self._section("counts"))
    clock = property(lambda self: self._section("clock"))
    state = property(lambda self: self._section("state"))
    kernels = property(lambda self: self._section("kernels"))
    boundary = property(lambda self: self._section("boundary"))
    updates = property(lambda self: self._section("updates"))

    @property
    def purpose(self):
        """The declaration's purpose text."""
        return self._obj["purpose"]

    def symbol(self, name):
        """Return the declaration entry of one symbol (set, given, decision, derived or state)."""
        for key in ("sets", "given", "decisions", "derived", "state", "constraints"):
            for entry in self._obj[key]:
                if entry["id"] == name:
                    return deepcopy(entry)
        raise KeyError(name)

    def sizes(self):
        """Return declared size per set: an integer, ``{"at_most": n}`` or None."""
        return {entry["id"]: deepcopy(entry.get("size")) for entry in self._obj["sets"]}

    def limits(self):
        """Return ``{set id: n}`` for every set whose size is ``{"at_most": n}``."""
        return {set_id: size["at_most"] for set_id, size in self.sizes().items() if isinstance(size, dict)}

    def count(self, name, sizes=None):
        """Evaluate one declared count: ``(value, at_most)``; sizes override the declared ones."""
        entry = next(c for c in self._obj["counts"] if c["id"] == name)
        value = _CountValue(name, {**self.sizes(), **(sizes or {})})
        total = Algebra.dispatch(entry["value"], value)
        return int(total), value.bounded or entry["bound"] == "at_most"

    def program_params(self, objective_id):
        """Return the params of one objective's program: the role-param givens its rows reference."""
        entry = next(o for o in self._obj["objectives"] if o["id"] == objective_id)
        return _program_params(self._obj, entry)


def load_declaration(path):
    """Read a version 2 declaration from strict JSON, validate it and return it read-only.

    Raises
    ------
    ConfigError
        The declaration violates the grammar. ``OSError`` or ``ValueError`` for an
        unreadable file.
    """
    obj = _load_strict_json(path, parse_int=_parse_integer)
    validate_formulation(obj)
    if obj.get("schema_version") != 2:
        raise ConfigError(["$.schema_version: a Declaration needs version 2"])
    return Declaration(obj)


def validate_formulation(obj):
    """Validate one decoded optimization formulation declaration.

    Parameters
    ----------
    obj : object
        Decoded JSON value to check. The declaration remains unchanged.

    Returns
    -------
    None
        A valid declaration has no result. Formula text remains opaque.

    Raises
    ------
    ConfigError
        The declaration violates the grammar, scope or dependency rules.
        The exception contains the accumulated field-located problems.
    """
    version = obj.get("schema_version") if isinstance(obj, dict) else None
    validator = _VALIDATORS[version if type(version) is int and version in _VALIDATORS else 1]()
    validator._validate(obj)
    if validator.errors:
        raise ConfigError(validator.errors)


def _main(argv=None):
    """Read strict JSON, check its declaration and report the result."""
    parser = argparse.ArgumentParser(description="Validate a static optimization formulation.")
    parser.add_argument("file", metavar="FILE", help="UTF-8 JSON declaration")
    args = parser.parse_args(argv)
    try:
        obj = _load_strict_json(args.file, parse_int=_parse_integer)
        validate_formulation(obj)
    except (OSError, ValueError, RecursionError) as exc:
        print(f"Could not validate {args.file}\n{exc}", file=sys.stderr)
        return 1
    print(f"{args.file}: valid formulation")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
