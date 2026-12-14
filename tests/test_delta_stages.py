from __future__ import annotations

import os
import subprocess

from closed_loop import delta_stages
from closed_loop.delta_stages import (EXAMPLE_FOR, StageOutputs, cache_path,
                                      load_or_run, run_stages)
from tests.helpers import ROOT, FakeChainModel, domain_text

SG = {"name": "s", "rooms": {"kitchen_1": {"items": {"plate": {"accessible": True, "affordance": [], "state": "free"},
                                                        "junk": {"accessible": True, "affordance": [], "state": "free"}}}},
      "agents": {"robot": {"room": "kitchen_1"}}}

DOMAIN = "Sure:\n```\n(define (domain thor_dining)\n (:requirements :strips)\n)\n```"
PRUNE = "Keep these: ['plate', 'diningtable']"
PROBLEM = "```\n(define (problem p)\n (:domain thor_dining)\n (:goal (and)))\n```"
DECOMP = "```\n(:goal (and (a)))\n```\n```\n(:goal (and (b)))\n```\n"


def test_run_stages_with_fake_model():
    model = FakeChainModel([DOMAIN, PRUNE, PROBLEM, DECOMP])
    out = run_stages(model, "thor_laundry", "thor_dining", SG, SG,
                     domain_text("thor_laundry"), "(define (problem x))", "set the table")
    assert out.domain_text.lstrip().startswith("(define (domain thor_dining)")
    assert out.item_keep == ["plate", "diningtable"]
    assert out.problem_text.lstrip().startswith("(define (problem p)")
    assert len(out.subgoals) == 2
    assert set(out.seconds) == {"domain", "prune", "problem", "decompose"}
    assert out.tokens > 0
    assert len(model.prompts) == 4 and len(model.chain) == 2 + 3 + 4


def test_example_pairing():
    assert EXAMPLE_FOR == {"thor_dining": "thor_laundry", "thor_clean": "thor_dining",
                           "thor_laundry": "thor_clean"}


def test_cache_hit_skips_llm(tmp_path):
    calls = []
    out = StageOutputs("d", ["a"], "p", ["s"], {"domain": 1.0}, 5)

    def fn():
        calls.append(1)
        return out

    a = load_or_run(str(tmp_path), "gpt-4o/x", "thor_dining", "h1", 0, fn)
    b = load_or_run(str(tmp_path), "gpt-4o/x", "thor_dining", "h1", 0, fn)
    assert a == b == out and len(calls) == 1
    p = cache_path(str(tmp_path), "gpt-4o/x", "thor_dining", "h1", 0)
    assert os.path.isfile(p)


def test_original_delta_untouched():
    rc = subprocess.call(["git", "diff", "--quiet", "--", "delta.py", "planner.py", "prompt.py", "llm",
                          "data/pddl/domain", "data/pddl/problem"], cwd=ROOT)
    assert rc == 0


def test_example_item_keep_resolved_against_scene_graph():
    def it():
        return {"accessible": True, "affordance": [], "state": "free"}

    sg_exp = {"name": "e", "rooms": {"kitchen_1": {"items": {
        "plate_1": it(), "plate_2": it(), "diningtable_1": it(), "sofa_1": it()}}}}
    model = FakeChainModel([DOMAIN, PRUNE, PROBLEM, DECOMP])
    run_stages(model, "thor_dining", "thor_clean", sg_exp, SG,
               domain_text("thor_dining"), "(define (problem x))", "clean")
    # problem prompt (3rd) embeds the pruned example scene graph
    prob = model.prompts[2]
    assert "plate_1" in prob and "plate_2" in prob and "diningtable_1" in prob
    assert "sofa_1" not in prob


def test_cache_write_is_atomic(tmp_path):
    out = StageOutputs("d", ["a"], "p", ["s"], {"domain": 1.0}, 5)
    load_or_run(str(tmp_path), "m", "thor_dining", "h1", 0, lambda: out)
    assert sorted(os.listdir(str(tmp_path))) == [os.path.basename(
        cache_path(str(tmp_path), "m", "thor_dining", "h1", 0))]

    def boom():
        raise RuntimeError("llm down")

    import pytest
    with pytest.raises(RuntimeError):
        load_or_run(str(tmp_path), "m", "thor_dining", "h2", 0, boom)
    assert not os.path.exists(cache_path(str(tmp_path), "m", "thor_dining", "h2", 0))


def test_bad_prune_response_returns_error_marker():
    model = FakeChainModel([DOMAIN, "keep the plate", PROBLEM, DECOMP])
    out = run_stages(model, "thor_laundry", "thor_dining", SG, SG,
                     domain_text("thor_laundry"), "(define (problem x))", "set the table")
    assert out.error.startswith("prune:")
    assert out.domain_text.lstrip().startswith("(define (domain thor_dining)")
    assert out.item_keep == [] and out.problem_text == "" and out.subgoals == []
    assert len(model.prompts) == 2  # pipeline stopped after the bad response


def test_api_error_retried_then_propagates():
    import pytest

    class Flaky(FakeChainModel):
        def __init__(self, responses, fails):
            super().__init__(responses)
            self.fails = fails

        def query_msg_chain(self):
            if self.fails:
                self.fails -= 1
                raise ConnectionError("rate limited")
            return super().query_msg_chain()

    out = run_stages(Flaky([DOMAIN, PRUNE, PROBLEM, DECOMP], 3), "thor_laundry", "thor_dining",
                     SG, SG, domain_text("thor_laundry"), "(define (problem x))", "g")
    assert out.error == "" and len(out.subgoals) == 2
    with pytest.raises(ConnectionError):
        run_stages(Flaky([DOMAIN, PRUNE, PROBLEM, DECOMP], 4), "thor_laundry", "thor_dining",
                   SG, SG, domain_text("thor_laundry"), "(define (problem x))", "g")


def test_old_cache_without_error_field_loads(tmp_path):
    import json
    p = cache_path(str(tmp_path), "m", "thor_dining", "h", 0)
    with open(p, "w") as f:
        json.dump({"domain_text": "d", "item_keep": [], "problem_text": "p", "subgoals": [],
                   "seconds": {}, "tokens": 0}, f)
    out = load_or_run(str(tmp_path), "m", "thor_dining", "h", 0, lambda: 1 / 0)
    assert out.error == "" and out.domain_text == "d"


def test_exp_override_replaces_example_entry():
    def it():
        return {"accessible": True, "affordance": [], "state": "free"}

    sg_exp = {"name": "e", "rooms": {"kitchen_1": {"items": {
        "cloth_1": it(), "cloth_2": it(), "sinkbasin_1": it(), "laundryhamper_1": it()}}}}
    override = {
        "goal": "Wash cloth_2 in a sink and put it on laundryhamper_1.",
        "subgoal": ["Wash cloth_2 in the sink", "Put cloth_2 on laundryhamper_1"],
        "subgoal_pddl": ["\n    (:goal\n        (not (item_dirty cloth_2))\n    )\n",
                         "\n    (:goal\n        (item_on cloth_2 laundryhamper_1)\n    )\n"],
        "item_keep": ["cloth_2", "laundryhamper_1", "sinkbasin_1"],
    }
    model = FakeChainModel([DOMAIN, PRUNE, PROBLEM, DECOMP])
    out = run_stages(model, "thor_laundry", "thor_dining", sg_exp, SG,
                     domain_text("thor_laundry"), "(define (problem x))", "set the table",
                     exp_override=override)
    assert out.error == ""
    from data.example import THOR_LAUNDRY
    for prompt in model.prompts[1:]:  # prune, problem, decompose use the example goal
        assert override["goal"] in prompt and THOR_LAUNDRY["goal"] not in prompt
    prune, prob, decomp = model.prompts[1:]
    assert "cloth_2" in prob and "cloth_1" not in prob  # pruned with the override item_keep
    assert "Put cloth_2 on laundryhamper_1" in decomp
    assert "(item_on cloth_2 laundryhamper_1)" in decomp
    assert "cloth_1" not in decomp
    assert THOR_LAUNDRY["goal"] == ("Wash the dirty cloths in a sink and put them on the "
                                    "laundry hamper in the bedroom.")  # data/example.py untouched


def test_transcript_records_every_prompt_and_raw_response():
    model = FakeChainModel([DOMAIN, PRUNE, PROBLEM, DECOMP])
    out = run_stages(model, "thor_laundry", "thor_dining", SG, SG,
                     domain_text("thor_laundry"), "(define (problem x))", "set the table")
    assert [t["stage"] for t in out.transcript] == ["domain", "prune", "problem", "decompose"]
    assert [t["response"] for t in out.transcript] == [DOMAIN, PRUNE, PROBLEM, DECOMP]
    assert [t["user"] for t in out.transcript] == model.prompts
    assert all(t["system"] for t in out.transcript)


def test_transcript_kept_when_a_response_cannot_be_parsed():
    model = FakeChainModel([DOMAIN, "no list here"])
    out = run_stages(model, "thor_laundry", "thor_dining", SG, SG,
                     domain_text("thor_laundry"), "(define (problem x))", "set the table")
    assert out.error.startswith("prune")
    assert [t["response"] for t in out.transcript] == [DOMAIN, "no list here"]


def test_transcript_survives_cache_roundtrip(tmp_path):
    out = StageOutputs("d", ["a"], "p", ["s"], {"domain": 1.0}, 5,
                       transcript=[{"stage": "domain", "system": "c", "user": "u",
                                    "response": "r", "seconds": 1.0}])
    load_or_run(str(tmp_path), "m", "thor_dining", "h", 0, lambda: out)
    again = load_or_run(str(tmp_path), "m", "thor_dining", "h", 0, lambda: None)
    assert again.transcript == out.transcript
