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
# Neither function raises, except InfraError when the simulator itself fails.
#
# A rejected correction (unparseable, unknown action, wrong arity, unknown
# object) is fed back in the next attempt's prompt, as CAPE re-prompts with
# the new error rather than repeating the identical (temperature 0) query.
#
# CAPE counters: ``tier_triggered[3]`` counts correction attempts (LLM calls
# whose result was usable or not); ``tier_succeeded[3]`` counts failed actions
# that, after at least one accepted correction, later executed successfully
# (once per failed action).

from typing import Dict, List, Optional, Set

from closed_loop.pddl_io import Domain, parse_action_str
from closed_loop.prompts import cape_prompt, cape_retry_text, failure_text, parse_cape
from closed_loop.recovery import (
    EpisodeContext, EpisodeResult, RecoveryConfig, Controller, PROBLEM_ERRORS, inc, run_episode,
)
from closed_loop.verifier import FailureType, explicit_cause


def _actions_desc(dom: Domain) -> str:
    lines = []
    for name, act in sorted(dom.actions.items()):
        lines.append("(%s %s)" % (name, " ".join("%s - %s" % (v, t) for v, t in act.params)))
    return "\n".join(lines)


class _Baseline:
    def __init__(self, ctl: Controller, cape: bool):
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
        self.rejection = None  # type: Optional[str]   # feedback for the next attempt

    # ---------------------------------------------------------- planning
    def plan_all(self) -> Optional[List]:
        """[(step, subgoal index)] or None when planning any subgoal failed."""
        queue = []
        initial = set(self.ctl.believed)
        for i, sg in enumerate(self.ctx.subgoals):
            plan, failure = self.ctl.plan(sg)
            if failure is not None:
                self.ctl.believed = initial
                return None
            for step in plan:
                self.ctl.apply_step(step)  # predicted state, no observation
                queue.append((step, i))
            self.sg_left.append(len(plan))
        # execution re-applies each successful step: start it from the initial belief
        self.ctl.believed = initial
        return queue

    # ---------------------------------------------------------- CAPE
    def reject(self, actions: List[str]) -> Optional[str]:
        """Why a correction is unusable (None when every action is valid)."""
        if not actions:
            return "it contained no parseable action"
        for action in actions:
            try:
                name, args = parse_action_str(action)
            except Exception:  # noqa: BLE001
                return "%s is not a parseable action" % action
            act = self.ctl.dom.actions.get(name)
            if act is None:
                return "%s uses the unknown action %s" % (action, name)
            if len(args) != len(act.params):
                return "%s has the wrong number of arguments (%d instead of %d)" % (
                    action, len(args), len(act.params))
            for a in args:
                if a not in self.ctx.problem.objects:
                    return "%s uses the unknown object %s" % (action, a)
        return None

    def correct(self, step: str, out) -> Optional[List[str]]:
        """One correction attempt; the corrective actions, or None if unusable."""
        self.attempts[step] = self.attempts.get(step, 0) + 1
        self.total_attempts += 1
        inc(self.res.tier_triggered, 3)
        observed = self.ctl.observe()  # observation only feeds the cause text; no sync
        state = observed if observed is not None else self.ctl.believed
        cause = explicit_cause(out, self.ctl.dom, state)
        try:
            name, args = parse_action_str(step)
        except Exception:  # noqa: BLE001
            name, args = step, []
        content, prompt = cape_prompt(
            self.ctx.goal_nl, list(self.executed), step,
            failure_text(self.cfg.feedback, name, list(args), cause),
            _actions_desc(self.ctl.dom), self.cfg.few_shot, retry_feedback=self.rejection)
        self.ctl.log("llm_prompt", content=content, prompt=prompt)
        try:
            response = self.ctx.llm.ask(content, prompt)
        except Exception as e:  # noqa: BLE001
            self.ctl.log("llm_response", text="", error=str(e))
            return None
        self.ctl.log("llm_response", text=response)
        actions = parse_cape(response)
        reason = self.reject(actions)
        if reason is not None:
            shown = " ".join(actions) if actions else " ".join(response.split())[:200]
            self.rejection = cape_retry_text(shown, reason)
            self.ctl.log("correction_rejected", reason=reason)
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
                    inc(self.res.tier_succeeded, 3)
                self.attempts.pop(step, None)
                continue
            ftype = FailureType.PDDL_ERROR if out.thor_error.startswith(PROBLEM_ERRORS) \
                else FailureType.EXECUTION
            inc(self.res.failures, ftype.value)
            can_fix = (self.cape and self.attempts.get(step, 0) < limit
                       and self.total_attempts < cap)
            self.ctl.log("failure", type=ftype.value, tier=3 if can_fix else 0)
            if not can_fix:
                return False
            fix = None
            self.rejection = None  # a new failure: no feedback from older attempts
            while fix is None and self.attempts.get(step, 0) < limit \
                    and self.total_attempts < cap:
                fix = self.correct(step, out)
            if fix is None:
                return False
            self.corrected.add(step)
            queue[0:0] = [(a, None) for a in fix]
        return True


def _run(ctx: EpisodeContext, cfg: RecoveryConfig, cape: bool) -> EpisodeResult:
    holder = []  # type: List[_Baseline]

    def body(ctl: Controller) -> bool:
        ctl.recovery = False  # baselines have no recovery tiers: failures log tier=0
        ctl.res.subgoals_total = len(ctx.subgoals)
        base = _Baseline(ctl, cape)
        holder.append(base)
        queue = base.plan_all()
        return queue is not None and base.execute(queue)

    res = run_episode(ctx, cfg, body)
    if holder and holder[0].sg_left:
        left = holder[0].sg_left
        res.subgoals_completed = _prefix_done(left)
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
