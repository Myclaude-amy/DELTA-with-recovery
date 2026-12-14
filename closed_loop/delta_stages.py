from __future__ import annotations

"""DELTA Stage 1-4 (domain, prune, problem, decompose) on one prompt chain, with caching.

Mirrors the ``--experiment all`` path of delta.py; delta.py itself is untouched.
"""

import json
import os
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Callable, Dict, List, Optional

# LLM API errors (not parse errors) are retried this many times, then propagate
QUERY_RETRIES = 3


class _ParseFailure(Exception):
    pass

# in-context example domain used for each query domain
EXAMPLE_FOR = {
    "thor_dining": "thor_laundry",
    "thor_clean": "thor_dining",
    "thor_laundry": "thor_clean",
}


@dataclass
class StageOutputs:
    domain_text: str
    item_keep: List[str]
    problem_text: str
    subgoals: List[str]
    seconds: Dict[str, float]
    tokens: int
    # "" when every LLM response could be parsed; else "<stage>: <reason>" and the
    # later fields stay empty (cached like any output, so all methods see it)
    error: str = ""
    # one entry per LLM query: stage, system content, user prompt, raw response,
    # seconds (all stages share one prompt chain; earlier turns are earlier entries)
    transcript: List[dict] = field(default_factory=list)


def _extract_pddl(response: str) -> str:
    """Same logic as llm_utils.export_result, but returns the string."""
    if "```" in response:
        response = response.split("```")[1]
    start_idx = response.find("(define")
    if start_idx != 0 and response[0:start_idx] != "\n":
        response = response.replace(response[0:start_idx], "")
    return response


def _sg_item_names(sg: dict) -> List[str]:
    names = []  # type: List[str]
    for room in sg["rooms"].values():
        if "assets" in room:
            for asset in room["assets"].values():
                names.extend(asset.get("items", {}).keys())
        else:
            names.extend(room.get("items", {}).keys())
    return names


def _resolve_item_keep(sg: dict, item_keep: List[str]) -> List[str]:
    """Expand bare types ("plate") to scene-graph names ("plate_1", ...); exact names stay."""
    names = _sg_item_names(sg)
    out = []  # type: List[str]
    for entry in item_keep:
        if entry in names:
            matched = [entry]
        else:
            pat = re.compile(r"^%s_\d+$" % re.escape(entry))
            matched = [n for n in names if pat.match(n)]
        for n in matched:
            if n not in out:
                out.append(n)
    return out


def _item_list(response: str) -> List[str]:
    from llm import llm_utils
    items = llm_utils.export_obj_list(response)  # asserts "[...]" and evals it
    if isinstance(items, str):
        items = [items]
    items = list(items)
    if not all(isinstance(i, str) for i in items):
        raise ValueError("item list must contain strings: %r" % (items,))
    return items


def run_stages(llm, domain_exp_name: str, domain_qry_name: str, sg_exp: dict, sg_qry: dict,
               ref_domain_exp_text: str, problem_exp_text: str, goal_qry: str,
               exp_override: Optional[dict] = None) -> StageOutputs:
    """``exp_override`` replaces keys of the example entry (goal, subgoal,
    subgoal_pddl, item_keep) so the in-context example matches the example
    episode actually shown (``sg_exp`` / ``problem_exp_text``)."""
    import prompt as p  # lazy: prompt.py imports heavy utils at module level
    from data import example
    from data.scene_graph import extract_accessible_items_from_sg, prune_sg_with_item
    from llm import llm_utils

    exp = dict(example.get_example(domain_exp_name))
    exp.update(exp_override or {})
    qry = example.get_example(domain_qry_name)
    goal_exp = exp["goal"]
    item_keep_exp = _resolve_item_keep(sg_exp, exp["item_keep"])

    llm.reset()
    seconds = {}  # type: Dict[str, float]
    tokens = 0
    transcript = []  # type: List[dict]

    def query(label, content, prompt, first):
        nonlocal tokens
        if first:
            llm.init_prompt_chain(content, prompt)
        else:
            llm.update_prompt_chain(content, prompt)
        t0 = time.time()
        for attempt in range(QUERY_RETRIES + 1):
            try:
                response = llm.query_msg_chain()
                break
            except Exception:  # noqa: BLE001  - API error: retry, then propagate
                if attempt == QUERY_RETRIES:
                    raise
        seconds[label] = time.time() - t0
        tokens += llm.count_tokens(prompt) + llm.count_tokens(response)
        transcript.append({"stage": label, "system": content, "user": prompt,
                           "response": response, "seconds": seconds[label]})
        return response

    domain_text, item_keep, problem_text, subgoals = "", [], "", []  # type: ignore

    def parse(stage, fn, *a):
        """LLM-output parsing; a failure ends the pipeline with an error marker."""
        try:
            return fn(*a)
        except Exception as e:  # noqa: BLE001
            raise _ParseFailure("%s: %s: %s" % (stage, type(e).__name__, e))

    try:
        # Stage 1: domain
        content, prompt = p.nl_2_pddl_domain(ref_domain_exp_text, domain_qry_name, exp["add_obj"],
                                             qry["add_obj"], exp["add_act"], qry["add_act"])
        resp = query("domain", content, prompt, True)
        domain_text = parse("domain", _extract_pddl, resp)
        llm.update_prompt_chain_w_response(resp)

        # Stage 2: prune items
        items_exp = extract_accessible_items_from_sg(sg_exp)
        items_qry = extract_accessible_items_from_sg(sg_qry)
        content, prompt = p.nl_prune_item(items_exp, items_qry, goal_exp, goal_qry, item_keep_exp,
                                          ref_domain_exp_text, domain_text)
        resp = query("prune", content, prompt, False)
        item_keep = parse("prune", _item_list, resp)
        llm.update_prompt_chain_w_response(resp)
        scene_exp = prune_sg_with_item(sg_exp, item_keep_exp)
        scene_qry = parse("prune", prune_sg_with_item, sg_qry, item_keep)

        # Stage 3: problem
        content, prompt = p.sg_2_pddl_problem(domain_exp_name, ref_domain_exp_text, problem_exp_text,
                                              scene_exp, scene_qry, goal_exp, goal_qry, domain_text,
                                              domain_qry_name)
        resp = query("problem", content, prompt, False)
        problem_text = parse("problem", _extract_pddl, resp)
        llm.update_prompt_chain_w_response(resp)

        # Stage 4: decompose
        content, prompt = p.decompose_problem_chain(goal_exp, exp["subgoal"], exp["subgoal_pddl"],
                                                    item_keep_exp, goal_qry, problem_exp_text,
                                                    item_keep, problem_text, domain_text, False)
        resp = query("decompose", content, prompt, False)
        subgoals = parse("decompose", llm_utils.export_subgoal_list, resp)
        llm.update_prompt_chain_w_response(resp)
    except _ParseFailure as e:
        return StageOutputs(domain_text, list(item_keep), problem_text, list(subgoals), seconds,
                            tokens, error=str(e), transcript=transcript)

    return StageOutputs(domain_text, list(item_keep), problem_text, list(subgoals), seconds,
                        tokens, transcript=transcript)


def cache_path(cache_dir: str, model: str, domain: str, house_id: str, episode_seed: int) -> str:
    def safe(s):
        return re.sub(r"[^A-Za-z0-9._-]+", "_", str(s))

    name = "%s__%s__%s__seed%d.json" % (safe(model), safe(domain), safe(house_id), int(episode_seed))
    return os.path.join(cache_dir, name)


def load_or_run(cache_dir: str, model: str, domain: str, house_id: str, episode_seed: int,
                fn: Callable[[], StageOutputs]) -> StageOutputs:
    path = cache_path(cache_dir, model, domain, house_id, episode_seed)
    if os.path.isfile(path):
        with open(path) as f:
            return StageOutputs(**json.load(f))
    out = fn()
    os.makedirs(cache_dir, exist_ok=True)
    tmp = "%s.tmp%d" % (path, os.getpid())
    with open(tmp, "w") as f:
        json.dump(asdict(out), f, indent=2)
    os.replace(tmp, path)  # atomic: a crash never leaves a truncated cache file
    return out
