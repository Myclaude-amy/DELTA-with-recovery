"""Thin LLM wrapper (counts calls/tokens/seconds) and a scripted FakeLLM."""
from __future__ import annotations

import time
from typing import List


class LLMClient:
    """Wraps an already-built llm.llm model object (not imported here)."""

    def __init__(self, model) -> None:
        self.model = model
        self.calls = 0
        self.tokens = 0
        self.seconds = 0.0

    def ask(self, content: str, prompt: str) -> str:
        self.model.reset()
        self.model.init_prompt_chain(content, prompt)
        t0 = time.time()
        response = self.model.query_msg_chain()
        self.seconds += time.time() - t0
        self.calls += 1
        self.tokens += self.model.count_tokens(prompt) + self.model.count_tokens(response)
        return response


class FakeLLM:
    """Returns scripted responses in order; same counters as LLMClient."""

    def __init__(self, responses: List[str]) -> None:
        self._responses = list(responses)
        self.calls = 0
        self.tokens = 0
        self.seconds = 0.0

    def ask(self, content: str, prompt: str) -> str:
        if not self._responses:
            raise RuntimeError("FakeLLM exhausted")
        response = self._responses.pop(0)
        self.calls += 1
        self.tokens += len(prompt.split()) + len(response.split())
        return response
