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
