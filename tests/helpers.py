from __future__ import annotations

# Shared builders for closed-loop controller tests (mini fixtures + fakes).

import json
import os
from typing import Callable, Optional, Sequence, Set, Tuple

from closed_loop.executor import Executor
from closed_loop.llm_client import FakeLLM
from closed_loop.naming import NameMap
from closed_loop.observer import observe
from closed_loop.pddl_io import Atom, Problem, parse_domain, parse_goal, parse_problem
from closed_loop.planning import BFSPlanner, PlanResult
from closed_loop.recovery import EpisodeContext
from sim.fake_sim import FakeSim

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tests", "fixtures")
DOM = os.path.join(ROOT, "data", "pddl", "domain")

# static "item_is_*" type predicates of the reference domains -> THOR objectTypes
_TYPE_PREDICATES = {
    "item_is_dining_table": {"DiningTable"},
    "item_is_sink": {"SinkBasin"},
    "item_is_rubbish_bin": {"GarbageCan"},
    "item_is_laundry_target": {"LaundryHamper"},
}


def domain_text(domain: str) -> str:
    with open(os.path.join(DOM, "%s_domain.pddl" % domain)) as f:
        return f.read()


def make_sim() -> FakeSim:
    with open(os.path.join(FIX, "mini_house.json")) as f:
        house = json.load(f)
    with open(os.path.join(FIX, "mini_metadata.json")) as f:
        meta = json.load(f)
    return FakeSim(house, meta)


def static_facts(sim, names: NameMap, predicates) -> Set[Atom]:
    facts = set()  # type: Set[Atom]
    for a, b in sim.neighbors():
        facts.add(("neighbor", a, b))
    for o in sim.objects():
        n = names.to_pddl(o["objectId"])
        if o.get("pickupable"):
            facts.add(("item_pickable", n))
            facts.add(("item_accessible", n))
        if o.get("openable"):
            facts.add(("item_openable", n))
        for pred, types in _TYPE_PREDICATES.items():
            if o["objectType"] in types:
                facts.add((pred, n))
    return {f for f in facts if f[0] in predicates}


def make_context(domain: str = "thor_dining", subgoals: Sequence[str] = (),
                 llm_responses: Sequence[str] = (),
                 fails: Sequence[Tuple[str, int, str]] = (),
                 llm_domain_text: Optional[str] = None,
                 edit_init: Optional[Callable[[Set[Atom]], Set[Atom]]] = None,
                 gt_goal: Optional[str] = None,
                 goal_nl: str = "test goal") -> EpisodeContext:
    """EpisodeContext over the mini fixture; the reference domain doubles as
    the LLM domain unless ``llm_domain_text`` is given. The problem init is
    observe() + reference static facts, optionally edited by ``edit_init``."""
    ref_text = domain_text(domain)
    ref = parse_domain(ref_text)
    sim = make_sim()
    names = NameMap(sim.objects(), [r.name for r in sim.rooms()])
    for action, times, error in fails:
        sim.inject_failure(action, times, error)
    init = observe(sim, names) | static_facts(sim, names, ref.predicates)
    init = {a for a in init if a[0] in ref.predicates}
    if edit_init is not None:
        init = edit_init(init)
    objects = {"robot": "agent"}
    for n in names.names():
        objects[n] = "room" if names.type_of(n) == "room" else "item"
    problem = Problem(name="test", domain=ref.name, objects=objects, init=init, goal=[])
    subgoals = list(subgoals)
    if gt_goal is None:
        gt = []
        for sg in subgoals:
            gt.extend(parse_goal(sg))
    else:
        gt = parse_goal(gt_goal)
    return EpisodeContext(
        sim=sim, executor=Executor(sim, names, sim.rooms()), names=names,
        planner=BFSPlanner(), llm=FakeLLM(list(llm_responses)),
        llm_domain_text=llm_domain_text if llm_domain_text is not None else ref_text,
        ref_domain=ref, problem=problem, subgoals=subgoals, goal_nl=goal_nl,
        gt_goal=gt, log=[])


class StrictPlanner:
    """BFSPlanner that, like Fast Downward via pddlgym, rejects a problem whose
    :init/:goal mentions an object missing from :objects (exit code 4)."""

    def __init__(self) -> None:
        self.inner = BFSPlanner()

    def solve(self, domain_text: str, problem_text: str, max_time: float = 60.0) -> PlanResult:
        problem = parse_problem(problem_text)
        for atom in list(problem.init) + [l.atom for l in problem.goal]:
            for arg in atom[1:]:
                if arg not in problem.objects:
                    return PlanResult(None, 4, "Argument %s not in params" % arg)
        return self.inner.solve(domain_text, problem_text, max_time)


class FakeChainModel:
    """Model-interface fake (llm/llm.py): canned responses in order, records prompts."""

    def __init__(self, responses) -> None:
        self.responses = list(responses)
        self.prompts = []  # type: list
        self.chain = []  # type: list
        self.resets = 0

    def reset(self) -> None:
        self.chain = []
        self.resets += 1

    def init_prompt_chain(self, content, prompt) -> None:
        assert not self.chain, "chain must be empty"
        self.chain = [("system", content), ("user", prompt)]
        self.prompts.append(prompt)

    def update_prompt_chain(self, content, prompt) -> None:
        self.chain.append(("user", prompt))
        self.prompts.append(prompt)

    def update_prompt_chain_w_response(self, response) -> None:
        self.chain.append(("assistant", response))

    def query_msg_chain(self) -> str:
        return self.responses.pop(0)

    def count_tokens(self, s) -> int:
        return len(s.split())
