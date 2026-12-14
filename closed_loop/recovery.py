from __future__ import annotations

# Tiered closed-loop recovery controller (spec §6.5, the main method).
#
# Each subgoal is planned on the *believed* state, executed in the simulator,
# and verified against observations. On failure the controller escalates:
#
# * L1 retry  - re-run the failed action at the next approach pose
#   (``max_retries`` per failing action, no LLM);
# * L2 replan - sync ``:init`` with the observed state and re-plan the same
#   subgoal (``max_replans`` per subgoal, no LLM);
# * L3 re-decompose - CAPE-style corrective prompt asking the LLM for a new
#   list of remaining subgoals (``max_redecomp`` per episode).
#
# A disabled or exhausted tier escalates to the next enabled one; when none is
# left the episode fails. Planner and LLM exceptions are turned into failures
# of the step that raised them. Simulator/executor/observer exceptions are
# infrastructure failures, not method failures: the episode is aborted at once
# and ``run_closed_loop`` raises ``InfraError`` after logging the final state
# (the entry point skips the episode and restarts the simulator).
#
# Bound: a subgoal is planned at most ``max_replans + 1`` times, each plan is
# finite and each step runs at most ``max_retries + 1`` times; the subgoal list
# is finite and only L3 (at most ``max_redecomp`` times) can replace it.

import time
import traceback
from dataclasses import dataclass, field
from typing import Callable, Dict, FrozenSet, List, Optional, Set

from closed_loop.episodes import static_facts
from closed_loop.executor import ActionOutcome, Executor, check_alignment
from closed_loop.naming import NameMap
from closed_loop.observer import observe, sync_init
from closed_loop.pddl_io import (
    Atom, Domain, Literal, Problem, apply, parse_action_str, parse_domain, parse_goal,
    parse_problem, render_problem,
)
from closed_loop.planning import Planner, PlanResult
from closed_loop.prompts import FeedbackLevel, failure_text, parse_replan, replan_prompt
from closed_loop.verifier import FailureType, classify_plan_failure, explicit_cause, goal_unmet

# executor errors that L1/L2 cannot fix: the problem/plan names something the
# simulator does not know (LLM-invented object) -> PDDL error, straight to L3
PROBLEM_ERRORS = ("unknown object", "unparseable action")
_UNTRANSLATABLE = "untranslatable action"
# synthetic exit code logged when the planner itself raised
_PLANNER_EXCEPTION = -1
# fixed agent name (Global Constraints) and the reference domains' item type
AGENT = "robot"
ITEM_TYPE = "item"


@dataclass
class RecoveryConfig:
    tiers: FrozenSet[int] = frozenset({1, 2, 3})
    max_retries: int = 2
    max_replans: int = 2
    max_redecomp: int = 3
    feedback: FeedbackLevel = FeedbackLevel.EXPLICIT
    few_shot: bool = True
    plan_time: float = 60.0


@dataclass
class EpisodeContext:
    sim: object
    executor: Executor
    names: NameMap
    planner: Planner
    llm: object
    llm_domain_text: str
    ref_domain: Domain
    problem: Problem
    subgoals: List[str]
    goal_nl: str
    gt_goal: List[Literal]
    log: List[dict]


@dataclass
class EpisodeResult:
    success: bool = False
    domain_error: bool = False
    subgoals_total: int = 0
    subgoals_completed: int = 0
    failures: Dict[str, int] = field(default_factory=dict)
    tier_triggered: Dict[int, int] = field(default_factory=dict)
    tier_succeeded: Dict[int, int] = field(default_factory=dict)
    llm_calls: int = 0
    llm_tokens: int = 0
    llm_seconds: float = 0.0
    plan_seconds: float = 0.0
    actions_executed: int = 0
    all_actions_succeeded: bool = True


@dataclass
class _Failure:
    """What failed, in the terms the L3 prompt needs."""
    type: FailureType
    action_name: str
    objects: List[str]
    cause: str
    outcome: Optional[ActionOutcome] = None


class DomainError(Exception):
    """Plan uses an action the executor cannot translate (no domain repair)."""


class InfraError(Exception):
    """The simulator, executor or observer raised: the episode cannot be scored."""


def fmt_atom(atom: Atom) -> str:
    return "(" + " ".join(atom) + ")"


def _fmt_lit(lit: Literal) -> str:
    return fmt_atom(lit.atom) if lit.positive else "(not %s)" % fmt_atom(lit.atom)


def inc(d: Dict, key, n: int = 1) -> None:
    d[key] = d.get(key, 0) + n


def _compact(sg: str) -> str:
    return " ".join(sg.split())


def _predicates_text(domain_text: str, domain: Domain) -> str:
    """The domain's (:predicates ...) section verbatim, else a rendering."""
    low = domain_text.lower()
    start = low.find("(:predicates")
    if start >= 0:
        depth = 0
        for i in range(start, len(domain_text)):
            if domain_text[i] == "(":
                depth += 1
            elif domain_text[i] == ")":
                depth -= 1
                if depth == 0:
                    return domain_text[start:i + 1]
    return "\n".join("(%s%s)" % (p, "".join(" ?x%d" % k for k in range(1, n + 1)))
                     for p, n in sorted(domain.predicates.items()))


class Controller:
    def __init__(self, ctx: EpisodeContext, cfg: RecoveryConfig, llm_domain: Domain):
        self.ctx = ctx
        self.cfg = cfg
        self.dom = llm_domain
        self.res = EpisodeResult()
        self.believed = set(ctx.problem.init)  # type: Set[Atom]
        self.replans = 0      # L2 count, per subgoal
        self.redecomp = 0     # L3 count, per episode
        self.recovery = True  # baselines set False: failures are logged tier=0
        self.infra = None  # type: Optional[str]   # set by infra_fail

    # ------------------------------------------------------------ helpers
    def log(self, event: str, **kw) -> None:
        d = {"event": event}
        d.update(kw)
        self.ctx.log.append(d)

    def l2_available(self) -> bool:
        return 2 in self.cfg.tiers and self.replans < self.cfg.max_replans

    def l3_available(self) -> bool:
        return 3 in self.cfg.tiers and self.redecomp < self.cfg.max_redecomp

    def record_failure(self, ftype: FailureType, allow_l1: bool, allow_l2: bool) -> int:
        """Count one detected failure; log it with the first tier that will
        handle it (0 = none left, the episode fails)."""
        tier = 0
        if not self.recovery:
            pass
        elif ftype is FailureType.EXECUTION and allow_l1 and 1 in self.cfg.tiers \
                and self.cfg.max_retries > 0:
            tier = 1
        elif ftype is FailureType.EXECUTION and allow_l2 and self.l2_available():
            tier = 2
        elif self.l3_available():
            tier = 3
        inc(self.res.failures, ftype.value)
        self.log("failure", type=ftype.value, tier=tier)
        return tier

    def infra_fail(self, where: str, e: Exception) -> None:
        """Record an infrastructure exception and abort the episode."""
        self.infra = "%s raised %s: %s" % (where, type(e).__name__, e)
        self.log("infra_error", error=self.infra, traceback=traceback.format_exc())
        raise InfraError(self.infra) from e

    def observe(self) -> Set[Atom]:
        try:
            return observe(self.ctx.sim, self.ctx.names)
        except Exception as e:  # noqa: BLE001
            self.infra_fail("observer", e)
            raise  # unreachable: infra_fail raises

    def sync(self) -> Optional[Set[Atom]]:
        """Overwrite observed predicates of ``believed``; returns the observation."""
        observed = self.observe()
        if observed is None:
            return None
        declared = self.declare_parents(observed)
        objects = self.ctx.problem.objects
        # the planner rejects atoms over objects the (pruned) problem does not declare
        usable = {a for a in observed if all(x in objects or x == AGENT for x in a[1:])}
        self.believed, rep = sync_init(self.believed, usable, self.dom, self.ctx.ref_domain)
        if declared:
            self.believed |= self.static_facts_for(declared)
        self.log("sync", removed=sorted(fmt_atom(a) for a in rep.removed),
                 added=sorted(fmt_atom(a) for a in rep.added), kept=sorted(rep.kept),
                 declared=sorted(declared))
        return observed

    def declare_parents(self, observed: Set[Atom]) -> Set[str]:
        """Declare (as ``item``) the observed direct parent receptacle of every
        declared item when the LLM problem pruned it away; returns the new names.
        Skipped when the LLM domain has no ``item`` type."""
        if ITEM_TYPE not in self.dom.types:
            return set()
        objects = self.ctx.problem.objects
        new = set()  # type: Set[str]
        for a in observed:
            if a[0] in ("item_in", "item_on") and len(a) == 3 \
                    and a[1] in objects and a[2] not in objects:
                new.add(a[2])
        for n in new:
            objects[n] = ITEM_TYPE
        return new

    def static_facts_for(self, new: Set[str]) -> Set[Atom]:
        """Reference static facts mentioning ``new`` objects, restricted to the
        LLM domain's predicates (matching arity) and to declared objects."""
        sim = self.ctx.sim
        try:
            facts = static_facts(self.ctx.ref_domain, sim.objects(), self.ctx.names,
                                 sim.rooms(), sim.neighbors())
        except Exception as e:  # noqa: BLE001
            self.log("observe_error", error="static facts: %s" % e)
            return set()
        objects = self.ctx.problem.objects
        return {f for f in facts
                if self.dom.predicates.get(f[0]) == len(f) - 1
                and set(f[1:]) & new and all(x in objects for x in f[1:])}

    def apply_step(self, step: str) -> None:
        try:
            name, args = parse_action_str(step)
            self.believed = apply(self.dom.actions[name], args, self.believed)
        except Exception:  # noqa: BLE001  - belief update is best effort
            pass

    # ------------------------------------------------------------ planning
    def plan(self, sg: str):
        """Returns (plan, None) or (None, failure)."""
        t0 = time.time()
        try:
            goal = parse_goal(sg)
        except Exception as e:  # noqa: BLE001
            result = PlanResult(None, 5, "bad subgoal: %s" % e)
        else:
            problem = Problem(name=self.ctx.problem.name, domain=self.ctx.problem.domain,
                              objects=dict(self.ctx.problem.objects),
                              init=set(self.believed), goal=goal)
            try:
                result = self.ctx.planner.solve(self.ctx.llm_domain_text,
                                                render_problem(problem), self.cfg.plan_time)
            except Exception as e:  # noqa: BLE001
                result = PlanResult(None, _PLANNER_EXCEPTION, "planner raised: %s" % e)
        self.res.plan_seconds += time.time() - t0
        self.log("plan", subgoal=sg, exit_code=result.exit_code, plan=result.plan,
                 error=result.err_msg)
        if result.exit_code == 1:
            return list(result.plan or []), None
        ftype = classify_plan_failure(result.exit_code)
        self.record_failure(ftype, allow_l1=False, allow_l2=False)
        cause = result.err_msg or "the planner found no plan (exit code %d)" % result.exit_code
        return None, _Failure(ftype, "achieve", [_compact(sg)], cause)

    # ------------------------------------------------------------ execution
    def run_action(self, step: str, attempt: int) -> ActionOutcome:
        try:
            out = self.ctx.executor.run(step, attempt)
        except Exception as e:  # noqa: BLE001
            self.infra_fail("executor", e)
        self.res.actions_executed += 1
        if not out.success:
            self.res.all_actions_succeeded = False
        self.log("action", pddl=step, thor_actions=list(out.thor_actions),
                 success=out.success, error=out.thor_error)
        if not out.success and out.thor_error.startswith(_UNTRANSLATABLE):
            raise DomainError(out.thor_error)
        return out

    def execute(self, plan: List[str]) -> Optional[_Failure]:
        """Run the plan step by step with L1 retries; None when all succeeded."""
        for step in plan:
            out = self.run_action(step, 0)
            if out.success:
                self.apply_step(step)
                continue
            ftype = FailureType.EXECUTION
            if out.thor_error.startswith(PROBLEM_ERRORS):
                ftype = FailureType.PDDL_ERROR
            tier = self.record_failure(ftype, allow_l1=True, allow_l2=True)
            if tier == 1:
                inc(self.res.tier_triggered, 1)
                for attempt in range(1, self.cfg.max_retries + 1):
                    out = self.run_action(step, attempt)
                    if out.success:
                        break
                if out.success:
                    inc(self.res.tier_succeeded, 1)
                    self.apply_step(step)
                    continue
            try:
                name, args = parse_action_str(step)
            except Exception:  # noqa: BLE001
                name, args = step, []
            return _Failure(ftype, name, list(args), out.thor_error, out)
        return None

    def verify(self, sg: str) -> Optional[_Failure]:
        """Observed (or believed, if unobservable) state must satisfy sg."""
        observed = self.observe()
        if observed is None:
            bad = "the state could not be observed"
        else:
            try:
                left = goal_unmet(parse_goal(sg), observed, self.believed)
            except Exception as e:  # noqa: BLE001
                left = []
                bad = "bad subgoal: %s" % e
            else:
                if not left:
                    return None
                bad = "still unmet after execution: " + " ".join(_fmt_lit(l) for l in left)
        self.record_failure(FailureType.EXECUTION, allow_l1=False, allow_l2=True)
        return _Failure(FailureType.EXECUTION, "achieve", [_compact(sg)], bad)

    def run_subgoal(self, sg: str) -> Optional[_Failure]:
        """Plan/execute/verify one subgoal with L1 and L2; a returned failure
        goes to L3."""
        self.replans = 0
        while True:
            plan, failure = self.plan(sg)
            if failure is not None:
                return failure
            failure = self.execute(plan)
            if failure is None:
                failure = self.verify(sg)
            if failure is None:
                if self.replans:
                    inc(self.res.tier_succeeded, 2)
                return None
            if failure.type is not FailureType.EXECUTION or not self.l2_available():
                return failure
            self.replans += 1
            inc(self.res.tier_triggered, 2)
            self.sync()

    # ------------------------------------------------------------ L3
    def replace_objects(self, block: str) -> None:
        """Merge an LLM (:objects ...) block into the problem's objects."""
        try:
            fixed = parse_problem("(define (problem fix) (:domain %s) %s)"
                                  % (self.ctx.problem.domain or "d", block))
        except Exception:  # noqa: BLE001
            return
        self.ctx.problem.objects.update(fixed.objects)

    def redecompose(self, failure: _Failure, completed: List[str],
                    remaining: List[str]) -> Optional[List[str]]:
        """L3 attempts until one yields subgoals; None when L3 is unavailable
        or exhausted. Unparseable responses and LLM errors are failed attempts."""
        predicates = _predicates_text(self.ctx.llm_domain_text, self.dom)
        while self.l3_available():
            self.redecomp += 1
            inc(self.res.tier_triggered, 3)
            observed = self.sync()
            cause = failure.cause
            if failure.outcome is not None:
                state = observed if observed is not None else self.believed
                cause = explicit_cause(failure.outcome, self.dom, state)
            text = failure_text(self.cfg.feedback, failure.action_name, failure.objects, cause)
            content, prompt = replan_prompt(
                self.ctx.goal_nl, [fmt_atom(a) for a in sorted(self.believed)],
                list(completed), list(remaining), text, predicates, self.cfg.few_shot,
                allow_problem_fix=failure.type is FailureType.PDDL_ERROR)
            self.log("llm_prompt", content=content, prompt=prompt)
            try:
                response = self.ctx.llm.ask(content, prompt)
            except Exception as e:  # noqa: BLE001
                self.log("llm_response", text="", error=str(e))
                continue
            self.log("llm_response", text=response)
            goals, objects = parse_replan(response)
            if not goals:
                continue
            if objects:
                self.replace_objects(objects)
            return goals
        return None

    # ------------------------------------------------------------ episode
    def run(self) -> bool:
        """Process all subgoals; False when recovery ran out."""
        remaining = list(self.ctx.subgoals)
        completed = []  # type: List[str]
        after_l3 = False
        try:
            while remaining:
                failure = self.run_subgoal(remaining[0])
                if failure is None:
                    completed.append(remaining.pop(0))
                    if after_l3:
                        inc(self.res.tier_succeeded, 3)
                        after_l3 = False
                    continue
                new = self.redecompose(failure, completed, remaining)
                if new is None:
                    return False
                remaining = new
                after_l3 = True
            return True
        finally:
            self.res.subgoals_completed = len(completed)
            self.res.subgoals_total = len(completed) + len(remaining)


def mark_domain_error(ctx: EpisodeContext, res: EpisodeResult, reason: str) -> None:
    res.domain_error = True
    res.success = False
    inc(res.failures, FailureType.DOMAIN_MISMATCH.value)
    ctx.log.append({"event": "failure", "type": FailureType.DOMAIN_MISMATCH.value,
                    "tier": 0, "error": reason})


def run_episode(ctx: EpisodeContext, cfg: RecoveryConfig,
                body: Callable[["Controller"], bool]) -> EpisodeResult:
    """Shared episode shell: domain alignment, ``body(ctl)`` (True = every
    planned step ran), final observation and scoring, LLM counter deltas.
    Success = ground-truth goal on a fresh observation (believed state only
    for unobservable predicates) and ``body`` finished. Raises ``InfraError``
    (after the final observation is logged) when the simulator, executor or
    observer raised; never raises otherwise."""
    llm = ctx.llm
    calls0 = getattr(llm, "calls", 0)
    tokens0 = getattr(llm, "tokens", 0)
    seconds0 = getattr(llm, "seconds", 0.0)

    ctl = None  # type: Optional[Controller]
    finished = False
    res = EpisodeResult(subgoals_total=len(ctx.subgoals))
    try:
        llm_domain = parse_domain(ctx.llm_domain_text)
        problems = check_alignment(llm_domain, ctx.ref_domain)
    except Exception as e:  # noqa: BLE001
        llm_domain, problems = None, ["unparseable LLM domain: %s" % e]

    if problems or llm_domain is None:
        mark_domain_error(ctx, res, "; ".join(problems))
    else:
        ctl = Controller(ctx, cfg, llm_domain)
        res = ctl.res
        try:
            finished = body(ctl)
        except DomainError as e:
            mark_domain_error(ctx, res, str(e))
        except InfraError:
            pass  # recorded in ctl.infra; re-raised once the final state is logged
        except Exception:  # noqa: BLE001  - last line of defence: never raise
            ctx.log.append({"event": "internal_error", "error": traceback.format_exc()})

    observed = None  # type: Optional[Set[Atom]]
    try:
        observed = observe(ctx.sim, ctx.names)
    except Exception as e:  # noqa: BLE001
        ctx.log.append({"event": "observe_error", "error": str(e)})
        if ctl is not None and ctl.infra is None:
            ctl.infra = "final observation raised %s: %s" % (type(e).__name__, e)
    ctx.log.append({"event": "final_observation",
                    "state": sorted(fmt_atom(a) for a in (observed or set()))})
    if finished and observed is not None:
        res.success = not goal_unmet(ctx.gt_goal, observed, ctl.believed)

    res.llm_calls = getattr(llm, "calls", 0) - calls0
    res.llm_tokens = getattr(llm, "tokens", 0) - tokens0
    res.llm_seconds = getattr(llm, "seconds", 0.0) - seconds0
    if ctl is not None and ctl.infra is not None:
        raise InfraError(ctl.infra)
    return res


def run_closed_loop(ctx: EpisodeContext, cfg: RecoveryConfig) -> EpisodeResult:
    return run_episode(ctx, cfg, lambda ctl: ctl.run())
