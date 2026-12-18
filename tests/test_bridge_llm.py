from __future__ import annotations

import json
import os
import threading
import time

import pytest

from closed_loop.api_llm import QuotaExhausted
from closed_loop.bridge_llm import BridgeLLM, is_bridge_model


def _answer(bridge, content, delay=0.0, partial_first=False):
    """Fake responder: answers the first request it sees."""
    req_dir = os.path.join(bridge, "requests")
    deadline = time.time() + 5
    while time.time() < deadline:
        names = sorted(n for n in os.listdir(req_dir) if n.endswith(".json")) \
            if os.path.isdir(req_dir) else []
        if names:
            rid = names[0][:-len(".json")]
            time.sleep(delay)
            out = os.path.join(bridge, "responses", rid + ".json")
            os.makedirs(os.path.dirname(out), exist_ok=True)
            if partial_first:
                with open(out, "w") as f:
                    f.write('{"id": "%s", "content": "unfinish' % rid)
                time.sleep(0.3)
            with open(out, "w") as f:
                json.dump({"id": rid, "content": content}, f)
            return
        time.sleep(0.02)


def test_is_bridge_model():
    assert is_bridge_model("bridge:sonnet")
    assert not is_bridge_model("bridge:")
    assert not is_bridge_model("google:gemini")


def test_query_writes_request_and_reads_response(tmp_path):
    bridge = str(tmp_path)
    t = threading.Thread(target=_answer, args=(bridge, "ok"))
    t.start()
    m = BridgeLLM("bridge:sonnet", bridge_dir=bridge, poll=0.02, timeout=5)
    assert m.query("You are terse.", "Reply ok") == "ok"
    t.join()
    done = sorted(os.listdir(os.path.join(bridge, "done")))
    assert len(done) == 2  # request and response kept for the record
    req = json.load(open(os.path.join(bridge, "done", [d for d in done if d.endswith(".request.json")][0])))
    assert req["model"] == "sonnet"
    assert req["messages"] == [{"role": "system", "content": "You are terse."},
                               {"role": "user", "content": "Reply ok"}]
    assert os.listdir(os.path.join(bridge, "requests")) == []


def test_prompt_chain_interface(tmp_path):
    bridge = str(tmp_path)
    m = BridgeLLM("bridge:sonnet", bridge_dir=bridge, poll=0.02, timeout=5)
    m.init_prompt_chain("sys", "u1")
    m.update_prompt_chain_w_response("a1")
    m.update_prompt_chain("sys2", "u2")
    t = threading.Thread(target=_answer, args=(bridge, "a2"))
    t.start()
    assert m.query_msg_chain() == "a2"
    t.join()
    req_file = [d for d in os.listdir(os.path.join(bridge, "done")) if d.endswith(".request.json")][0]
    msgs = json.load(open(os.path.join(bridge, "done", req_file)))["messages"]
    assert [x["role"] for x in msgs] == ["system", "user", "assistant", "user"]
    assert msgs[0]["content"] == "sys2"


def test_partially_written_response_is_not_read(tmp_path):
    bridge = str(tmp_path)
    t = threading.Thread(target=_answer, args=(bridge, "full answer"), kwargs={"partial_first": True})
    t.start()
    m = BridgeLLM("bridge:sonnet", bridge_dir=bridge, poll=0.02, timeout=5)
    assert m.query("s", "u") == "full answer"
    t.join()


def test_no_responder_stops_the_run(tmp_path):
    m = BridgeLLM("bridge:sonnet", bridge_dir=str(tmp_path), poll=0.02, timeout=0.2)
    with pytest.raises(QuotaExhausted):
        m.query("s", "u")
    # the unanswered request is withdrawn so a resumed run does not see it twice
    assert os.listdir(os.path.join(str(tmp_path), "requests")) == []


def test_empty_response_raises_runtime_error(tmp_path):
    bridge = str(tmp_path)
    t = threading.Thread(target=_answer, args=(bridge, ""))
    t.start()
    m = BridgeLLM("bridge:sonnet", bridge_dir=bridge, poll=0.02, timeout=5)
    with pytest.raises(RuntimeError):
        m.query("s", "u")
    t.join()


def test_entry_point_accepts_bridge_model():
    import delta_closed_loop as dcl
    args = dcl.parse_args(["-m", "bridge:sonnet", "--domain", "dining"])
    assert args.model == "bridge:sonnet"
