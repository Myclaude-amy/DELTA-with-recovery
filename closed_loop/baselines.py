from __future__ import annotations

# Baselines for the closed-loop comparison (spec §6.6).
#
# * ``run_open_loop`` - original DELTA: every subgoal is planned on the
#   *predicted* state (the effects of the previously planned actions, never an
#   observation), the plans are concatenated and executed, and the episode
#   stops at the first failing action.
# * ``run_cape`` - CAPE (arXiv 2211.09935) corrective re-prompting at the
#   action level: when an action fails the LLM is asked for corrective
#   actions, which are inserted before the failed action; no L1/L2 and no
#   subgoal re-decomposition.
#
# Success is judged like the main method: the ground-truth goal against a
# fresh observation (believed state only for unobservable predicates).
# Neither function raises.
#
# CAPE counters: ``tier_triggered[3]`` counts correction attempts (LLM calls
# whose result was usable or not); ``tier_succeeded[3]`` counts failed actions
# that, after at least one accepted correction, later executed successfully
# (once per failed action).

import traceback
from typing import Dict, List, Optional, Set

from closed_loop.executor import check_alignment
from closed_loop.observer import observe
from closed_loop.pddl_io import Domain, parse_action_str, parse_domain
from closed_loop.prompts import cape_prompt, failure_text, parse_cape
from closed_loop.recovery import (
    EpisodeContext, EpisodeResult, RecoveryConfig, _Controller, _DomainError, _PROBLEM_ERRORS,
    _domain_error, _fmt_atom, _inc,
)
from closed_loop.verifier import FailureType, explicit_cause, goal_unmet


def _actions_desc(dom: Domain) -> str:
    lines = []
    for name, act in sorted(dom.actions.items()):
        lines.append("(%s %s)" % (name, " ".join("%s - %s" % (v, t) for v, t in act.params)))
    return "\n".join(lines)


class _Baseline:
    def __init__(self, ctl: _Controller, cape: bool):
        self.ctl = ctl
        self.ctx = ctl.ctx
        self.cfg = ctl.cfg
        self.res = ctl.res
        self.cape = cape
        self.executed = []  # type: List[str]
        self.attempts = {}  # type: Dict[str, int]
        self.total_attempts = 0
        self.corrected = set()  # type: Set[str]
        self.sg_left = []  # type: List[int]   # unexecuted original steps per subgoal

    # ---------------------------------------------------------- planning
    def plan_all(self) -> Optional[List]:
        """[(step, subgoal index)] or None when planning any subgoal failed."""
        queue = []
        for i, sg in enumerate(self.ctx.subgoals):
            plan, failure = self.ctl.plan(sg)
            if failure is not None:
                return None
            for step in plan:
                self.ctl.apply_step(step)  # predicted state, no observation
                queue.append((step, i))
            self.sg_left.append(len(plan))
        return queue

    # ---------------------------------------------------------- CAPE
    def valid(self, action: str) -> bool:
        try:
            name, args = parse_action_str(action)
        except Exception:  # noqa: BLE001
            return False
        act = self.ctl.dom.actions.get(name)
        return (act is not None and len(args) == len(act.params)
                and all(a in self.ctx.problem.objects for a in args))

    def correct(self, step: str, out) -> Optional[List[str]]:
        """One correction attempt; the corrective actions, or None if unusable."""
        self.attempts[step] = self.attempts.get(step, 0) + 1
        self.total_attempts += 1
        _inc(self.res.tier_triggered, 3)
        observed = self.ctl.sync()
        state = observed if observed is not None else self.ctl.believed
        cause = explicit_cause(out, self.ctl.dom, state)
        try:
            name, args = parse_action_str(step)
        except Exception:  # noqa: BLE001
            name, args = step, []
        content, prompt = cape_prompt(
            self.ctx.goal_nl, list(self.executed), step,
            failure_text(self.cfg.feedback, name, list(args), cause),
            _actions_desc(self.ctl.dom), self.cfg.few_shot)
        self.ctl.log("llm_prompt", content=content, prompt=prompt)
        try:
            response = self.ctx.llm.ask(content, prompt)
        except Exception as e:  # noqa: BLE001
            self.ctl.log("llm_response", text="", error=str(e))
            return None
        self.ctl.log("llm_response", text=response)
        actions = parse_cape(response)
        if not actions or not all(self.valid(a) for a in actions):
            return None
        return actions

    # ---------------------------------------------------------- execution
    def execute(self, queue: List) -> bool:
        limit = self.cfg.max_redecomp
        cap = limit * (len(queue) + 1)
        while queue:
            step, sg = queue[0]
            out = self.ctl.run_action(step, 0)
            if out.success:
                queue.pop(0)
                self.executed.append(step)
                self.ctl.apply_step(step)
                if sg is not None:
                    self.sg_left[sg] -= 1
                if step in self.corrected:
                    self.corrected.discard(step)
                    _inc(self.res.tier_succeeded, 3)
                self.attempts.pop(step, None)
                continue
            ftype = FailureType.PDDL_ERROR if out.thor_error.startswith(_PROBLEM_ERRORS) \
                else FailureType.EXECUTION
            _inc(self.res.failures, ftype.value)
            can_fix = (self.cape and self.attempts.get(step, 0) < limit
                       and self.total_attempts < cap)
            self.ctl.log("failure", type=ftype.value, tier=3 if can_fix else 0)
            if not can_fix:
                return False
            fix = None
            while fix is None and self.attempts.get(step, 0) < limit \
                    and self.total_attempts < cap:
                fix = self.correct(step, out)
            if fix is None:
                return False
            self.corrected.add(step)
            queue[0:0] = [(a, None) for a in fix]
        return True


def _run(ctx: EpisodeContext, cfg: RecoveryConfig, cape: bool) -> EpisodeResult:
    llm = ctx.llm
    calls0 = getattr(llm, "calls", 0)
    tokens0 = getattr(llm, "tokens", 0)
    seconds0 = getattr(llm, "seconds", 0.0)

    ctl = None  # type: Optional[_Controller]
    finished = False
    res = EpisodeResult(subgoals_total=len(ctx.subgoals))
    base = None  # type: Optional[_Baseline]
    try:
        llm_domain = parse_domain(ctx.llm_domain_text)
        problems = check_alignment(llm_domain, ctx.ref_domain)
    except Exception as e:  # noqa: BLE001
        llm_domain, problems = None, ["unparseable LLM domain: %s" % e]

    if problems or llm_domain is None:
        _domain_error(ctx, res, "; ".join(problems))
    else:
        ctl = _Controller(ctx, cfg, llm_domain)
        res = ctl.res
        res.subgoals_total = len(ctx.subgoals)
        base = _Baseline(ctl, cape)
        try:
            queue = base.plan_all()
            if queue is not None:
                finished = base.execute(queue)
        except _DomainError as e:
            _domain_error(ctx, res, str(e))
        except Exception:  # noqa: BLE001  - never raise
            ctx.log.append({"event": "internal_error", "error": traceback.format_exc()})
        if base.sg_left:
            res.subgoals_completed = sum(1 for n in base.sg_left if n == 0) \
                if finished else _prefix_done(base.sg_left)

    observed = None  # type: Optional[Set]
    try:
        observed = observe(ctx.sim, ctx.names)
    except Exception as e:  # noqa: BLE001
        ctx.log.append({"event": "observe_error", "error": str(e)})
    ctx.log.append({"event": "final_observation",
                    "state": sorted(_fmt_atom(a) for a in (observed or set()))})
    if finished and observed is not None:
        res.success = not goal_unmet(ctx.gt_goal, observed, ctl.believed)

    res.llm_calls = getattr(llm, "calls", 0) - calls0
    res.llm_tokens = getattr(llm, "tokens", 0) - tokens0
    res.llm_seconds = getattr(llm, "seconds", 0.0) - seconds0
    return res


def _prefix_done(sg_left: List[int]) -> int:
    n = 0
    for left in sg_left:
        if left != 0:
            break
        n += 1
    return n


def run_open_loop(ctx: EpisodeContext) -> EpisodeResult:
    """Original DELTA: predicted-state planning, no observation, stop at first failure."""
    return _run(ctx, RecoveryConfig(tiers=frozenset()), cape=False)


def run_cape(ctx: EpisodeContext, cfg: RecoveryConfig) -> EpisodeResult:
    """CAPE: corrective re-prompting at the action level (no L1/L2/re-decomposition)."""
    return _run(ctx, cfg, cape=True)
