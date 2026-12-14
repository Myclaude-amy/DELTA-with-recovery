from __future__ import annotations

from enum import Enum
from typing import List, Set

from closed_loop.executor import ActionOutcome
from closed_loop.observer import OBSERVED_PREDICATES
from closed_loop.pddl_io import Atom, Domain, Literal, ground, parse_action_str, unmet


class FailureType(Enum):
    EXECUTION = "execution"
    INFEASIBLE = "infeasible"
    PDDL_ERROR = "pddl_error"
    DOMAIN_MISMATCH = "domain_mismatch"


def classify_plan_failure(exit_code: int) -> FailureType:
    """2, 3 -> INFEASIBLE; 4, 5, 6 and any other unknown non-success code
    -> PDDL_ERROR. Exit code 1 means success and must not be classified
    (ValueError)."""
    if exit_code == 1:
        raise ValueError("exit code 1 is success; nothing to classify")
    if exit_code in (2, 3):
        return FailureType.INFEASIBLE
    return FailureType.PDDL_ERROR


def goal_unmet(goal: List[Literal], observed: Set[Atom],
               believed: Set[Atom]) -> List[Literal]:
    """Unmet literals in input order. Observable predicates are judged on
    the observed state, all others on the believed state."""
    out = []
    for lit in goal:
        state = observed if lit.atom[0] in OBSERVED_PREDICATES else believed
        if not unmet([lit], state):
            continue
        out.append(lit)
    return out


def _fmt(lit: Literal) -> str:
    a = "(%s)" % " ".join(lit.atom)
    return a if lit.positive else "(not %s)" % a


def explicit_cause(outcome: ActionOutcome, llm_domain: Domain,
                   observed: Set[Atom]) -> str:
    try:
        name, args = parse_action_str(outcome.pddl_action)
        action = llm_domain.actions[name]
        pre, _, _ = ground(action, args)
    except Exception:
        return outcome.thor_error
    bad = unmet(pre, observed)
    if not bad:
        return outcome.thor_error
    return "%s; unmet preconditions: %s" % (outcome.thor_error,
                                            ", ".join(_fmt(l) for l in bad))
