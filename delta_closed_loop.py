from __future__ import annotations

"""Closed-loop DELTA on AI2-THOR / ProcTHOR (parallel to delta.py, which is untouched).

Per episode: reset the simulator with the episode setup, build the scene graph,
run (or load cached) DELTA Stage 1-4, then execute with one of
  closed - tiered closed-loop recovery (L1 retry, L2 replan, L3 re-decompose)
  open   - original open-loop DELTA
  cape   - CAPE corrective re-prompting
and score against the episode's ground-truth goal. ``--sim fake`` runs the same
pipeline on the mini fixtures with canned LLM responses (smoke test, no GPU).
"""

import argparse
import csv
import json
import os
import sys
import traceback
from dataclasses import asdict, dataclass
from datetime import datetime
from types import SimpleNamespace
from typing import Dict, Iterator, List, Optional, Set, Tuple

from closed_loop.baselines import run_cape, run_open_loop
from closed_loop.delta_stages import EXAMPLE_FOR, load_or_run, run_stages
from closed_loop.episodes import (EpisodeSpec, example_subgoals, gt_problem, house_types,
                                  make_episode, make_episodes, may_fit, static_facts)
from closed_loop.executor import Executor, check_alignment
from closed_loop.llm_client import FakeLLM, LLMClient
from closed_loop.naming import NameMap
from closed_loop.observer import observe
from closed_loop.api_llm import ApiLLM, QuotaExhausted, is_api_model
from closed_loop.bridge_llm import BridgeLLM, is_bridge_model
from closed_loop.pddl_io import Atom, Domain, parse_domain, parse_goal, parse_problem
from closed_loop.planning import BFSPlanner
from closed_loop.prompts import FeedbackLevel
from closed_loop.recovery import (EpisodeContext, EpisodeResult, RecoveryConfig, mark_domain_error,
                                  run_closed_loop)
from sim.interface import room_of
from sim.procthor_sg import build_scene_graph

ROOT = os.path.dirname(os.path.abspath(__file__))
DOMAIN_DIR = os.path.join(ROOT, "data", "pddl", "domain")
FIX_DIR = os.path.join(ROOT, "tests", "fixtures")

# same choices as delta.py
MODELS = ["gpt-35-turbo-16k", "gpt-4", "gpt-4-turbo", "gpt-4o",
          "Llama-3.1-8B-Instruct", "Llama-3.1-70B-Instruct",
          "gemma-2-2b-it", "gemma-2-9b-it", "gemma-2-27b-it"]

COLUMNS = ["Episode", "House", "Domain", "Method", "Tiers", "Feedback", "FewShot", "LLM",
           "Success", "DomainError", "VALValid", "SubgoalsTotal", "SubgoalsCompleted",
           "FailExecution", "FailInfeasible", "FailPDDL", "L1Triggered", "L1Succeeded",
           "L2Triggered", "L2Succeeded", "L3Triggered", "L3Succeeded", "LLMCalls",
           "LLMTokens", "LLMSeconds", "PlanSeconds", "ActionsExecuted",
           "AllActionsSucceeded"]

# how far past --example-house to look for a house the example domain fits
EXAMPLE_SCAN = 50


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="Closed-loop DELTA on AI2-THOR / ProcTHOR")
    ap.add_argument("--method", choices=["closed", "open", "cape"], default="closed")
    ap.add_argument("--domain", choices=["dining", "clean", "laundry"], default="dining")
    ap.add_argument("--houses", type=int, default=20)
    ap.add_argument("--episodes-per-house", type=int, default=1)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--split", default="test")
    ap.add_argument("--example-house", type=int, default=0,
                    help="index into the ProcTHOR train split for the in-context example")
    ap.add_argument("--tiers", default="1,2,3")
    ap.add_argument("--feedback", choices=["success", "implicit", "explicit"],
                    default="explicit")
    ap.add_argument("--no-few-shot", action="store_true")
    ap.add_argument("--max-retries", type=int, default=2)
    ap.add_argument("--max-replans", type=int, default=2)
    ap.add_argument("--max-redecomp", type=int, default=3)
    ap.add_argument("--max-time", type=float, default=60.0, help="planner time limit (s)")
    ap.add_argument("-m", "--model", default="gpt-4o",
                    help="one of %s, or openrouter:<model-id> / google:<model-id>" % ", ".join(MODELS))
    ap.add_argument("-t", "--temperature", type=float, default=0.0)
    ap.add_argument("--top-p", type=float, default=1.0)
    ap.add_argument("--sim", choices=["thor", "fake"], default="thor")
    ap.add_argument("--platform", default="CloudRendering")
    ap.add_argument("--fake-llm-responses", default=None,
                    help="JSON with canned LLM responses for --sim fake (see README)")
    ap.add_argument("--cache-dir", default=None,
                    help="Stage 1-4 cache root (default result/cache; --sim fake: inside the run dir)")
    ap.add_argument("--out", default="result/closed_loop")
    ap.add_argument("--resume", action="store_true",
                    help="continue the newest unfinished run under --out (skip its episodes "
                         "already in log.csv or skipped.jsonl); do nothing if it finished")
    args = ap.parse_args(argv)
    if args.model not in MODELS and not is_api_model(args.model) \
            and not is_bridge_model(args.model):
        ap.error("--model must be one of %s, or openrouter:<model-id> / google:<model-id>"
                 " / bridge:<name>" % ", ".join(MODELS))
    if args.sim == "fake" and not args.fake_llm_responses:
        ap.error("--sim fake needs --fake-llm-responses")
    try:
        args.tier_set = frozenset(int(t) for t in args.tiers.split(",") if t.strip())
    except ValueError:
        ap.error("--tiers must be a comma separated list of 1, 2, 3")
    if not args.tier_set <= {1, 2, 3}:
        ap.error("--tiers must be a comma separated list of 1, 2, 3")
    return args


# ------------------------------------------------------------------ backends
@dataclass
class HouseInfo:
    house_id: str
    house: dict
    objects: List[dict]
    names: NameMap
    rooms: list
    neighbors: list


class FakeBackend:
    """Mini fixture house (+ mini_extra_objects.json so every domain fits)."""

    def __init__(self) -> None:
        with open(os.path.join(FIX_DIR, "mini_house.json")) as f:
            self.house = json.load(f)
        with open(os.path.join(FIX_DIR, "mini_metadata.json")) as f:
            self.meta = json.load(f)
        with open(os.path.join(FIX_DIR, "mini_extra_objects.json")) as f:
            self.meta["objects"] = self.meta["objects"] + json.load(f)

    def houses(self, split: str, start: int = 0) -> Iterator[Tuple[str, dict]]:
        if start == 0:
            yield "mini_%s_0" % split, self.house

    def prefilter(self, house_id: str, house: dict, domain: str) -> bool:
        return True  # the extra fixture objects are not in the house JSON

    def sim(self, house: dict):
        from sim.fake_sim import FakeSim
        return FakeSim(house, self.meta)

    def close(self) -> None:
        pass

    def restart(self) -> None:
        pass  # a fresh FakeSim is built for every episode anyway


class ThorBackend:
    """ProcTHOR-10k houses in one shared AI2-THOR controller."""

    def __init__(self, platform: str) -> None:
        self.platform = platform
        self.controller = None
        self._dataset = None

    def houses(self, split: str, start: int = 0) -> Iterator[Tuple[str, dict]]:
        if self._dataset is None:
            import prior  # lazy: GPU machine only
            self._dataset = prior.load_dataset("procthor-10k")
        houses = self._dataset[split]
        for i in range(start, len(houses)):
            yield "%s_%d" % (split, i), houses[i]

    def prefilter(self, house_id: str, house: dict, domain: str) -> bool:
        """False when the house JSON lacks object types the domain needs, so the
        house is skipped without loading it (dining fits only ~3% of houses)."""
        return may_fit(domain, house_types(house))

    def sim(self, house: dict):
        from sim.thor_sim import ThorSim
        s = ThorSim(house, platform=self.platform, controller=self.controller)
        self.controller = s.controller
        return s

    def close(self) -> None:
        if self.controller is not None:
            try:
                self.controller.stop()
            except Exception:  # noqa: BLE001
                pass

    def restart(self) -> None:
        """Drop the shared controller after a skip; the next ``sim()`` starts a new one
        (if that fails, the episode using it is skipped with the reason)."""
        self.close()
        self.controller = None


def load_house(backend, house_id: str, house: dict) -> Tuple[HouseInfo, object]:
    sim = backend.sim(house)
    sim.reset([])
    objects = sim.objects()
    names = NameMap(objects, [r.name for r in sim.rooms()])
    return HouseInfo(house_id, house, objects, names, sim.rooms(), sim.neighbors()), sim


def _prefilter(backend, house_id: str, house: dict, domain: str) -> bool:
    fn = getattr(backend, "prefilter", None)
    return True if fn is None else bool(fn(house_id, house, domain))


def select_houses(backend, domain: str, split: str, n: int) -> List[HouseInfo]:
    """The first ``n`` houses of ``split`` (in order) that the domain fits."""
    out = []  # type: List[HouseInfo]
    for hid, house in backend.houses(split):
        if len(out) >= n:
            break
        if not _prefilter(backend, hid, house, domain):
            continue
        try:
            info, _ = load_house(backend, hid, house)
        except Exception as e:  # noqa: BLE001
            print("warning: house %s failed to load: %s" % (hid, e))
            continue
        if make_episode(domain, hid, info.objects, info.names, info.rooms, 0) is not None:
            out.append(info)
    if len(out) < n:
        print("warning: only %d of %d requested houses fit domain %s" % (len(out), n, domain))
    return out


# ------------------------------------------------------------------ helpers
def ref_domain_text(domain: str) -> str:
    with open(os.path.join(DOMAIN_DIR, "%s_domain.pddl" % domain)) as f:
        return f.read()


def ref_domain_path(domain: str) -> str:
    return os.path.join(DOMAIN_DIR, "%s_domain.pddl" % domain)


def scene_graph(name: str, sim, names: NameMap) -> dict:
    objects = sim.objects()
    sg = build_scene_graph(name, sim.rooms(), sim.neighbors(), objects, names)
    agent = sim.agent()
    pos = agent["position"]
    sg["agent"] = {"position": room_of(pos["x"], pos["z"], sim.rooms()),
                   "state": "loaded" if agent.get("heldObjectId") else "hand-free"}
    return sg


def object_types(names: NameMap) -> Dict[str, str]:
    return {n: "room" if names.type_of(n) == "room" else "item" for n in names.names()}


def full_init(sim, names: NameMap, ref: Domain) -> Set[Atom]:
    """Observed + static facts of the reference domain (VAL ground truth init)."""
    init = observe(sim, names) | static_facts(ref, sim.objects(), names, sim.rooms(),
                                              sim.neighbors())
    return {a for a in init if a[0] in ref.predicates}


@dataclass
class Example:
    domain: str
    house_id: str
    sg: dict
    ref_domain_text: str
    problem_text: str
    # run_stages exp_override: goal / subgoal / subgoal_pddl / item_keep of this episode
    override: dict


def example_override(spec: EpisodeSpec, names: NameMap) -> dict:
    """The example entry (data/example.py keys) for the example episode, so the
    in-context goal, subgoals and kept items name the instances of ``spec``."""
    goal = parse_goal("(and %s)" % " ".join(spec.gt_goal))
    keep = []  # type: List[str]
    for lit in goal:
        for a in lit.atom[1:]:
            if a not in keep:
                keep.append(a)
    if any(not l.positive and l.atom[0] == "item_dirty" for l in goal):
        keep += [n for n in names.names() if names.type_of(n) == "SinkBasin" and n not in keep]
    nl, pddl = example_subgoals(spec.gt_goal)
    return {"goal": spec.goal_nl, "subgoal": nl, "subgoal_pddl": pddl, "item_keep": keep}


def build_example(backend, qry_domain: str, split: str, start: int) -> Example:
    """In-context example: an EXAMPLE_FOR episode (seed 0) on an example house.

    Uses house ``start`` of ``split``; if the example domain does not fit it,
    the next houses are tried (deterministic). The example problem is the
    episode's ground-truth problem restricted to the example item_keep; goal,
    subgoals and item_keep of the example entry are derived from the episode
    (``example_override``)."""
    ex_domain = EXAMPLE_FOR[qry_domain]
    short = ex_domain[len("thor_"):]
    ref_text = ref_domain_text(ex_domain)
    ref = parse_domain(ref_text)
    loaded = 0
    for hid, house in backend.houses(split, start):
        if loaded >= EXAMPLE_SCAN:
            break
        if not _prefilter(backend, hid, house, short):
            continue
        loaded += 1
        try:
            info, sim = load_house(backend, hid, house)
            spec = make_episode(short, hid, info.objects, info.names, info.rooms, 0)
            if spec is None:
                continue
            sim.reset(spec.setup)
        except Exception as e:  # noqa: BLE001
            print("warning: example house %s unusable: %s" % (hid, e))
            continue
        sg = scene_graph(hid, sim, info.names)
        override = example_override(spec, info.names)
        keep = set(override["item_keep"])
        objs = {n: t for n, t in object_types(info.names).items() if t == "room" or n in keep}
        objs["robot"] = "agent"
        init = {a for a in full_init(sim, info.names, ref) if all(x in objs for x in a[1:])}
        if hid != "%s_%d" % (split, start):
            print("note: example domain %s uses house %s" % (ex_domain, hid))
        return Example(ex_domain, hid, sg, ref_text, gt_problem(spec, ref, init, objs),
                       override)
    raise SystemExit("no example house for %s found from %s house %d" % (ex_domain, split, start))


class CannedChainModel:
    """llm/llm.py model interface returning canned responses (``--sim fake``)."""

    def __init__(self, responses: List[str]) -> None:
        self.responses = list(responses)

    def reset(self) -> None:
        pass

    def init_prompt_chain(self, content, prompt) -> None:
        pass

    def update_prompt_chain(self, content, prompt) -> None:
        pass

    def update_prompt_chain_w_response(self, response) -> None:
        pass

    def query_msg_chain(self) -> str:
        if not self.responses:
            raise RuntimeError("canned responses exhausted")
        return self.responses.pop(0)

    def count_tokens(self, s) -> int:
        return len(str(s).split())


class LazyModel:
    """Loads the llm.llm model on first use (cached open-loop runs never load it)."""

    def __init__(self, name: str, temperature: float, top_p: float) -> None:
        self._args = (name, temperature, top_p)
        self._model = None

    def __getattr__(self, attr):
        if attr.startswith("_"):
            raise AttributeError(attr)
        if self._model is None:
            if is_api_model(self._args[0]):
                self._model = ApiLLM(*self._args)
            elif is_bridge_model(self._args[0]):
                self._model = BridgeLLM(*self._args)
            else:
                import llm.llm as llm  # lazy: heavy imports / API keys
                self._model = llm.load_llm(*self._args)
        return getattr(self._model, attr)


def val_plan(method: str, log: List[dict]) -> List[str]:
    """Plan judged by VAL: open loop = concatenated subgoal plans; closed/CAPE =
    the PDDL actions that executed successfully."""
    if method == "open":
        steps = []  # type: List[str]
        for ev in log:
            if ev.get("event") == "plan" and ev.get("exit_code") == 1:
                steps.extend(ev.get("plan") or [])
        return steps
    return [ev["pddl"] for ev in log if ev.get("event") == "action" and ev.get("success")]


def run_val(ref_file: str, gt_file: str, steps: List[str], e_dir: str) -> str:
    plan_file = os.path.join(e_dir, "val.plan")
    with open(plan_file, "w") as f:
        f.write("\n".join(steps) + "\n")
    try:
        import planner  # lazy: imports pddlgym
        ok, _ = planner.validate(ref_file, gt_file, plan_file)
        return str(bool(ok))
    except Exception as e:  # noqa: BLE001
        print("warning: VAL failed: %s" % e)
        return ""


def write_json(path: str, obj) -> None:
    with open(path, "w") as f:
        json.dump(obj, f, indent=2, default=str)


def write_events(e_dir: str, log: List[dict]) -> None:
    with open(os.path.join(e_dir, "events.jsonl"), "w") as f:
        for ev in log:
            f.write(json.dumps(ev, default=str) + "\n")


def row_for(idx: int, spec: EpisodeSpec, args, res: EpisodeResult, val: str) -> List:
    closed = args.method == "closed"
    llm_name = "fake" if args.sim == "fake" else args.model
    f = res.failures
    return [idx, spec.house_id, spec.domain, args.method,
            args.tiers if closed else "",
            args.feedback if args.method != "open" else "",
            (not args.no_few_shot) if args.method != "open" else "",
            llm_name, res.success, res.domain_error, val,
            res.subgoals_total, res.subgoals_completed,
            f.get("execution", 0), f.get("infeasible", 0), f.get("pddl_error", 0),
            res.tier_triggered.get(1, 0), res.tier_succeeded.get(1, 0),
            res.tier_triggered.get(2, 0), res.tier_succeeded.get(2, 0),
            res.tier_triggered.get(3, 0), res.tier_succeeded.get(3, 0),
            res.llm_calls, res.llm_tokens, round(res.llm_seconds, 3),
            round(res.plan_seconds, 3), res.actions_executed, res.all_actions_succeeded]


# ------------------------------------------------------------------ episode
def run_one(idx: int, spec: EpisodeSpec, info: HouseInfo, args, backend, example: Example,
            cache_dir: str, run_dir: str, stage_model, recovery_llm) -> List:
    e_dir = os.path.join(run_dir, "e_%03d" % idx)
    os.makedirs(e_dir, exist_ok=True)
    write_json(os.path.join(e_dir, "episode.json"), asdict(spec))
    qry = "thor_" + spec.domain

    sim = backend.sim(info.house)
    sim.reset(spec.setup)  # raises -> episode skipped
    names = NameMap(sim.objects(), [r.name for r in sim.rooms()])
    sg = scene_graph(spec.house_id, sim, names)
    write_json(os.path.join(e_dir, "scene_graph.json"), sg)

    ref_text = ref_domain_text(qry)
    ref = parse_domain(ref_text)
    gt_text = gt_problem(spec, ref, full_init(sim, names, ref), object_types(names))
    gt_file = os.path.join(e_dir, "gt_problem.pddl")
    with open(gt_file, "w") as f:
        f.write(gt_text)

    stages = load_or_run(
        cache_dir, args.model if args.sim == "thor" else "fake", qry, spec.house_id, spec.seed,
        lambda: run_stages(stage_model(), example.domain, qry, example.sg, sg,
                           example.ref_domain_text, example.problem_text, spec.goal_nl,
                           exp_override=example.override))
    write_json(os.path.join(e_dir, "stages.json"), asdict(stages))

    log = []  # type: List[dict]
    gt_goal = parse_goal("(and %s)" % " ".join(spec.gt_goal))
    res: Optional[EpisodeResult] = None
    # 1) LLM domain unparseable or not executable -> domain error (whatever the problem)
    try:
        domain_problems = check_alignment(parse_domain(stages.domain_text), ref)
    except Exception as e:  # noqa: BLE001
        domain_problems = ["unparseable LLM domain: %s" % e]
    if domain_problems:
        res = EpisodeResult(subgoals_total=len(stages.subgoals))
        mark_domain_error(SimpleNamespace(log=log), res, "; ".join(domain_problems))
    # 2) domain fine but item list / problem / subgoals unusable -> PDDL error
    problem = None
    if res is None:
        bad = stages.error
        if not bad:
            try:
                problem = parse_problem(stages.problem_text)
            except Exception as e:  # noqa: BLE001
                bad = "unparseable LLM problem: %s" % e
        if not bad and not stages.subgoals:
            bad = "LLM decomposition produced no subgoals"
        if bad:
            log.append({"event": "failure", "type": "pddl_error", "tier": 0, "error": bad})
            res = EpisodeResult(subgoals_total=len(stages.subgoals), failures={"pddl_error": 1})
    # 3) run the method
    if res is None:
        if args.sim == "thor":
            from closed_loop.planning import FDPlanner
            planner = FDPlanner()
        else:
            planner = BFSPlanner()
        ctx = EpisodeContext(
            sim=sim, executor=Executor(sim, names, sim.rooms()), names=names,
            planner=planner, llm=recovery_llm(), llm_domain_text=stages.domain_text,
            ref_domain=ref, problem=problem, subgoals=list(stages.subgoals),
            goal_nl=spec.goal_nl, gt_goal=gt_goal, log=log)
        cfg = RecoveryConfig(tiers=args.tier_set, max_retries=args.max_retries,
                             max_replans=args.max_replans, max_redecomp=args.max_redecomp,
                             feedback=FeedbackLevel(args.feedback),
                             few_shot=not args.no_few_shot, plan_time=args.max_time)
        try:
            if args.method == "closed":
                res = run_closed_loop(ctx, cfg)
            elif args.method == "open":
                res = run_open_loop(ctx)
            else:
                res = run_cape(ctx, cfg)
        finally:  # InfraError -> the caller skips the episode; keep its events
            write_events(e_dir, log)
    else:
        write_events(e_dir, log)
    write_json(os.path.join(e_dir, "result.json"), asdict(res))

    val = ""
    if args.sim == "thor":
        val = run_val(ref_domain_path(qry), gt_file, val_plan(args.method, log), e_dir)
    return row_for(idx, spec, args, res, val)


# ------------------------------------------------------------------ main
def make_run_dir(out: str) -> str:
    stamp = datetime.now().strftime("%Y-%m-%d-%H-%M-%S")
    path = os.path.join(out, stamp)
    k = 1
    while os.path.exists(path):
        path = os.path.join(out, "%s_%d" % (stamp, k))
        k += 1
    os.makedirs(path)
    return path


QUOTA_EXIT = 3  # run stopped because the LLM provider's daily quota is spent
RESUME_KEYS = ("method", "domain", "houses", "episodes_per_house", "seed", "split",
               "example_house", "tiers", "feedback", "no_few_shot", "max_retries",
               "max_replans", "max_redecomp", "model", "temperature", "sim")


def run_config(args) -> Dict[str, object]:
    return {k: getattr(args, k) for k in RESUME_KEYS}


def find_resume_dir(out: str) -> Optional[str]:
    """Newest run directory under ``out`` (by name = start time), or None."""
    if not os.path.isdir(out):
        return None
    runs = sorted(d for d in os.listdir(out)
                  if os.path.isfile(os.path.join(out, d, "log.csv")))
    return os.path.join(out, runs[-1]) if runs else None


def read_done(run_dir: str):
    """(rows already in log.csv, episode indices already finished or skipped, #skipped)."""
    rows = []  # type: List[List]
    done = set()  # type: Set[int]
    with open(os.path.join(run_dir, "log.csv"), newline="") as f:
        for r in list(csv.reader(f))[1:]:
            if r:
                rows.append(r)
                done.add(int(r[0]))
    skipped = 0
    path = os.path.join(run_dir, "skipped.jsonl")
    if os.path.isfile(path):
        with open(path) as f:
            for line in f:
                if line.strip():
                    done.add(int(json.loads(line)["episode"]))
                    skipped += 1
    return rows, done, skipped


def main(argv=None) -> int:
    args = parse_args(argv)
    qry = "thor_" + args.domain

    if args.sim == "fake":
        backend = FakeBackend()
        with open(args.fake_llm_responses) as f:
            canned = json.load(f)
        if isinstance(canned, list):
            canned = {"stages": canned}
        stage_model = lambda: CannedChainModel(canned["stages"])  # noqa: E731
        recovery_llm = lambda: FakeLLM(list(canned.get("recovery", [])))  # noqa: E731
        model_tag = "fake"
    else:
        backend = ThorBackend(args.platform)
        model = LazyModel(args.model, args.temperature, args.top_p)
        stage_model = lambda: model  # noqa: E731
        recovery_llm = lambda: LLMClient(model)  # noqa: E731
        model_tag = args.model

    run_dir = find_resume_dir(args.out) if args.resume else None
    if run_dir is not None:
        if os.path.isfile(os.path.join(run_dir, "DONE")):
            print("Already finished: %s" % run_dir)
            return 0
        cfg_file = os.path.join(run_dir, "config.json")
        if os.path.isfile(cfg_file):
            with open(cfg_file) as f:
                old = json.load(f)
            new = json.loads(json.dumps(run_config(args)))
            if old != new:
                print("error: --resume settings differ from %s: %s" % (
                    cfg_file, {k: (old.get(k), new[k]) for k in new if old.get(k) != new[k]}))
                return 2
        print("Resuming: %s" % run_dir)
    else:
        run_dir = make_run_dir(args.out)
        write_json(os.path.join(run_dir, "config.json"), run_config(args))
    if args.cache_dir is not None:
        cache_root = args.cache_dir
    elif args.sim == "fake":
        cache_root = os.path.join(run_dir, "cache")  # never reuse canned outputs by accident
    else:
        cache_root = "result/cache"
    cache_dir = os.path.join(cache_root, "%s_t%s_ex%d" % (model_tag, args.temperature,
                                                         args.example_house))
    print("Output: %s" % run_dir)

    rows = []  # type: List[List]
    done = set()  # type: Set[int]
    skipped = 0
    log_file = os.path.join(run_dir, "log.csv")
    resuming = os.path.isfile(log_file)
    if resuming:
        rows, done, skipped = read_done(run_dir)
    quota = None  # type: Optional[str]
    try:
        example = build_example(backend, qry, "train", args.example_house)
        houses = select_houses(backend, args.domain, args.split, args.houses)
        specs = make_episodes(args.domain, [(h.house_id, h.objects, h.names, h.rooms)
                                            for h in houses], args.episodes_per_house, args.seed)
        by_id = {h.house_id: h for h in houses}
        with open(log_file, "a" if resuming else "w", newline="") as fcsv:
            writer = csv.writer(fcsv)
            if not resuming:
                writer.writerow(COLUMNS)
            fcsv.flush()
            for idx, spec in enumerate(specs):
                if idx in done:
                    continue
                print("Episode %d/%d: house %s" % (idx + 1, len(specs), spec.house_id))
                try:
                    row = run_one(idx, spec, by_id[spec.house_id], args, backend, example,
                                  cache_dir, run_dir, stage_model, recovery_llm)
                except Exception as e:  # noqa: BLE001  - one episode never aborts the run
                    # setup failures, InfraError (simulator died mid-episode), ...:
                    # not a method failure -> skipped, no log.csv row
                    skipped += 1
                    reason = "%s: %s" % (type(e).__name__, e)
                    print("warning: episode %d skipped: %s" % (idx, reason))
                    with open(os.path.join(run_dir, "skipped.jsonl"), "a") as fs:
                        fs.write(json.dumps({"episode": idx, "house": spec.house_id,
                                             "reason": reason,
                                             "traceback": traceback.format_exc()}) + "\n")
                    backend.restart()  # a crashed/hung simulator must not doom later episodes
                    continue
                rows.append(row)
                writer.writerow(row)
                fcsv.flush()
    except QuotaExhausted as e:
        # not a method failure and not a skip: the interrupted episode is
        # simply not recorded and runs again on --resume
        quota = str(e)
    finally:
        backend.close()

    n = len(rows)
    succ = sum(1 for r in rows if str(r[COLUMNS.index("Success")]) == "True")
    derr = sum(1 for r in rows if str(r[COLUMNS.index("DomainError")]) == "True")
    print("Episodes: %d" % n)
    print("Success rate: %.2f%%" % (100.0 * succ / n if n else 0.0))
    print("Domain error rate: %.2f%%" % (100.0 * derr / n if n else 0.0))
    print("Skipped: %d" % skipped)
    if quota is not None:
        print("STOPPED: %s" % quota)
        print("Run the same command with --resume once the quota resets.")
        return QUOTA_EXIT
    with open(os.path.join(run_dir, "DONE"), "w") as f:
        f.write("%d episodes, %d skipped\n" % (n, skipped))
    return 0


if __name__ == "__main__":
    sys.exit(main())
