"""CAPE-style (arXiv 2211.09935) feedback, re-planning and corrective prompts."""
from __future__ import annotations

import re
from enum import Enum
from typing import List, Optional, Tuple


class FeedbackLevel(Enum):
    SUCCESS = "success"
    IMPLICIT = "implicit"
    EXPLICIT = "explicit"


def failure_text(level: FeedbackLevel, action_name: str, objects: List[str], cause: str) -> str:
    if level == FeedbackLevel.SUCCESS:
        return "Task failed."
    args = " ".join(objects)
    if level == FeedbackLevel.IMPLICIT:
        return "I cannot {} {}.".format(action_name, args)
    return "I cannot {} {}, because {}.".format(action_name, args, cause)


FEW_SHOT_REPLAN: List[Tuple[str, str]] = [
    (
        "Goal: put the mug on the dining table.\n"
        "Observed state: (agent_at robot kitchen_1) (item_at cabinet_1 kitchen_1) "
        "(item_at diningtable_1 kitchen_1) (item_in mug_1 cabinet_1) (item_inside mug_1)\n"
        "Completed subgoals: none\n"
        "Remaining subgoals:\n```\n(:goal (and (item_on mug_1 diningtable_1)))\n```\n"
        "Failure: I cannot pick robot mug_1 kitchen_1, because mug_1 is inside the closed cabinet_1.",
        "The mug is inside a closed cabinet, so the cabinet must be opened first.\n"
        "```\n(:goal (and (item_open cabinet_1)))\n```\n"
        "```\n(:goal (and (item_on mug_1 diningtable_1)))\n```\n",
    ),
    (
        "Goal: put the mug and the plate on the dining table.\n"
        "Observed state: (agent_at robot kitchen_1) (agent_loaded robot) "
        "(agent_has_item robot mug_1) (item_at plate_1 kitchen_1) (item_at diningtable_1 kitchen_1)\n"
        "Completed subgoals: none\n"
        "Remaining subgoals:\n```\n(:goal (and (item_on plate_1 diningtable_1)))\n```\n"
        "Failure: I cannot pick robot plate_1 kitchen_1, because the hand is already holding mug_1.",
        "The robot already holds the mug, so it should place it before picking the plate.\n"
        "```\n(:goal (and (item_on mug_1 diningtable_1)))\n```\n"
        "```\n(:goal (and (item_on plate_1 diningtable_1)))\n```\n",
    ),
    (
        "Goal: wash the dirty sponge and throw it into the garbage can.\n"
        "Observed state: (agent_at robot kitchen_1) (item_at sponge_1 kitchen_1) (item_dirty sponge_1) "
        "(item_at sinkbasin_1 kitchen_1) (item_at garbagecan_1 kitchen_1)\n"
        "Completed subgoals: none\n"
        "Remaining subgoals:\n```\n(:goal (and (item_in sponge_1 garbagecan_1)))\n```\n"
        "Failure: Task failed.",
        "The sponge must be washed before it is disposed of.\n"
        "```\n(:goal (and (not (item_dirty sponge_1))))\n```\n"
        "```\n(:goal (and (item_in sponge_1 garbagecan_1)))\n```\n",
    ),
]

FEW_SHOT_CAPE: List[Tuple[str, str]] = [
    (
        "Goal: put the mug on the dining table.\n"
        "Executed actions: (goto robot livingroom_1 kitchen_1)\n"
        "Failed action: (pick robot mug_1 kitchen_1)\n"
        "Failure: I cannot pick robot mug_1 kitchen_1, because mug_1 is inside the closed cabinet_1.",
        "```\n(open robot cabinet_1 kitchen_1)\n(pick_from robot mug_1 cabinet_1 kitchen_1)\n"
        "(place_on robot mug_1 diningtable_1 kitchen_1)\n```\n",
    ),
    (
        "Goal: put the mug and the plate on the dining table.\n"
        "Executed actions: (pick robot mug_1 kitchen_1)\n"
        "Failed action: (pick robot plate_1 kitchen_1)\n"
        "Failure: I cannot pick robot plate_1 kitchen_1, because the hand is already holding mug_1.",
        "```\n(place_on robot mug_1 diningtable_1 kitchen_1)\n"
        "(pick robot plate_1 kitchen_1)\n"
        "(place_on robot plate_1 diningtable_1 kitchen_1)\n```\n",
    ),
    (
        "Goal: wash the dirty sponge and throw it into the garbage can.\n"
        "Executed actions: (pick robot mug_1 kitchen_1)\n"
        "Failed action: (pick robot sponge_1 kitchen_1)\n"
        "Failure: Task failed.",
        "```\n(drop robot mug_1 kitchen_1)\n(pick robot sponge_1 kitchen_1)\n"
        "(wash robot sponge_1 sinkbasin_1 kitchen_1)\n"
        "(dispose robot sponge_1 garbagecan_1 kitchen_1)\n```\n",
    ),
]


def _examples(shots: List[Tuple[str, str]]) -> str:
    out = []
    for i, (inp, outp) in enumerate(shots, 1):
        out.append("Example {}:\nInput:\n{}\nOutput:\n{}".format(i, inp, outp))
    return "\n".join(out)


def replan_prompt(goal_nl: str, observed_init: List[str], completed: List[str],
                  remaining: List[str], failure: str, predicates: str,
                  few_shot: bool, allow_problem_fix: bool) -> Tuple[str, str]:
    content = (
        "You are a task planner for a household robot. A plan failed during execution. "
        "Given the observed state and the failure message, re-decompose the remaining "
        "task into an ordered list of PDDL subgoals using only the predicates below.\n"
        "Predicates:\n" + predicates + "\n"
        "Output format: write each subgoal as its own block fenced by ``` containing a "
        "single (:goal ...) expression, ending with a newline before the closing fence, "
        "in execution order. Do not omit preconditions that the failure reveals "
        "(e.g. open a closed container first, put down what the hand holds)."
    )
    if allow_problem_fix:
        content += (
            " If the problem description is missing objects needed to fix the failure, "
            "also output one extra ``` fenced block containing an (:objects ...) "
            "expression that lists the missing objects with their types."
        )
    parts = []
    if few_shot:
        parts.append(_examples(FEW_SHOT_REPLAN))
    parts.append("Goal: " + goal_nl)
    parts.append("Observed state:\n" + "\n".join(observed_init))
    parts.append("Completed subgoals:\n" + ("\n".join(completed) if completed else "none"))
    parts.append("Remaining subgoals:\n" + ("\n".join(remaining) if remaining else "none"))
    parts.append("Failure: " + failure)
    parts.append("Output:")
    return content, "\n".join(parts)


def parse_replan(response: str) -> Tuple[List[str], Optional[str]]:
    """Never raises; ([], None) when nothing parses."""
    try:
        from llm.llm_utils import export_subgoal_list
        goals = export_subgoal_list(response)
    except Exception:
        goals = []
    objects = None
    for block in response.split("```"):
        if "(:objects" in block.replace(" ", ""):
            s = block.find("(:objects")
            e = block.rfind(")")
            if s >= 0 and e > s:
                objects = block[s:e + 1]
                break
    return goals, objects


def cape_retry_text(previous: str, reason: str) -> str:
    """Feedback for a re-prompt after a rejected correction (CAPE re-prompts
    with the new error instead of repeating the identical query)."""
    return ("Your previous correction ({}) was invalid because {}. "
            "Output a different corrective action sequence.".format(previous, reason))


def cape_prompt(goal_nl: str, executed: List[str], failed_action: str, failure: str,
                actions_desc: str, few_shot: bool,
                retry_feedback: Optional[str] = None) -> Tuple[str, str]:
    content = (
        "You are a household robot controller. An action failed. Output a corrected "
        "sequence of actions that achieves the goal from the current state. "
        "Available actions:\n" + actions_desc + "\n"
        "Output format: one ``` fenced block with one action per line written as "
        "(name arg1 arg2 ...)."
    )
    parts = []
    if few_shot:
        parts.append(_examples(FEW_SHOT_CAPE))
    parts.append("Goal: " + goal_nl)
    parts.append("Executed actions: " + (" ".join(executed) if executed else "none"))
    parts.append("Failed action: " + failed_action)
    parts.append("Failure: " + failure)
    if retry_feedback:
        parts.append(retry_feedback)
    parts.append("Output:")
    return content, "\n".join(parts)


_ACTION_RE = re.compile(r"^\(\s*([^\s()]+(?:\s+[^\s()]+)*)\s*\)$")


def parse_cape(response: str) -> List[str]:
    actions: List[str] = []
    blocks = response.split("```")
    for block in blocks[1::2]:
        for line in block.splitlines():
            m = _ACTION_RE.match(line.strip())
            if m:
                actions.append("(" + " ".join(m.group(1).split()) + ")")
    return actions
