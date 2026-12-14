from __future__ import annotations

from types import SimpleNamespace

import pytest

import delta_closed_loop as entry
from closed_loop.llm_client import LLMClient
from closed_loop.openrouter_llm import OpenRouterLLM, is_openrouter


class RateLimitError(Exception):
    status_code = 429


def reply(text):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])


class FakeCompletions:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def create(self, **kw):
        self.calls.append(kw)
        out = self.outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return out


def model(outcomes, waits=None):
    comp = FakeCompletions(outcomes)
    client = SimpleNamespace(chat=SimpleNamespace(completions=comp))
    m = OpenRouterLLM("openrouter:z-ai/some-model", 0.0, 1.0, client=client,
                      sleep=(waits.append if waits is not None else lambda s: None))
    return m, comp


def test_model_id_prefix_and_temperature_passed():
    m, comp = model([reply("ok")])
    m.init_prompt_chain("sys", "hi")
    assert m.query_msg_chain() == "ok"
    call = comp.calls[0]
    assert call["model"] == "z-ai/some-model"
    assert call["temperature"] == 0.0
    assert call["messages"] == [{"role": "system", "content": "sys"},
                                {"role": "user", "content": "hi"}]


def test_prompt_chain_follows_llm_interface():
    m, comp = model([reply("a"), reply("b")])
    m.init_prompt_chain("s1", "p1")
    m.query_msg_chain()
    m.update_prompt_chain_w_response("a")
    m.update_prompt_chain("s2", "p2")
    m.query_msg_chain()
    assert [x["role"] for x in comp.calls[1]["messages"]] == ["system", "user", "assistant", "user"]
    assert comp.calls[1]["messages"][0]["content"] == "s2"
    m.reset()
    m.init_prompt_chain("s", "p")  # no assertion error after reset


def test_rate_limit_waits_then_succeeds():
    waits = []
    m, comp = model([RateLimitError("429"), RateLimitError("429"), reply("ok")], waits)
    assert m.query("s", "p") == "ok"
    assert waits == [30.0, 60.0]


def test_other_errors_raise_immediately():
    m, _ = model([ValueError("boom")])
    with pytest.raises(ValueError):
        m.query("s", "p")


def test_empty_content_raises():
    m, _ = model([reply(None)])
    with pytest.raises(RuntimeError):
        m.query("s", "p")


def test_works_through_llm_client():
    m, _ = model([reply("answer")])
    c = LLMClient(m)
    assert c.ask("sys", "prompt") == "answer"
    assert c.calls == 1 and c.tokens > 0


def test_missing_key_is_clear(monkeypatch):
    pytest.importorskip("openai")
    pytest.importorskip("dotenv")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)
    with pytest.raises(RuntimeError, match="OPENROUTER_API_KEY"):
        OpenRouterLLM("openrouter:x/y")


def test_entry_accepts_openrouter_models_only():
    assert is_openrouter("openrouter:z-ai/m") and not is_openrouter("openrouter:")
    args = entry.parse_args(["-m", "openrouter:z-ai/m"])
    assert args.model == "openrouter:z-ai/m"
    assert entry.parse_args(["-m", "gpt-4o"]).model == "gpt-4o"
    with pytest.raises(SystemExit):
        entry.parse_args(["-m", "claude"])


def test_lazy_model_builds_openrouter(monkeypatch):
    built = []

    class Stub:
        def __init__(self, *args):
            built.append(args)

        def reset(self):
            return "stub"

    monkeypatch.setattr(entry, "OpenRouterLLM", Stub)
    lm = entry.LazyModel("openrouter:z-ai/m", 0.0, 1.0)
    assert lm.reset() == "stub"
    assert built == [("openrouter:z-ai/m", 0.0, 1.0)]


def test_log_writes_file(tmp_path):
    m, _ = model([])
    m.log("text", str(tmp_path / "a.txt"))
    assert (tmp_path / "a.txt").read_text() == "text"
