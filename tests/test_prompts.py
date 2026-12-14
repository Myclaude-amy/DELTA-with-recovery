import pytest

from closed_loop.llm_client import FakeLLM
from closed_loop.prompts import (
    FEW_SHOT_REPLAN, FeedbackLevel, failure_text, parse_cape, parse_replan,
    replan_prompt, cape_prompt)


def test_failure_text_templates():
    objs = ["robot", "mug_1", "kitchen_1"]
    assert failure_text(FeedbackLevel.SUCCESS, "pick", objs, "x") == "Task failed."
    assert failure_text(FeedbackLevel.IMPLICIT, "pick", objs, "x") == \
        "I cannot pick robot mug_1 kitchen_1."
    assert failure_text(FeedbackLevel.EXPLICIT, "pick", objs, "the cabinet is closed") == \
        "I cannot pick robot mug_1 kitchen_1, because the cabinet is closed."


def test_replan_prompt_contains_parts():
    init = ["(inside mug_1 cabinet_1)", "(closed cabinet_1)"]
    content, prompt = replan_prompt(
        "put the mug on the table", init, ["(:goal (at robot kitchen_1))"],
        ["(:goal (on mug_1 table_1))"], "I cannot pick robot mug_1.",
        "(:predicates (on ?a ?b))", True, False)
    text = content + "\n" + prompt
    assert "put the mug on the table" in text
    for line in init:
        assert line in text
    assert "I cannot pick robot mug_1." in text
    assert FEW_SHOT_REPLAN[0][0] in text
    c2, p2 = replan_prompt("g", init, [], [], "f", "p", False, True)
    assert FEW_SHOT_REPLAN[0][0] not in p2
    assert "(:objects" in c2


def test_parse_replan_two_goals_and_objects():
    resp = ("Plan:\n```\n(:goal (and (opened cabinet_1)))\n```\n"
            "then\n```\n(:goal (and (on mug_1 table_1)))\n```\n"
            "```\n(:objects sponge_1 - object)\n```\n")
    goals, objs = parse_replan(resp)
    assert goals == ["(:goal (and (opened cabinet_1)))\n",
                     "(:goal (and (on mug_1 table_1)))\n"]
    assert objs.startswith("(:objects") and "sponge_1" in objs
    assert parse_replan("no blocks here") == ([], None)
    assert parse_replan("") == ([], None)


def test_parse_cape_actions():
    resp = "```\n(open  robot cabinet_1)\n(pick robot mug_1 cabinet_1)\n```\nnotes\n```\n(goto robot table_1)\n```"
    assert parse_cape(resp) == ["(open robot cabinet_1)", "(pick robot mug_1 cabinet_1)",
                                "(goto robot table_1)"]
    assert parse_cape("nothing") == []
    c, p = cape_prompt("goal", ["(goto robot a)"], "(pick robot m a)", "Task failed.",
                       "pick: ...", True)
    assert "goal" in c + p and "(pick robot m a)" in c + p


def test_fake_llm_counts_and_exhausts():
    f = FakeLLM(["a b", "c"])
    assert f.ask("sys", "one two three") == "a b"
    assert f.calls == 1 and f.tokens == 5 and f.seconds == 0.0
    assert f.ask("sys", "x") == "c"
    with pytest.raises(RuntimeError, match="FakeLLM exhausted"):
        f.ask("sys", "x")


def _domains():
    import glob
    from closed_loop import pddl_io
    doms = [pddl_io.parse_domain(open(f).read())
            for f in sorted(glob.glob("data/pddl/domain/thor_*_domain.pddl"))]
    assert len(doms) == 3
    return doms


def test_few_shot_replan_uses_reference_predicates():
    from closed_loop import pddl_io
    from closed_loop.prompts import FEW_SHOT_REPLAN
    preds = {}
    for d in _domains():
        preds.update(d.predicates)
    n = 0
    for _inp, out in FEW_SHOT_REPLAN:
        goals, _ = parse_replan(out)
        assert goals
        for g in goals:
            for lit in pddl_io.parse_goal(g):
                name, *args = lit.atom
                assert name in preds, name
                assert len(args) == preds[name], lit
                n += 1
    assert n > 0


def test_few_shot_cape_uses_reference_actions():
    from closed_loop import pddl_io
    from closed_loop.prompts import FEW_SHOT_CAPE
    acts = {}
    for d in _domains():
        for name, a in d.actions.items():
            acts[name] = len(a.params)
    for _inp, out in FEW_SHOT_CAPE:
        parsed = parse_cape(out)
        assert parsed
        for s in parsed:
            name, args = pddl_io.parse_action_str(s)
            assert name in acts, name
            assert len(args) == acts[name], s
