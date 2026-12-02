"""Write the LaTeX and the Julia of one version 2 declaration from the same tree.

One declaration (ADR-0329 amendment 1) is the single source. A :class:`TexEmitter`
writes the document fragments (counts, every stage's update paragraph, the order of
one update, the carried state, the boundary files and the program); a
:class:`JuliaEmitter` writes the carried-state struct, the step table, the boundary
schemas, the JuMP programs and the conformance tests. Both walk the same algebra
tree through :class:`_Algebra`, which has one render hook per node kind. Numerical
kernels stay hand-written. Nothing here executes a declaration.
"""

from abc import ABC, abstractmethod
import argparse
from pathlib import Path
import re
import sys

from .formulation import Algebra, load_declaration
from .base import ConfigError

__all__ = ["Emitter", "FormulationBuild", "GenerationError", "JuliaEmitter", "TexEmitter"]

_DIGIT_WORDS = "Zero One Two Three Four Five Six Seven Eight Nine".split()
_PLACEHOLDER = re.compile(r"@(\d+|t)")
_LATEX_ESCAPES = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#",
                  "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}
_DOMAIN_GROUP = {"real": "continuous", "integer": "integer", "binary": "binary"}
_JULIA_TYPES = {"float64": "Float64", "int64": "Int64", "string": "String", "bool": "Bool",
                "date": "Dates.Date", "list_float64": "Vector{Float64}"}
_STATE_TYPES = {"real": "Float64", "integer": "Int64", "binary": "Bool"}
#: The one sentence of each retire rule (ADR-0329 amendment 1 revision 1); the declaration holds no text.
_RETIRE_TEXT = {
    "settled": "A row is retired after the cutoff at which it settles.",
    "no_pending_key": "One version per {version}; retired when the {state} store holds no row of that {version}.",
}
#: The Julia constructor of each retire rule, and of a state with none (ADR-0334 amendment 1, D4).
_RETIRE_JULIA = {None: "Never()", "settled": "WhenSettled()", "no_pending_key": "WhenNoKey(:{state}, {position})"}
#: How a guard's relative slack widens each comparison it may carry.
_SLACK_SIDE = {">=": "-", "<=": "+"}


class GenerationError(ValueError):
    """The declaration cannot be generated: an opaque or non-affine program expression."""


class Naming:
    """The one place that turns declared ids into macro names, Julia names and LaTeX text."""

    @staticmethod
    def camel(text):
        """``scenario_mean`` -> ``ScenarioMean``; digits are spelled out so a macro name stays letters."""
        parts = [part[:1].upper() + part[1:] for part in text.split("_") if part]
        return re.sub(r"\d", lambda m: _DIGIT_WORDS[int(m.group())], "".join(parts))

    @staticmethod
    def escape(text):
        """Plain text made safe for LaTeX."""
        return "".join(_LATEX_ESCAPES.get(char, char) for char in text)

    @staticmethod
    def number(value):
        """Return a JSON number as plain text (integers without a point, floats shortest)."""
        return str(int(value)) if float(value).is_integer() and type(value) is int else repr(value)

    @staticmethod
    def thousands(value):
        """Return an integer with a thousands separator."""
        return f"{value:,}"

    @staticmethod
    def string(text):
        """Return a Julia string literal."""
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$") + '"'


class _Lookup:
    """Read-only maps over one declaration: kind, axes, spelling and the set of each index."""

    def __init__(self, declaration):
        self.declaration = declaration
        self.kinds, self.entries, self.axes = {}, {}, {}
        for section in ("given", "decisions", "derived", "state", "constraints"):
            for entry in getattr(declaration, section):
                self.kinds[entry["id"]] = section
                self.entries[entry["id"]] = entry
                self.axes[entry["id"]] = entry.get("axes", entry.get("forall", []))
        self.set_of = {}
        self.sets = {}
        for entry in declaration.sets:
            self.sets[entry["id"]] = entry
            for index in entry["indices"]:
                self.set_of[index] = entry["id"]
        for entry in declaration.kernels:
            self.kinds[entry["id"]] = "kernels"
        self.clock = declaration.clock

    def is_index(self, name):
        return name in self.set_of and name not in self.kinds


class _Algebra(ABC):
    """The one walker over an algebra tree: one abstract hook per node kind."""

    def __init__(self, lookup):
        self.lookup = lookup

    def render(self, node):
        """Render one node by its kind's hook."""
        return Algebra.dispatch(node, self)

    @abstractmethod
    def on_num(self, node): ...

    @abstractmethod
    def on_ref(self, node): ...

    @abstractmethod
    def on_op(self, node): ...

    @abstractmethod
    def on_sum(self, node): ...

    @abstractmethod
    def on_count(self, node): ...

    @abstractmethod
    def on_size(self, node): ...

    @abstractmethod
    def on_cmp(self, node): ...

    @abstractmethod
    def on_and(self, node): ...

    @abstractmethod
    def on_cases(self, node): ...

    @abstractmethod
    def on_call(self, node): ...

    @abstractmethod
    def on_union(self, node): ...

    @abstractmethod
    def on_rows(self, node): ...

    @abstractmethod
    def on_outcome(self, node): ...


_PRECEDENCE = {"+": 1, "-": 1, "*": 2, "neg": 2}


class _Precedence:
    """How tightly a rendered node binds: one placed below the level its position needs is bracketed."""

    def on_op(self, node):
        return _PRECEDENCE.get(node["op"], 4)

    def on_sum(self, node):
        return 1

    def on_cmp(self, node):
        return 0

    def on_num(self, node):
        return 4

    on_and = on_cmp
    on_ref = on_count = on_size = on_cases = on_call = on_union = on_rows = on_outcome = on_num


class _Collect:
    """A walk over every node of a tree: `visit` dispatches each node, a kind's hook takes what it holds."""

    def visit(self, node):
        """Dispatch `node`, then every node below it, depth first; return self."""
        Algebra.dispatch(node, self)
        for child in Algebra.children(node):
            self.visit(child)
        return self

    def on_num(self, node):
        """Take nothing: a kind without a hook of its own holds nothing to take."""

    on_ref = on_op = on_sum = on_count = on_size = on_cmp = on_and = on_num
    on_cases = on_call = on_union = on_rows = on_outcome = on_num


class _SetsUsed(_Collect):
    """The sets a tree's binders and sizes name, in first-use order."""

    def __init__(self, lookup):
        self.lookup, self.found = lookup, []

    def take(self, set_id):
        if set_id not in self.found:
            self.found.append(set_id)

    def on_sum(self, node):
        for index in node["over"]:
            self.take(self.lookup.set_of[index])

    on_count = on_rows = on_sum

    def on_size(self, node):
        self.take(node["size"])


class _Degree:
    """The degree of a program tree in the decisions: 0 or 1; anything else is not affine."""

    def __init__(self, program, where):
        self.program, self.where = program, where

    def of(self, node):
        return Algebra.dispatch(node, self)

    def below(self, node):
        return [self.of(child) for child in Algebra.children(node)]

    def on_ref(self, node):
        lookup = self.program.lookup
        section = lookup.kinds.get(node["ref"])
        if section == "decisions":
            return 1
        if section == "derived":
            return self.of(self.program.tree(lookup.entries[node["ref"]]["expression"], self.where))
        return 0

    def on_op(self, node):
        degrees = self.below(node)
        total = _OP_DEGREE.get(node["op"], max)(degrees)
        if total > 1:
            raise GenerationError(f"{self.where}: not affine in the decisions")
        return total

    def on_sum(self, node):
        body, *condition = self.below(node)
        if any(condition):
            raise GenerationError(f"{self.where}: a sum condition depends on a decision")
        return body

    def on_cases(self, node):
        return max(self.below(node))

    def on_count(self, node):
        if any(self.below(node)):
            raise GenerationError(f"{self.where}: {Algebra.kind(node)} of a decision is not affine")
        return 0

    on_cmp = on_and = on_call = on_union = on_rows = on_count

    def on_num(self, node):
        return 0

    on_size = on_outcome = on_num


#: The degree of a product, a quotient and (by default, `max`) a sum, difference or negation.
_OP_DEGREE = {"*": sum, "/": lambda degrees: degrees[0] if degrees[1] == 0 else 2}


class _TexAlgebra(_Algebra):
    """Render a tree as LaTeX math."""

    _CMP = {"<": "<", "<=": r"\le", "=": "=", ">=": r"\ge", ">": ">", "!=": r"\ne"}
    _CALL = {"ln": r"\ln", "exp": r"\exp", "sin": r"\sin", "Phi": r"\Phi", "max": r"\max", "min": r"\min"}

    def spell(self, name, at=(), when=None):
        """Return the spelling of one symbol: its `tex` with slots filled, or its id set as roman text."""
        entry = self.lookup.entries[name]
        clock = self.lookup.clock
        if "tex" in entry:
            def fill(match):
                token = match.group(1)
                return clock["cutoff" if when == "cut" else "next"] if token == "t" else at[int(token) - 1]
            return _PLACEHOLDER.sub(fill, entry["tex"])
        text = r"\mathrm{" + Naming.escape(name) + "}"
        if at:
            text += "_{" + ",".join(at) + "}"
        if when:
            text += "^{(" + clock["cutoff" if when == "cut" else "next"] + ")}"
        return text

    def set_tex(self, set_id):
        return self.lookup.sets[set_id].get("tex", r"\mathrm{" + Naming.escape(set_id) + "}")

    def prec(self, node):
        return Algebra.dispatch(node, _Precedence())

    def wrap(self, node, minimum):
        text = self.render(node)
        return r"\left(" + text + r"\right)" if self.prec(node) < minimum else text

    def on_num(self, node):
        value = node["num"]
        return Naming.number(value) if value >= 0 else f"({Naming.number(value)})"

    def on_ref(self, node):
        name = node["ref"]
        if self.lookup.is_index(name):
            return name
        return self.spell(name, node.get("at", []), node.get("when"))

    def on_op(self, node):
        op, args = node["op"], node["args"]
        if op == "neg":
            return "-" + self.wrap(args[0], 3)
        left, right = args
        if op == "/":
            return r"\frac{" + self.render(left) + "}{" + self.render(right) + "}"
        if op == "*":
            glue = r" \cdot " if "num" in (Algebra.kind(left), Algebra.kind(right)) else r"\,"
            return self.wrap(left, 2) + glue + self.wrap(right, 2)
        if op == "+":
            return self.wrap(left, 1) + " + " + self.wrap(right, 1)
        return self.wrap(left, 1) + " - " + self.wrap(right, 2)

    def binders(self, node):
        return ", ".join(f"{i} \\in {self.set_tex(self.lookup.set_of[i])}" for i in node["over"])

    def on_sum(self, node):
        condition = ",\\ " + self.render(node["where"]) if "where" in node else ""
        return r"\sum_{" + self.binders(node) + condition + "} " + self.wrap(node["sum"], 2)

    def on_count(self, node):
        where = f" : {self.render(node['count'])}" if "count" in node else ""
        extra = ",\\ " + self.render(node["where"]) if "where" in node else ""
        return r"\bigl\lvert\{\," + self.binders(node) + where + extra + r"\,\}\bigr\rvert"

    def on_size(self, node):
        return r"\lvert " + self.set_tex(node["size"]) + r" \rvert"

    def on_cmp(self, node):
        return f" {self._CMP[node['cmp']]} ".join(self.render(a) for a in node["args"])

    def on_and(self, node):
        return r" \wedge ".join(self.render(a) for a in node["and"])

    def on_cases(self, node):
        rows = [f"{self.render(b['value'])} & \\text{{if }} {self.render(b['when'])}" for b in node["cases"]]
        rows.append(f"{self.render(node['else'])} & \\text{{otherwise}}")
        return r"\begin{cases} " + r" \\ ".join(rows) + r" \end{cases}"

    def on_call(self, node):
        name, args = node["call"], ", ".join(self.render(a) for a in node["args"])
        if name == "sqrt":
            return r"\sqrt{" + args + "}"
        head = self._CALL.get(name, r"\mathrm{" + Naming.escape(name) + "}")
        return head + r"\left(" + args + r"\right)"

    def on_union(self, node):
        return r" \cup ".join(self.render(a) for a in node["union"])

    def on_rows(self, node):
        where = f" : {self.render(node['where'])}" if "where" in node else ""
        return r"\{\," + self.render(node["rows"]) + r" \mid " + self.binders(node) + where + r"\,\}"

    def on_outcome(self, node):
        return r"\mathrm{" + Naming.escape(node["outcome"]) + "}"


class _JuliaAlgebra(_Algebra):
    """Render a tree as a Julia expression; `style` says how each kind of reference is spelled."""

    _CMP = {"<": "<", "<=": "<=", "=": "==", ">=": ">=", ">": ">", "!=": "!="}
    _CALL = {"ln": "log", "exp": "exp", "sqrt": "sqrt", "max": "max", "min": "min", "sin": "sin"}

    def __init__(self, lookup, style):
        super().__init__(lookup)
        self.style = style

    def reference(self, name, index_text, when):
        kind = self.lookup.kinds[name]
        if kind == "given":
            role = "param" if self.lookup.entries[name].get("role") == "param" else "given"
            return self.style[role] + name + index_text
        if kind == "state":
            return f"{self.style['state']}{name}_{when}" + index_text
        return self.style[kind] + name + index_text

    def on_num(self, node):
        value = node["num"]
        text = Naming.number(value)
        return f"({text})" if value < 0 else text

    def on_ref(self, node):
        name = node["ref"]
        if self.lookup.is_index(name):
            return name
        at = node.get("at", [])
        return self.reference(name, "[" + ", ".join(at) + "]" if at else "", node.get("when"))

    def on_op(self, node):
        op, args = node["op"], [self.render(a) for a in node["args"]]
        if op == "neg":
            return f"(-{args[0]})"
        return f"({args[0]} {op} {args[1]})"

    def generator(self, node, body):
        loops = ", ".join(f"{i} in 1:{self.style['size']}{self.lookup.set_of[i]}" for i in node["over"])
        where = f" if {self.render(node['where'])}" if "where" in node else ""
        return f"{body} for {loops}{where}"

    def on_sum(self, node):
        return f"sum({self.generator(node, self.render(node['sum']))})"

    def on_count(self, node):
        return f"count({self.generator(node, self.render(node['count']))})"

    def on_size(self, node):
        return self.style["size"] + node["size"]

    def on_cmp(self, node):
        left, right = (self.render(a) for a in node["args"])
        return f"({left} {self._CMP[node['cmp']]} {right})"

    def slack_test(self, guard):
        """Return a guard's comparison widened by its relative slack: ``a >= b - s max(1, |b|)`` or the mirror."""
        check = guard["check"]
        left, right = (self.render(a) for a in check["args"])
        return (f"({left} {self._CMP[check['cmp']]} {right} {_SLACK_SIDE[check['cmp']]} "
                f"{Naming.number(guard['slack'])} * max(1.0, abs({right})))")

    def on_and(self, node):
        return "(" + " && ".join(self.render(a) for a in node["and"]) + ")"

    def on_cases(self, node):
        text = self.render(node["else"])
        for branch in reversed(node["cases"]):
            text = f"({self.render(branch['when'])} ? {self.render(branch['value'])} : {text})"
        return text

    def on_call(self, node):
        name = node["call"]
        if name not in self._CALL:
            raise GenerationError(f"call {name!r} has no Julia rendering in a program expression")
        return f"{self._CALL[name]}(" + ", ".join(self.render(a) for a in node["args"]) + ")"

    def on_union(self, node):
        raise GenerationError("a set-valued expression cannot be generated as Julia")

    def on_rows(self, node):
        raise GenerationError("a set-valued expression cannot be generated as Julia")

    def on_outcome(self, node):
        return self.style["outcome"] + node["outcome"]


class Emitter(ABC):
    """One generator of files from a declaration."""

    @abstractmethod
    def files(self, declaration):
        """Return ``{file name: text}`` for this declaration."""

    @staticmethod
    def header(comment, declaration):
        """Return the first line of every generated file: name and hash of the declaration."""
        return f"{comment} Generated from declaration {declaration.name!r} (sha256 {declaration.hash}). Do not edit.\n"


class TexEmitter(Emitter):
    """The LaTeX fragments of the update chain and the program."""

    def __init__(self, sizes=None):
        self.sizes = sizes

    def files(self, declaration):
        """Return counts, update, state, boundary and program fragments as LaTeX."""
        self.declaration = declaration
        self.lookup = _Lookup(declaration)
        self.math = _TexAlgebra(self.lookup)
        files = {"counts.tex": self.counts(), "update-order.tex": self.order(),
                 "carried-state.tex": self.carried(), "boundary.tex": self.boundary(),
                 "program.tex": self.program()}
        stages = []
        for step in declaration.updates:
            if step["stage"] not in stages:
                stages.append(step["stage"])
        for stage in stages:
            files[f"update-{stage}.tex"] = self.stage(stage)
        return {name: self.header("%", declaration) + text for name, text in files.items()}

    # --- counts ----------------------------------------------------------------------

    def counts(self):
        """Return counts.tex: every set size and declared count as a macro."""
        d = self.declaration
        lines = []
        for set_entry in d.sets:
            size = (self.sizes or {}).get(set_entry["id"], set_entry.get("size"))
            if size is None:
                lines.append(f"% set {set_entry['id']}: size not chosen")
                continue
            text = f"at most {Naming.thousands(size['at_most'])}" if isinstance(size, dict) else Naming.thousands(size)
            lines.append(r"\newcommand{\size" + Naming.camel(set_entry["id"]) + "}{" + text + "}")
        for count in d.counts:
            value, at_most = d.count(count["id"], self.sizes)
            text = ("at most " if at_most else "") + Naming.thousands(value)
            lines.append(r"\newcommand{\count" + Naming.camel(count["id"]) + "}{" + text + "}")
        return "\n".join(lines) + "\n"

    # --- one update --------------------------------------------------------------------

    def read_text(self, read):
        """One read of a step as math with its note, or a boundary file as a name."""
        name = read["id"]
        if self.lookup.kinds.get(name) != "state":
            return r"\texttt{" + Naming.escape(name) + "}"
        entry = self.lookup.entries[name]
        text = "$" + self.math.spell(name, self.lookup.axes[name], read["at"]) + "$"
        if entry["retention"] == "versioned":
            text += f" (its version for the row's {entry['version_by']})"
        return text

    def write_text(self, name):
        """One write of a step as math with its note, or a boundary file as a name."""
        if self.lookup.kinds.get(name) != "state":
            return r"\texttt{" + Naming.escape(name) + "}"
        entry = self.lookup.entries[name]
        text = "$" + self.math.spell(name, self.lookup.axes[name], "next") + "$"
        if entry["retention"] in ("append_only", "keyed"):
            fields = r",\allowbreak ".join(f["id"] for f in entry["fields"])  # a long row may wrap
            verb = "appends a row" if entry["retention"] == "append_only" else "puts a row"
            text += f" ({verb} $({fields})$)"
        return text

    def trigger_text(self, step):
        """Return the words for when a step runs."""
        trigger = step["trigger"]
        return {"every_cutoff": "at every cutoff", "at_settlement": "at a cutoff where a forecast settles",
                "at_solve": "at a cutoff where the book is solved",
                "at_period_start": f"at the start of each {trigger.get('period', '')}"}[trigger["on"]]

    def order(self):
        """Return update-order.tex: the steps by owner, with what each reads and writes."""
        d = self.declaration
        clock = d.clock
        out = [r"\paragraph{Order of one update.} " + Naming.escape(clock["definition"]) +
               f" The cutoff is ${clock['cutoff']}$ and the next is ${clock['next']}$.", r"\begin{description}"]
        for owner, title in (("python", "Python"), ("julia", "Julia"), ("jump", "JuMP")):
            steps = [s for s in d.updates if s["owner"] == owner]
            if not steps:
                continue
            out.append(r"\item[" + title + r"] \hfill\begin{itemize}")
            for step in steps:
                reads = ", ".join(self.read_text(r) for r in step["reads"]) or "nothing"
                writes = ", ".join(self.write_text(w) for w in step["writes"]) or "nothing"
                out.append(f"\\item[{step['label']}.] {Naming.escape(step['tex']['lead'])} "
                           f"({self.trigger_text(step)}.) Reads {reads}; writes {writes}.")
            out.append(r"\end{itemize}")
        out.append(r"\end{description}")
        return "\n".join(out) + "\n"

    def stage(self, stage):
        """Return one stage's update paragraphs with their rendered assigns."""
        out = []
        for step in (s for s in self.declaration.updates if s["stage"] == stage):
            out.append(r"\paragraph{Update " + f"{step['label']}: {Naming.escape(step['id'])}" + ".} "
                       + Naming.escape(step["definition"]) + f" It runs {self.trigger_text(step)}.")
            if step["reads"]:
                out.append("It reads " + ", ".join(self.read_text(r) for r in step["reads"]) + ".")
            for assign in step["assign"]:
                target = assign["target"]
                left = self.math.spell(target["ref"], target.get("at", []), "next")
                out.append("\\begin{equation}\n" + left + " = " + self.math.render(assign["value"]) + "\n\\end{equation}")
            out.extend(filter(None, (self.appended_row(name) for name in step["writes"])))
            if step["tex"]["after"]:
                out.append(step["tex"]["after"])
        return "\n".join(out) + "\n"

    def appended_row(self, name):
        """Return the sentence for the row a step appends to record `name`.

        The row is read from the givens that are columns of `name`; None when there is none.
        """
        columns = {g["column"]["field"]: g for g in self.declaration.given if g.get("column", {}).get("state") == name}
        if not columns:
            return None
        index = next(iter(columns.values()))["axes"][0]
        cells = [self.math.spell(columns[f["id"]]["id"], columns[f["id"]]["axes"]) if f["id"] in columns
                 else r"\texttt{" + Naming.escape(f["id"]) + "}" for f in self.lookup.entries[name]["fields"]]
        return (f"It appends to ${self.math.spell(name)}$ the row $({', '.join(cells)})$ for every "
                f"${index} \\in {self.math.set_tex(self.lookup.set_of[index])}$.")

    # --- state, boundary and program -------------------------------------------------

    def carried(self):
        """Return carried-state.tex: every state symbol with its retention."""
        out = [r"\begin{description}"]
        for entry in self.declaration.state:
            axes = self.lookup.axes[entry["id"]]
            tex = self.math.spell(entry["id"], axes, "cut")
            parts = [Naming.escape(entry["definition"]), f"Retention: {entry['retention'].replace('_', ' ')}."]
            if entry["retention"] == "keyed":
                parts.append("It is keyed by $(" + ", ".join(entry["key"]) + ")$.")
            if "retire_when" in entry:
                rule = entry["retire_when"]
                parts.append(_RETIRE_TEXT[rule["rule"]].format(state=Naming.escape(rule.get("state", "")),
                                                               version=Naming.escape(entry.get("version_by", ""))))
            if "fields" in entry:
                fields = ", ".join(r"\texttt{" + Naming.escape(f["id"]) + "}" for f in entry["fields"])
                parts.append(f"Fields: {fields}.")
            if entry["retention"] == "carried":
                parts.append(f"Initially {Naming.number(entry['init'])}.")
            out.append(r"\item[$" + tex + "$] " + " ".join(parts))
        out.append(r"\end{description}")
        return "\n".join(out) + "\n"

    def boundary(self):
        """Return boundary.tex: each boundary file's fields and reason dispositions."""
        out = []
        for entry in self.declaration.boundary:
            out.append(r"\paragraph{File \texttt{" + Naming.escape(entry["id"]) + "}.} " + Naming.escape(entry["definition"])
                       + " Keys: " + ", ".join(r"\texttt{" + Naming.escape(k) + "}" for k in entry["keys"]) + ". "
                       + "Dates that must lie before a run's read bound: "
                       + (", ".join(r"\texttt{" + Naming.escape(k) + "}" for k in entry["bounded_date_fields"]) or "none") + ".")
            out.append(r"\begin{description}")
            for field in entry["fields"]:
                out.append(r"\item[\texttt{" + Naming.escape(field["id"]) + r"}] "
                           + f"({Naming.escape(field['type'])}) {Naming.escape(field['definition'])}")
                for value in field.get("values", []):
                    out.append(r"\begin{itemize}\item \texttt{" + Naming.escape(value["id"]) + "} ("
                               + value["disposition"] + "): " + Naming.escape(value["definition"]) + r"\end{itemize}")
            out.append(r"\end{description}")
        return "\n".join(out) + "\n"

    def members(self, objective):
        """Return the component ids (and None) whose rows an objective includes."""
        return {None, *objective["components"]}

    def program(self):
        """Return program.tex: each objective, its params, rows and guards."""
        d = self.declaration
        out = []
        for objective in d.objectives:
            members = self.members(objective)
            sense = {"max": "maximize", "min": "minimize"}[objective["sense"]]
            out.append(r"\paragraph{Program \texttt{" + Naming.escape(objective["id"]) + "}.} "
                       + Naming.escape(objective["definition"]) + f" It will {sense}")
            out.append("\\begin{equation}\n" + self.expression(objective["expression"]) + "\n\\end{equation}")
            params = d.program_params(objective["id"])
            out.append("Params: " + (", ".join("$" + self.math.spell(p) + "$" for p in params) or "none") + ".")
            out.append(r"\begin{description}")
            for row in d.constraints:
                if row.get("component") in members:
                    scope = ("for $" + ", ".join(row["forall"]) + "$: ") if row["forall"] else ""
                    out.append(r"\item[\texttt{" + Naming.escape(row["id"]) + r"}] " + scope + "$"
                               + self.expression(row["lhs"]) + f" {_TexAlgebra._CMP.get(row['relation'], row['relation'])} "
                               + self.expression(row["rhs"]) + "$. " + Naming.escape(row["definition"]))
            out.append(r"\end{description}")
            for guard in objective.get("guards", []):
                slack = (f", within a relative slack of {Naming.number(guard['slack'])} times the larger of 1 and "
                         r"the right side's magnitude" if "slack" in guard else "")
                out.append(f"The exact outcome is checked after the solve (guard \\texttt{{{Naming.escape(guard['id'])}}}): "
                           f"${self.math.render(guard['check'])}${slack}. {Naming.escape(guard['definition'])}")
        return "\n".join(out) + "\n"

    def expression(self, expression):
        """Return an expression as LaTeX: its tree rendered, or its opaque text."""
        if "algebra" in expression:
            return self.math.render(expression["algebra"])
        return expression["text"]


class _Program:
    """The Julia program of one objective: its data, params, rows and guard."""

    def __init__(self, lookup, objective, name):
        self.lookup, self.objective, self.name = lookup, objective, name
        d = lookup.declaration
        self.d = d
        members = {None, *objective["components"]}
        self.decisions = [x for x in d.decisions if x.get("component") in members]
        self.rows = [x for x in d.constraints if x.get("component") in members]
        self.params = d.program_params(objective["id"])
        self.struct = "Declared" + Naming.camel(name) + Naming.camel(objective["id"])
        self.check_affine()
        self.reached = self.reached_ids()

    # --- analysis -------------------------------------------------------------------

    def tree(self, expression, where):
        if "algebra" not in expression:
            raise GenerationError(f"{where}: an opaque expression cannot be generated")
        return expression["algebra"]

    def degree(self, node, where):
        """Degree in the decisions: 0 or 1; anything else is not affine."""
        return _Degree(self, where).of(node)

    def check_affine(self):
        for row in self.rows:
            where = f"constraint {row['id']!r}"
            for side in ("lhs", "rhs"):
                self.degree(self.tree(row[side], where), where)
        where = f"objective {self.objective['id']!r}"
        self.degree(self.tree(self.objective["expression"], where), where)

    def trees(self):
        for row in self.rows:
            yield row["lhs"]
            yield row["rhs"]
        yield self.objective["expression"]
        for decision in self.decisions:
            for side in ("lower", "upper"):
                if isinstance(decision.get(side), dict):
                    yield decision[side]

    def reached_ids(self):
        found = []
        pending = list(self.trees())
        while pending:
            expression = pending.pop(0)
            for ref in Algebra.refs(expression):
                if ref not in found:
                    found.append(ref)
                    if self.lookup.kinds.get(ref) == "derived":
                        pending.append(self.lookup.entries[ref]["expression"])
        return found

    def indices(self):
        """Every set the program indexes: decision axes, row scopes, binders and sizes."""
        sets = _SetsUsed(self.lookup)
        for decision in self.decisions:
            for index in decision["axes"]:
                sets.take(self.lookup.set_of[index])
        for row in self.rows:
            for index in row["forall"]:
                sets.take(self.lookup.set_of[index])
        for expression in self.trees():
            sets.visit(self.tree(expression, "program"))
        return sets.found

    # --- pieces -----------------------------------------------------------------------

    def data_givens(self):
        """Return the data givens the program reads, and the label field of every set they index."""
        wanted = {g["id"] for g in self.d.given if g["id"] in self.reached and g.get("role") != "param"}
        for given in self.d.given:
            if given["id"] in wanted:
                for index in given["axes"]:
                    label = self.lookup.sets[self.lookup.set_of[index]].get("labels")
                    if label:
                        wanted.add(label)
        return [g for g in self.d.given if g["id"] in wanted]

    def derived(self):
        return [x for x in self.d.derived if x["id"] in self.reached]

    def field_dims(self, given):
        return [self.lookup.set_of[index] for index in given["axes"]]

    def style(self, mode):
        if mode == "local":
            return {"given": "", "param": "", "derived": "", "size": "n_", "decisions": "", "state": ""}
        if mode == "guard":
            return {"given": "params.", "param": "params.", "derived": "params.", "size": "n_", "decisions": "",
                    "outcome": "outcome.", "state": ""}
        return {"given": "d.", "param": "q.", "derived": "d.", "size": "d.n_", "decisions": "", "state": ""}

    def julia(self, mode):
        return _JuliaAlgebra(self.lookup, self.style(mode))

    # --- code -----------------------------------------------------------------------------

    def code(self):
        parts = [self.struct_code(), self.schema_code(), self.data_code(), self.params_code(), self.build_code(),
                 self.solution_code(), self.guard_code()]
        return "\n".join(p for p in parts if p)

    def struct_code(self):
        name = f"{self.d.name}_{self.objective['id']}"
        s = self.struct
        return (f"struct {s} <: DskitJuMP.Program end\n"
                f"DskitJuMP.program_name(::{s}) = {Naming.string(name)}\n"
                f"DskitJuMP.param_names(::{s}) = ({', '.join(Naming.string(p) for p in self.params)}"
                f"{',' if len(self.params) == 1 else ''})\n")

    def schema_code(self):
        fields, dims = [], []
        for given in self.data_givens():
            dimension_ids = self.field_dims(given)
            kind = given.get("type", "float64")
            fields.append(f"DskitJuMP.FieldSpec({Naming.string(given['id'])}, {Naming.string(kind)}, "
                          f"[{', '.join(Naming.string(x) for x in dimension_ids)}])")
            for set_id in dimension_ids:
                if set_id not in [pair[0] for pair in dims]:
                    labels = self.lookup.sets[set_id].get("labels")
                    dims.append((set_id, labels))
        for label in {pair[1] for pair in dims if pair[1]}:
            if not any(g["id"] == label for g in self.data_givens()):
                raise GenerationError(f"program {self.objective['id']!r}: labels field {label!r} is not read by any row")
        pairs = ", ".join(f"{Naming.string(a)} => {Naming.string(b) if b else 'nothing'}" for a, b in dims)
        groups = ", ".join(
            f"DskitJuMP.GroupSpec({Naming.string(x['id'])}, [{', '.join(Naming.string(self.lookup.set_of[i]) for i in x['axes'])}], "
            f"{Naming.string(_DOMAIN_GROUP[x['domain']])})" for x in self.decisions if x.get("report"))
        return (f"DskitJuMP.schema(::{self.struct}) = DskitJuMP.Schema(\n    [{(',' + chr(10) + '     ').join(fields)}],\n"
                f"    Pair{{String,Union{{Nothing,String}}}}[{pairs}])\n"
                f"DskitJuMP.variable_groups(::{self.struct}) = [{groups}]\n")

    def data_code(self):
        lines = [f"function DskitJuMP.typed_data(::{self.struct}, cols::DskitJuMP.Columns)"]
        names = []
        sizes = {}
        for given in self.data_givens():
            kind = _JULIA_TYPES[given.get("type", "float64")]
            rank = len(given["axes"])
            column = f"DskitJuMP.column(cols, {Naming.string(given['id'])}, {kind})"
            if rank == 1:
                lines.append(f"    {given['id']} = {column}.values")
            elif rank == 2 and kind == "Float64":
                lines.append(f"    {given['id']} = DskitJuMP.row_major_matrix({column})")
            else:
                raise GenerationError(f"given {given['id']!r}: a {rank}-axis {kind} data given is not supported")
            names.append(given["id"])
            for position, set_id in enumerate(self.field_dims(given)):
                sizes.setdefault(set_id, f"size({given['id']}, {position + 1})" if rank > 1 else f"length({given['id']})")
            if given.get("range"):
                lines.append("    " + self.range_check(given["id"], given["range"]))
        for set_id in self.indices():
            if set_id not in sizes:
                raise GenerationError(f"program {self.objective['id']!r}: set {set_id!r} has no data field to size it")
            lines.append(f"    n_{set_id} = {sizes[set_id]}")
            names.append(f"n_{set_id}")
        local = self.julia("local")
        for derived in self.derived():
            if derived["axes"]:
                raise GenerationError(f"derived {derived['id']!r}: an indexed derived quantity is not generated")
            lines.append(f"    {derived['id']} = {local.render(self.tree(derived['expression'], 'derived ' + repr(derived['id'])))}")
            if derived.get("range"):
                lines.append("    " + self.range_check(derived["id"], derived["range"]))
            names.append(derived["id"])
        lines.append(f"    return (; {', '.join(names)})")
        lines.append("end\n")
        return "\n".join(lines)

    @staticmethod
    def interval(rng):
        low, high = rng.get("min"), rng.get("max")
        return (("(" if rng.get("min_open") else "[") + (Naming.number(low) if low is not None else "-inf") + ", "
                + (Naming.number(high) if high is not None else "inf") + (")" if rng.get("max_open") else "]"))

    @staticmethod
    def bounds_test(rng, x):
        """Return the Julia conditions that put `x` inside a declared range."""
        tests = []
        if "min" in rng:
            tests.append(f"{x} {'>' if rng.get('min_open') else '>='} {Naming.number(rng['min'])}")
        if "max" in rng:
            tests.append(f"{x} {'<' if rng.get('max_open') else '<='} {Naming.number(rng['max'])}")
        return tests

    def range_check(self, var, rng):
        """Return a bad_data refusal unless every element of data given `var` is in `rng`."""
        test = " && ".join(self.bounds_test(rng, "x"))
        message = f"every {var} must be in {self.interval(rng)}"
        return f"all(x -> {test}, {var}) || DskitJuMP.refuse(\"bad_data\", {Naming.string(message)})"

    def params_code(self):
        s = self.struct
        lines = [f"function DskitJuMP.typed_params(p::{s}, raw::Dict{{String,Any}}, ::Vector{{String}})",
                 "    DskitJuMP.exact_params(p, raw)"]
        for name in self.params:
            given = self.lookup.entries[name]
            rng = given.get("range", {})
            tests = ["value !== nothing", "isfinite(value)", *self.bounds_test(rng, "value")]
            message = f"{name} must be a finite number in {self.interval(rng)}, got "
            lines.append(f"    {name} = DskitJuMP.wire_number(raw[{Naming.string(name)}])")
            lines.append(f"    let value = {name}")
            lines.append(f"        ({' && '.join(tests)}) ||")
            lines.append(f"            DskitJuMP.refuse(\"bad_request\", {Naming.string(message)} * repr(raw[{Naming.string(name)}]))")
            lines.append("    end")
        lines.append(f"    return (; {', '.join(self.params)})" if self.params else "    return (;)")
        lines.append("end\n")
        return "\n".join(lines)

    def bounds(self, decision, math):
        """Return the `lower_bound = ...` and `upper_bound = ...` options of one decision."""
        found = []
        for side, key in (("lower", "lower_bound"), ("upper", "upper_bound")):
            value = decision.get(side)
            if isinstance(value, dict):
                found.append(f"{key} = {math.render(self.tree(value, 'decision ' + repr(decision['id'])))}")
            elif value is not None:
                found.append(f"{key} = {Naming.number(value)}")
        return found

    def container(self, indices):
        return ", ".join(f"{i} = 1:d.n_{self.lookup.set_of[i]}" for i in indices)

    def build_code(self):
        math = self.julia("program")
        lines = [f"function DskitJuMP.build!(model::JuMP.Model, ::{self.struct}, setup::DskitJuMP.Setup)",
                 "    d, q = setup.data, setup.params"]
        for x in self.decisions:
            options = [*({"integer": ["integer = true"], "binary": ["binary = true"], "real": []}[x["domain"]]),
                       *self.bounds(x, math)]
            arguments = ["model"] + ([f"[{self.container(x['axes'])}]"] if x["axes"] else []) + options
            lines.append(f"    {x['id']} = JuMP.@variable({', '.join(arguments)})")
        relations = {"=": "==", "<=": "<=", ">=": ">=", "<": "<", ">": ">"}
        for row in self.rows:
            where = f"constraint {row['id']!r}"
            if row["relation"] not in relations:
                raise GenerationError(f"{where}: relation {row['relation']!r} cannot be generated")
            lhs = math.render(self.tree(row["lhs"], where))
            rhs = math.render(self.tree(row["rhs"], where))
            scope = f"[{self.container(row['forall'])}], " if row["forall"] else ""
            lines.append(f"    {row['id']} = JuMP.@constraint(model, {scope}{lhs} {relations[row['relation']]} {rhs})")
        sense = {"max": "Max", "min": "Min"}[self.objective["sense"]]
        expression = math.render(self.tree(self.objective["expression"], f"objective {self.objective['id']!r}"))
        lines.append(f"    JuMP.@objective(model, {sense}, {expression})")
        names = [x["id"] for x in self.decisions] + [r["id"] for r in self.rows]
        lines.append(f"    return (; {', '.join(names)})")
        lines.append("end\n")
        return "\n".join(lines)

    def solution_code(self):
        s = self.struct
        reported = [x for x in self.decisions if x.get("report")]
        for x in reported:
            if len(x["axes"]) > 1:
                raise GenerationError(f"decision {x['id']!r}: a reported decision has at most one axis")
        none = ", ".join(f"{Naming.string(x['id'])} => nothing" for x in reported)
        values = ", ".join(f"{Naming.string(x['id'])} => {self.value_text(x)}" for x in reported)
        groups = ", ".join(f"{Naming.string(r['id'])} => _flat(state.{r['id']})" for r in self.rows if r.get("record"))
        return (f"DskitJuMP.variables(::{s}, state) = Any[{', '.join('state.' + x['id'] for x in reported)}]\n"
                f"function DskitJuMP.solution(::{s}, state, ::DskitJuMP.Setup, at)\n"
                f"    at === nothing && return Dict{{String,Any}}({none})\n"
                f"    return Dict{{String,Any}}({values})\n"
                "end\n"
                f"DskitJuMP.constraint_groups(::{s}, state, ::DskitJuMP.Setup) = Pair{{String,Vector}}[{groups}]\n")

    @staticmethod
    def value_text(decision):
        """Return the Julia that reads one reported decision at the point `at`."""
        whole = decision["domain"] != "real"
        element = "Int(at(v))" if whole else "at(v)"
        if not decision["axes"]:
            return "Int(at(state.%s))" % decision["id"] if whole else f"at(state.{decision['id']})"
        return f"{'Int' if whole else 'Float64'}[{element} for v in state.{decision['id']}]"

    def guard_code(self):
        guards = self.objective.get("guards", [])
        if not guards:
            return ""
        math = self.julia("guard")
        lines = [f"function DskitJuMP.check_outcome(::{self.struct}, outcome, params)"]
        for guard in guards:
            test = math.slack_test(guard) if "slack" in guard else math.render(guard["check"])
            message = f"guard {guard['id']} failed: {guard['definition']}"
            lines.append(f"    {test} ||")
            lines.append(f"        DskitJuMP.refuse(\"solve_failed\", {Naming.string(message)})")
        lines.append("    return nothing")
        lines.append("end\n")
        return "\n".join(lines)


class JuliaEmitter(Emitter):
    """The Julia that mirrors the declaration: state, steps, boundary, programs, conformance."""

    def files(self, declaration):
        """Return the five generated Julia files."""
        self.declaration = declaration
        self.lookup = _Lookup(declaration)
        files = {"state.jl": self.state(), "steps.jl": self.steps(), "boundary.jl": self.boundary(),
                 "program.jl": self.programs(), "conformance.jl": self.conformance()}
        return {name: self.header("#", declaration) + text for name, text in files.items()}

    def tuple(self, items):
        """Return a Julia tuple literal of the given texts."""
        return "(" + ", ".join(items) + ("," if len(items) == 1 else "") + ")"

    # --- state ---------------------------------------------------------------------------

    def row_type(self, fields):
        """Return the Julia NamedTuple type of a row with these fields."""
        return "@NamedTuple{" + ", ".join(f"{f['id']}::{_JULIA_TYPES[f['type']]}" for f in fields) + "}"

    def state_type(self, entry):
        """Return the Julia type of one state symbol."""
        rank = len(entry["axes"])
        element = _STATE_TYPES.get(entry["domain"])
        retention = entry["retention"]
        if retention == "carried":
            return f"Carried{{{element},{rank}}}"
        if retention == "versioned":
            return f"Versioned{{{element},{rank}}}"
        row = self.row_type(entry["fields"])
        if retention == "keyed":
            return f"Keyed{{Tuple{{{', '.join('Int' for _ in entry['key'])}}},{row}}}"
        return f"AppendOnly{{{row}}}"

    def element(self, entry):
        """Return the Julia element type of one state symbol."""
        return _STATE_TYPES.get(entry["domain"]) or self.row_type(entry["fields"])

    def initial(self, entry):
        """Return the Julia expression that builds one state symbol empty or initial."""
        retention = entry["retention"]
        element = self.element(entry)
        if retention == "carried":
            dims = "".join(f", sizes[:{self.lookup.set_of[i]}]" for i in entry["axes"])
            return f"Carried(fill({element}({Naming.number(entry['init'])}){dims}))"
        if retention == "versioned":
            return f"Versioned(Dict{{Int,Array{{{element},{len(entry['axes'])}}}}}())"
        if retention == "keyed":
            key = "Tuple{" + ", ".join("Int" for _ in entry["key"]) + "}"
            return f"Keyed(Dict{{{key},{element}}}())"
        return f"AppendOnly({element}[])"

    def retire(self, entry):
        """Return the Julia constructor of one state's retire rule; `Never()` when it has none."""
        rule = entry.get("retire_when", {})
        slots = dict(rule)
        if "axis" in rule:
            slots["position"] = self.lookup.entries[rule["state"]]["key"].index(rule["axis"]) + 1
        return _RETIRE_JULIA[rule.get("rule")].format(**slots)

    def state(self):
        """Return state.jl: the state struct, its spec table and the initial state."""
        d = self.declaration
        fields = "\n".join(f"    {e['id']}::{self.state_type(e)}" for e in d.state)
        specs = ",\n    ".join(
            f"StateSpec(:{e['id']}, {Naming.camel(e['retention'])}Retention, "
            f"{self.tuple([':' + a for a in e['axes']])}, {self.element(e)}, {self.retire(e)})" for e in d.state)
        inits = ",\n        ".join(self.initial(e) for e in d.state)
        return (f"struct ChainState\n{fields}\nend\n\n"
                f"const STATE = (\n    {specs},\n)\n\n"
                f"function initial_state(sizes::Dict{{Symbol,Int}})\n    return ChainState(\n        {inits},\n    )\nend\n")

    # --- steps ------------------------------------------------------------------------------

    def trigger(self, trigger):
        """Return the Julia constructor of one trigger."""
        return {"every_cutoff": "EveryCutoff()", "at_settlement": "AtSettlement()", "at_solve": "AtSolve()",
                "at_period_start": f"AtPeriodStart(:{trigger.get('period')})"}[trigger["on"]]

    def steps(self):
        """Return steps.jl: the step table and one step! method per Julia step."""
        d = self.declaration
        specs = []
        for step in d.updates:
            reads = self.tuple([f"(:{r['id']}, :{r['at']})" for r in step["reads"]])
            writes = self.tuple([f":{w}" for w in step["writes"]])
            owner = "External()" if step["owner"] == "python" else "Local()"
            specs.append(f"StepSpec(:{step['id']}, {Naming.string(step['label'])}, {Naming.string(step['stage'])}, "
                         f"{self.trigger(step['trigger'])}, {owner}, {reads}, {writes})")
        kernels = {k["id"]: k for k in d.kernels}
        methods = [f"step!(::Val{{:{s['id']}}}, view, tick, env) = {kernels[s['implementation']['ref']]['ref']}(view, tick, env)"
                   for s in d.updates if s["owner"] != "python"]
        return ("const STEPS = (\n    " + ",\n    ".join(specs) + ",\n)\n\n" + "\n".join(methods) + "\n")

    # --- boundary ----------------------------------------------------------------------------

    def boundary(self):
        """Return boundary.jl: the boundary file specs and the whole chain spec."""
        d = self.declaration
        specs = []
        for entry in d.boundary:
            fields = ", ".join(f":{f['id']} => {_JULIA_TYPES[f['type']]}" for f in entry["fields"])
            tables = []
            for f in entry["fields"]:
                if "values" in f:
                    values = ", ".join(f"{Naming.string(v['id'])} => {v['disposition'].capitalize()}()" for v in f["values"])
                    tables.append(f":{f['id']} => Dict{{String,Disposition}}({values})")
            specs.append(f"BoundarySpec(:{entry['id']}, {self.tuple([':' + k for k in entry['keys']])}, "
                         f"{self.tuple([':' + k for k in entry['date_fields']])}, "
                         f"{self.tuple([':' + k for k in entry['bounded_date_fields']])}, "
                         f"({fields},), Dict{{Symbol,Dict{{String,Disposition}}}}({', '.join(tables)}))")
        sizes = ", ".join(f":{k} => {v}" for k, v in d.sizes().items() if type(v) is int)
        limits = ", ".join(f":{k} => {v}" for k, v in d.limits().items())
        return ("const BOUNDARY = (\n    " + ",\n    ".join(specs) + ",\n)\n\n"
                f"const CHAIN = ChainSpec({Naming.string(d.name)}, {Naming.string(d.hash)}, STATE, STEPS, BOUNDARY, "
                f"Dict{{Symbol,Int}}({sizes}), Dict{{Symbol,Int}}({limits}))\n")

    # --- programs -------------------------------------------------------------------------------

    def programs(self):
        """Return program.jl: one JuMP program per objective."""
        d = self.declaration
        programs = [_Program(self.lookup, objective, d.name) for objective in d.objectives]
        registrations = "\n".join(f"    DskitJuMP.register_program!({p.struct}())" for p in programs)
        return ("_flat(x::JuMP.ConstraintRef) = [x]\n_flat(x) = vec(collect(x))\n\n"
                + "\n".join(p.code() for p in programs)
                + f"\nfunction register_declared_programs!()\n{registrations}\n    return nothing\nend\n")

    # --- conformance -----------------------------------------------------------------------------

    def conformance(self):
        """Return conformance.jl: the references, their inputs from a trace, and the declared checks.

        Every input a reference names gets its source from `_TraceInputs` here, at write time; a
        name with no source refuses generation, so no test supplies a value of its own.
        """
        d = self.declaration
        math = _ReferenceAlgebra(self.lookup)
        references, checks = [], []
        for step in d.updates:
            for assign in step["assign"]:
                if assign.get("check") == "elementwise":
                    target = self.conformance_target(assign["target"]["ref"])
                    references.append(self.reference(math, assign))
                    checks.append(f"(:{step['id']}, :{target}, reference_{target})")
        sources = _TraceInputs(self.lookup)
        fields = [f"{name} = {sources.source(*spec)}" for name, spec in math.inputs.items()]
        rows = "".join(f"    rows_{s} = DskitChain.appended_rows(entry, :{s})\n" for s in sources.records)
        labels = ", ".join(Naming.string(s["label"]) for s in d.updates)
        ids = ", ".join(f":{s['id']}" for s in d.updates)
        rules = ", ".join(self.retire(s) for s in d.state)
        kernel_names = ", ".join(
            f"({Naming.string(s['id'])}, {self.kernel_home(s)}, {Naming.string(self.kernel_ref(s).rsplit('.', 1)[-1])})"
            for s in d.updates if s["owner"] != "python")
        programs = "\n".join(
            f"            @test DskitJuMP.param_names({'Declared' + Naming.camel(d.name) + Naming.camel(o['id'])}()) isa Tuple"
            for o in d.objectives)
        return (
            "\n".join(references) + "\n"
            '"""The inputs of every reference at one traced cutoff: its two copies, the rows a record gained, the settings."""\n'
            "function conformance_env(entry, settings)\n"
            f"{rows}"
            f"    return (; {', '.join(fields)})\n"
            "end\n\n"
            '"""Each elementwise assign: the step that makes it, the state it writes and its reference."""\n'
            f"const CONFORMANCE_CHECKS = {self.tuple(checks)}\n\n"
            '"""Every reference against the kernel\'s value at every cutoff of `run.trace`: `(; failures, comparisons)`."""\n'
            "conformance_failures(run) =\n"
            "    DskitChain.check_references(run.trace, STEPS, CONFORMANCE_CHECKS, entry -> conformance_env(entry, run.settings))\n\n"
            "function declared_conformance(run)\n"
            f"    @testset \"declared chain {d.name}\" begin\n"
            f"        @test [s.label for s in STEPS] == [{labels}]\n"
            f"        @test [s.id for s in STEPS] == [{ids}]\n"
            "        @test [(tick.next, s.id) for tick in run.ticks for s in STEPS if s.owner isa Local && DskitChain.fires(s.trigger, tick)] == run.log\n"
            f"        for (step, home, name) in ({kernel_names},)\n"
            "            @test isdefined(home, Symbol(name))\n"
            "        end\n"
            f"        @test [s.retire for s in STATE] == [{rules}]\n"
            "        @test conformance_failures(run).failures == String[]\n"
            "        @testset \"programs\" begin\n"
            f"{programs}\n"
            "        end\n"
            "    end\n"
            "end\n")

    def conformance_target(self, name):
        """Return the state an elementwise assign writes; only a carried or versioned one can be compared."""
        if self.lookup.entries.get(name, {}).get("retention") not in ("carried", "versioned"):
            raise GenerationError(f"conformance: assign target {name!r} is not a carried or versioned state")
        return name

    def kernel_home(self, step):
        """Return the Julia module expression a step's kernel lives in (`run.kernels` when unqualified)."""
        ref = self.kernel_ref(step)
        return ref.rsplit(".", 1)[0] if "." in ref else "run.kernels"

    def kernel_ref(self, step):
        """Return the Julia name of the kernel one step runs."""
        return next(k["ref"] for k in self.declaration.kernels if k["id"] == step["implementation"]["ref"])

    @staticmethod
    def reference(math, assign):
        """Return the Julia reference function of one elementwise assign, rendered by `math`."""
        target = assign["target"]
        args = "".join(", " + index for index in target.get("at", []))
        return f"reference_{target['ref']}(env{args}) = {math.render(assign['value'])}\n"


class _ReferenceAlgebra(_JuliaAlgebra):
    """Render a conformance reference over `env` and record each input it names, in first-use order.

    `inputs` maps the name in `env` to ``(kind, id, when)``: kind is a section, or ``size``.
    """

    def __init__(self, lookup):
        super().__init__(lookup, {"given": "env.", "param": "env.", "derived": "env.", "size": "env.size_",
                                  "decisions": "", "state": "env."})
        self.inputs = {}

    def reference(self, name, index_text, when):
        kind = self.lookup.kinds[name]
        self.inputs.setdefault(f"{name}_{when}" if kind == "state" else name, (kind, name, when))
        return super().reference(name, index_text, when)

    def sized(self, set_id):
        self.inputs.setdefault("size_" + set_id, ("size", set_id, None))

    def on_size(self, node):
        self.sized(node["size"])
        return super().on_size(node)

    def generator(self, node, body):
        for index in node["over"]:
            self.sized(self.lookup.set_of[index])
        return super().generator(node, body)


class _TraceInputs:
    """Where each input of a conformance reference comes from at one traced cutoff.

    A carried state at cut or next comes from that copy. A given that is a column of a record comes
    from the rows the record gained at the cutoff, and the set those rows index is sized by their
    count. Any other given comes from the run settings by its id; a set of fixed size is that size.
    Anything else has no source in a trace and refuses generation.
    """

    def __init__(self, lookup):
        self.lookup = lookup
        self.records = []
        self.row_sets = {lookup.set_of[g["axes"][0]]: g["column"]["state"]
                         for g in lookup.declaration.given if "column" in g}

    def source(self, kind, name, when):
        """Return the Julia expression of one input, by its kind."""
        return getattr(self, "from_" + kind)(name, when)

    def rows(self, state):
        if state not in self.records:
            self.records.append(state)
        return f"rows_{state}"

    def from_state(self, name, when):
        if self.lookup.entries[name]["retention"] != "carried":
            raise GenerationError(f"conformance: state {name!r} read at {when} has no source in a trace; "
                                  "a reference reads carried state only")
        return f"entry.{when}.{name}.values"

    def from_given(self, name, when):
        entry = self.lookup.entries[name]
        if "column" in entry:
            return f"[r.{entry['column']['field']} for r in {self.rows(entry['column']['state'])}]"
        if any(self.lookup.set_of[index] in self.row_sets for index in entry["axes"]):
            raise GenerationError(f"conformance: given {name!r} is over the rows of a record but is no column "
                                  "of it, so a trace has no source for it")
        return f"settings.{name}"

    def from_derived(self, name, when):
        raise GenerationError(f"conformance: derived {name!r} has no source in a trace")

    def from_size(self, set_id, when):
        size = self.lookup.sets[set_id].get("size")
        if type(size) is int:
            return str(size)
        if set_id in self.row_sets:
            return f"length({self.rows(self.row_sets[set_id])})"
        raise GenerationError(f"conformance: set {set_id!r} has no size in a trace")


class FormulationBuild:
    """Generate, write and check the files of every emitter for one declaration."""

    def __init__(self, declaration, emitters):
        self.declaration = declaration
        self.emitters = emitters

    def files(self):
        """``{emitter name: {file name: text}}``."""
        return {name: emitter.files(self.declaration) for name, emitter in self.emitters.items()}

    def write(self, directories):
        """Write every file under its emitter's directory."""
        for name, files in self.files().items():
            target = Path(directories[name])
            target.mkdir(parents=True, exist_ok=True)
            for file_name, text in files.items():
                (target / file_name).write_bytes(text.encode("utf-8"))

    def check(self, directories):
        """Names (``emitter/file``) of every file that differs byte for byte or is missing."""
        different = []
        for name, files in self.files().items():
            for file_name, text in files.items():
                path = Path(directories[name]) / file_name
                if not path.is_file() or path.read_bytes() != text.encode("utf-8"):
                    different.append(f"{name}/{file_name}")
        return different


def _main(argv=None):
    """Write or check the generated files of one declaration."""
    parser = argparse.ArgumentParser(description="Generate the LaTeX and Julia of a version 2 declaration.")
    parser.add_argument("verb", choices=("write", "check"))
    parser.add_argument("declaration", metavar="DECL")
    parser.add_argument("--tex", required=True, metavar="DIR")
    parser.add_argument("--julia", required=True, metavar="DIR")
    args = parser.parse_args(argv)
    try:
        build = FormulationBuild(load_declaration(args.declaration),
                                 {"tex": TexEmitter(), "julia": JuliaEmitter()})
        directories = {"tex": args.tex, "julia": args.julia}
        if args.verb == "write":
            build.write(directories)
            return 0
        different = build.check(directories)
    except (OSError, ValueError, ConfigError) as exc:
        print(f"Could not {args.verb} {args.declaration}\n{exc}", file=sys.stderr)
        return 1
    for name in different:
        print(f"differs: {name}", file=sys.stderr)
    return 1 if different else 0


if __name__ == "__main__":
    raise SystemExit(_main())
