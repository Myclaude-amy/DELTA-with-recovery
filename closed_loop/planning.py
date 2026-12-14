from __future__ import annotations

import itertools
import os
import re
import tempfile
import time as _time
from collections import deque
from dataclasses import dataclass
from typing import Dict, FrozenSet, List, Optional, Tuple

try:
    from typing import Protocol
except ImportError:  # Python 3.7
    Protocol = object  # type: ignore

from closed_loop.pddl_io import (
    Atom, Domain, Literal, PDDLParseError, Problem, ground, parse_domain, parse_problem,
)


@dataclass
class PlanResult:
    plan: Optional[List[str]]
    exit_code: int  # 1 ok, 2 unsolvable/other, 3 timeout, 4 bad args, 5 undefined predicate, 6 write error
    err_msg: str = ""
    time: float = 0.0


class Planner(Protocol):
    def solve(self, domain_text: str, problem_text: str, max_time: float) -> PlanResult:
        ...


def _check_atoms(domain: Domain, problem: Problem) -> Optional[str]:
    atoms = list(problem.init) + [l.atom for l in problem.goal]
    for atom in atoms:
        pred = atom[0]
        if pred not in domain.predicates:
            return "Undeclared predicate: %s" % pred
        if len(atom) - 1 != domain.predicates[pred]:
            return "Predicate %s expects %d args, got %d" % (
                pred, domain.predicates[pred], len(atom) - 1)
    return None


def _type_ok(obj_type: str, param_type: str) -> bool:
    return param_type == "object" or obj_type == param_type


class BFSPlanner:
    """Pure-Python breadth-first planner for tests."""

    def __init__(self, max_states: int = 200000):
        self.max_states = max_states

    def solve(self, domain_text: str, problem_text: str, max_time: float = 60.0) -> PlanResult:
        start = _time.time()
        try:
            domain = parse_domain(domain_text)
            problem = parse_problem(problem_text)
        except PDDLParseError as e:
            return PlanResult(None, 5, str(e), _time.time() - start)
        msg = _check_atoms(domain, problem)
        if msg:
            return PlanResult(None, 5, msg, _time.time() - start)

        grounded: List[Tuple[str, List[Literal], FrozenSet[Atom], FrozenSet[Atom]]] = []
        for act in domain.actions.values():
            cands = [[o for o, t in problem.objects.items() if _type_ok(t, pt)]
                     for _, pt in act.params]
            for args in itertools.product(*cands):
                pre, add, dele = ground(act, args)
                grounded.append(("(%s)" % " ".join((act.name,) + tuple(args)),
                                 pre, frozenset(add), frozenset(dele)))

        init = frozenset(problem.init)

        # delete-relaxed reachability: cheap proof of unsolvability
        reach = set(init)
        changed = True
        while changed:
            changed = False
            for _, pre, add, _d in grounded:
                if add <= reach:
                    continue
                if all(l.atom in reach for l in pre if l.positive):
                    reach |= add
                    changed = True
        if any(l.positive and l.atom not in reach for l in problem.goal):
            return PlanResult(None, 2, "goal unreachable (relaxed)", _time.time() - start)

        def goal_met(s: FrozenSet[Atom]) -> bool:
            return all((l.atom in s) == l.positive for l in problem.goal)

        parents: Dict[FrozenSet[Atom], Optional[Tuple[FrozenSet[Atom], str]]] = {init: None}
        queue = deque([init])
        while queue:
            if _time.time() - start > max_time or len(parents) > self.max_states:
                return PlanResult(None, 3, "search limit reached", _time.time() - start)
            s = queue.popleft()
            if goal_met(s):
                return PlanResult(self._path(parents, s), 1, "", _time.time() - start)
            for name, pre, add, dele in grounded:
                if any((l.atom in s) != l.positive for l in pre):
                    continue
                n = (s - dele) | add
                if n not in parents:
                    parents[n] = (s, name)
                    queue.append(n)
        return PlanResult(None, 2, "no plan found", _time.time() - start)

    @staticmethod
    def _path(parents, goal_state) -> List[str]:
        plan: List[str] = []
        cur = goal_state
        while parents[cur] is not None:
            prev, step = parents[cur]
            plan.append(step)
            cur = prev
        plan.reverse()
        return plan


class FDPlanner:
    """Fast Downward through pddlgym; needs the GPU machine's environment."""

    def __init__(self, domain_prefix: str = "cl"):
        self.domain_prefix = domain_prefix

    def solve(self, domain_text: str, problem_text: str, max_time: float = 120.0) -> PlanResult:
        start = _time.time()
        import pddlgym  # noqa: F401  (lazy: not available in test container)
        from pddlgym_planners.fd import FD
        import planner as dp  # DELTA's planner.py: export/register helpers

        m = re.search(r"\(\s*domain\s+([^\s()]+)\s*\)", domain_text, re.I)
        if not m:
            return PlanResult(None, 5, "domain name not found", 0.0)
        name = self.domain_prefix + m.group(1).lower()
        dom_text = domain_text[:m.start(1)] + name + domain_text[m.end(1):]
        prob_text = re.sub(r"(\(\s*:domain\s+)[^\s()]+", lambda mm: mm.group(1) + name,
                           problem_text, count=1, flags=re.I)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                dpath = os.path.join(tmp, "domain.pddl")
                ppath = os.path.join(tmp, "problem.pddl")
                with open(dpath, "w") as f:
                    f.write(dom_text)
                with open(ppath, "w") as f:
                    f.write(prob_text)
                dp.export_domain_to_pddlgym(name, dpath)
                dp.export_problem_to_pddlgym(name, ppath, 0, clear_dir=True)
            dp.register_new_pddlgym_env(name)
        except OSError as e:
            return PlanResult(None, 6, str(e), _time.time() - start)

        env_id = "PDDLEnv{}-v0".format(name.capitalize())
        try:
            self._ensure_registered(dp, pddlgym, name, env_id)
            env = pddlgym.make(env_id)
            env.fix_problem_index(0)
            state, _ = env.reset()
            fd = FD()
        except Exception as err:  # setup failure, not "unsolvable"
            return PlanResult(None, 6, "env setup failed: %s" % err, _time.time() - start)
        try:
            plan = fd(env.domain, state, timeout=max_time)
            return PlanResult([p.pddl_str() for p in plan], 1, "", _time.time() - start)
        except Exception as err:  # classification mirrors planner.query_pddlgym
            msg = str(err)
            if "Planning timed out" in msg:
                code = 3
            elif "Argument" in msg and "not in params" in msg:
                code = 4
            elif "Undeclared predicate" in msg or ("Predicate" in msg and "not defined" in msg):
                code = 5
            else:
                code = 2
            return PlanResult(None, code, msg, _time.time() - start)

    @staticmethod
    def _ensure_registered(dp, pddlgym, name: str, env_id: str) -> None:
        """register_new_pddlgym_env only edits __init__.py on disk; register in-process too."""
        try:
            from gym.envs.registration import register, registry
        except ImportError:
            from gymnasium.envs.registration import register, registry  # type: ignore
        try:
            if env_id in registry:
                return
        except TypeError:
            pass
        base = dp.PDDLGYM_PATH
        register(
            id=env_id,
            entry_point="pddlgym.core:PDDLEnv",
            kwargs=dict(domain_file=os.path.join(base, "pddl", "%s.pddl" % name),
                        problem_dir=os.path.join(base, "pddl", name) + "/",
                        operators_as_actions=True, dynamic_action_space=True))
