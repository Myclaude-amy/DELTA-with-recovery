from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Sequence, Set, Tuple, Union

Atom = Tuple[str, ...]
SExp = Union[str, list]

_UNSUPPORTED = {"forall", "exists", "when", "or", "imply"}


class PDDLParseError(Exception):
    pass


class UnsupportedPDDL(PDDLParseError):
    pass


@dataclass(frozen=True)
class Literal:
    positive: bool
    atom: Atom


@dataclass
class Action:
    name: str
    params: List[Tuple[str, str]]
    pre: List[Literal]
    add: List[Atom]
    delete: List[Atom]


@dataclass
class Domain:
    name: str
    types: List[str]
    predicates: Dict[str, int]
    actions: Dict[str, Action]


@dataclass
class Problem:
    name: str
    domain: str
    objects: Dict[str, str]
    init: Set[Atom]
    goal: List[Literal]


# ---------------------------------------------------------------- s-exprs

def _tokenize(text: str) -> List[str]:
    text = re.sub(r";[^\n]*", "", text).lower()
    text = text.replace("(", " ( ").replace(")", " ) ")
    return text.split()


def _read_sexp(tokens: List[str], pos: int = 0) -> Tuple[SExp, int]:
    if pos >= len(tokens):
        raise PDDLParseError("unexpected end of input")
    tok = tokens[pos]
    if tok == ")":
        raise PDDLParseError("unexpected ')'")
    if tok != "(":
        return tok, pos + 1
    out: list = []
    pos += 1
    while True:
        if pos >= len(tokens):
            raise PDDLParseError("unbalanced parentheses")
        if tokens[pos] == ")":
            return out, pos + 1
        item, pos = _read_sexp(tokens, pos)
        out.append(item)


def _parse_text(text: str) -> SExp:
    tokens = _tokenize(text)
    sexp, pos = _read_sexp(tokens, 0)
    if pos != len(tokens):
        raise PDDLParseError("trailing tokens after top-level expression")
    return sexp


def _check_supported(sexp: SExp) -> None:
    if isinstance(sexp, str):
        if sexp in _UNSUPPORTED:
            raise UnsupportedPDDL("unsupported construct: %s" % sexp)
        return
    for item in sexp:
        _check_supported(item)


def _name(sec: list, what: str) -> str:
    if len(sec) < 2 or not isinstance(sec[1], str):
        raise PDDLParseError("bad %s section: %r" % (what, sec))
    return sec[1]


def _typed_list(items: Sequence[SExp]) -> List[Tuple[str, str]]:
    """Parse `a b - t c` into [(a,t),(b,t),(c,object)]."""
    if isinstance(items, str):
        raise PDDLParseError("expected a list, got %r" % (items,))
    out: List[Tuple[str, str]] = []
    pending: List[str] = []
    i = 0
    while i < len(items):
        it = items[i]
        if not isinstance(it, str):
            raise PDDLParseError("unexpected list in typed list: %r" % (it,))
        if it == "-":
            if i + 1 >= len(items) or not isinstance(items[i + 1], str):
                raise PDDLParseError("missing type after '-'")
            out.extend((n, items[i + 1]) for n in pending)
            pending = []
            i += 2
            continue
        pending.append(it)
        i += 1
    out.extend((n, "object") for n in pending)
    return out


def _atom(sexp: SExp) -> Atom:
    if not isinstance(sexp, list) or not sexp or not all(isinstance(x, str) for x in sexp):
        raise PDDLParseError("bad atom: %r" % (sexp,))
    return tuple(sexp)


def _literals(sexp: SExp) -> List[Literal]:
    """Flatten and/not/atom into literals."""
    if isinstance(sexp, list) and not sexp:
        return []
    if not isinstance(sexp, list):
        raise PDDLParseError("bad formula: %r" % (sexp,))
    head = sexp[0]
    if head == "and":
        out: List[Literal] = []
        for sub in sexp[1:]:
            out.extend(_literals(sub))
        return out
    if head == "not":
        if len(sexp) != 2:
            raise PDDLParseError("bad not: %r" % (sexp,))
        return [Literal(False, _atom(sexp[1]))]
    if head in _UNSUPPORTED:
        raise UnsupportedPDDL("unsupported construct: %s" % head)
    return [Literal(True, _atom(sexp))]


# ---------------------------------------------------------------- domain

def _parse_action(body: list) -> Action:
    name = _name(body, "action")
    params: List[Tuple[str, str]] = []
    pre: List[Literal] = []
    eff: List[Literal] = []
    i = 2
    while i + 1 < len(body):
        key, val = body[i], body[i + 1]
        if key in (":parameters", ":precondition", ":effect") and not isinstance(val, list):
            raise PDDLParseError("bad %s in action %s" % (key, name))
        if key == ":parameters":
            params = _typed_list(val)
        elif key == ":precondition":
            pre = _literals(val)
        elif key == ":effect":
            eff = _literals(val)
        i += 2
    return Action(
        name=name, params=params, pre=pre,
        add=[l.atom for l in eff if l.positive],
        delete=[l.atom for l in eff if not l.positive])


def parse_domain(text: str) -> Domain:
    sexp = _parse_text(text)
    _check_supported(sexp)
    if not isinstance(sexp, list) or len(sexp) < 2 or sexp[0] != "define":
        raise PDDLParseError("not a domain definition")
    name = ""
    types: List[str] = []
    predicates: Dict[str, int] = {}
    actions: Dict[str, Action] = {}
    for sec in sexp[1:]:
        if not isinstance(sec, list) or not sec:
            continue
        head = sec[0]
        if head == "domain":
            name = _name(sec, "domain")
        elif head == ":types":
            types = [n for n, _ in _typed_list(sec[1:])]
        elif head == ":predicates":
            for p in sec[1:]:
                if not isinstance(p, list) or not p or not isinstance(p[0], str):
                    raise PDDLParseError("bad predicate: %r" % (p,))
                predicates[p[0]] = len(_typed_list(p[1:]))
        elif head == ":action":
            act = _parse_action(sec)
            actions[act.name] = act
    return Domain(name=name, types=types, predicates=predicates, actions=actions)


# ---------------------------------------------------------------- problem

def parse_goal(text: str) -> List[Literal]:
    sexp = _parse_text(text)
    _check_supported(sexp)
    if isinstance(sexp, list) and sexp and sexp[0] == ":goal":
        if len(sexp) != 2:
            raise PDDLParseError("bad :goal")
        sexp = sexp[1]
    return _literals(sexp)


def parse_problem(text: str) -> Problem:
    sexp = _parse_text(text)
    _check_supported(sexp)
    if not isinstance(sexp, list) or len(sexp) < 2 or sexp[0] != "define":
        raise PDDLParseError("not a problem definition")
    name = domain = ""
    objects: Dict[str, str] = {}
    init: Set[Atom] = set()
    goal: List[Literal] = []
    for sec in sexp[1:]:
        if not isinstance(sec, list) or not sec:
            continue
        head = sec[0]
        if head == "problem":
            name = _name(sec, "problem")
        elif head == ":domain":
            domain = _name(sec, ":domain")
        elif head == ":objects":
            objects = dict(_typed_list(sec[1:]))
        elif head == ":init":
            for a in sec[1:]:
                init.add(_atom(a))
        elif head == ":goal":
            if len(sec) > 2:
                raise PDDLParseError("bad :goal")
            goal = _literals(sec[1]) if len(sec) > 1 else []
    return Problem(name=name, domain=domain, objects=objects, init=init, goal=goal)


def _fmt_atom(atom: Atom) -> str:
    return "(" + " ".join(atom) + ")"


def _fmt_literal(lit: Literal) -> str:
    return _fmt_atom(lit.atom) if lit.positive else "(not %s)" % _fmt_atom(lit.atom)


def render_problem(p: Problem) -> str:
    by_type: Dict[str, List[str]] = {}
    for obj, typ in p.objects.items():
        by_type.setdefault(typ, []).append(obj)
    lines = ["(define (problem %s)" % p.name,
             "    (:domain %s)" % p.domain,
             "",
             "    ; Begin objects",
             "    (:objects"]
    for typ in sorted(by_type):
        lines.append("        %s - %s" % (" ".join(sorted(by_type[typ])), typ))
    lines += ["    )",
              "    ; End objects",
              "",
              "    ; Begin init",
              "    (:init"]
    for atom in sorted(p.init):
        lines.append("        " + _fmt_atom(atom))
    lines += ["    )",
              "    ; End init",
              "",
              "    ; Begin goal",
              "    (:goal",
              "        (and"]
    for lit in p.goal:
        lines.append("            " + _fmt_literal(lit))
    lines += ["        )",
              "    )",
              "    ; End goal",
              ")"]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- state ops

def ground(action: Action, args: Sequence[str]
           ) -> Tuple[List[Literal], List[Atom], List[Atom]]:
    if len(args) != len(action.params):
        raise ValueError("action %s expects %d args, got %d"
                         % (action.name, len(action.params), len(args)))
    sub = {p[0]: a for p, a in zip(action.params, args)}

    def g(atom: Atom) -> Atom:
        return tuple(sub.get(t, t) for t in atom)

    pre = [Literal(l.positive, g(l.atom)) for l in action.pre]
    return pre, [g(a) for a in action.add], [g(a) for a in action.delete]


def unmet(literals: Sequence[Literal], state: Set[Atom]) -> List[Literal]:
    return [l for l in literals if (l.atom in state) != l.positive]


def apply(action: Action, args: Sequence[str], state: Set[Atom]) -> Set[Atom]:
    _, add, delete = ground(action, args)
    new = set(state)
    new.difference_update(delete)
    new.update(add)
    return new


def parse_action_str(s: str) -> Tuple[str, List[str]]:
    s = s.strip().lower()
    if s.startswith("("):
        toks = _tokenize(s)
        sexp, _ = _read_sexp(toks, 0)
        if not isinstance(sexp, list) or not sexp or not all(isinstance(x, str) for x in sexp):
            raise PDDLParseError("bad action string: %r" % s)
        return sexp[0], list(sexp[1:])
    m = re.match(r"^([^\s(]+)\s*\((.*)\)$", s)
    if not m:
        raise PDDLParseError("bad action string: %r" % s)
    args = [a.split(":")[0].strip() for a in m.group(2).split(",") if a.strip()]
    return m.group(1), args
