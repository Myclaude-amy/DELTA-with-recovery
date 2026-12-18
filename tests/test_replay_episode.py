from __future__ import annotations

import importlib.util
import os

_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "scripts", "replay_episode.py")
_spec = importlib.util.spec_from_file_location("replay_episode", _PATH)
replay = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(replay)


def _act(pddl, ok):
    return {"event": "action", "pddl": pddl, "success": ok}


def test_l1_retries_get_increasing_attempts():
    evs = [{"event": "plan"}, _act("(pick a)", False), {"event": "failure", "tier": 1},
           _act("(pick a)", False), _act("(pick a)", True), _act("(place a)", True)]
    assert [a for _, _, a in replay.action_attempts(evs)] == [0, 1, 2, 0]


def test_sync_and_plan_reset_the_attempt():
    evs = [_act("(pick a)", False), {"event": "failure"}, _act("(pick a)", False),
           {"event": "sync"}, {"event": "plan"}, _act("(pick a)", False)]
    got = replay.action_attempts(evs)
    assert [a for _, _, a in got] == [0, 1, 0]
    assert [line for line, _, _ in got] == [1, 3, 6]


def test_repeated_successful_action_is_not_a_retry():
    evs = [_act("(goto r1 r2)", True), _act("(goto r1 r2)", True)]
    assert [a for _, _, a in replay.action_attempts(evs)] == [0, 0]
