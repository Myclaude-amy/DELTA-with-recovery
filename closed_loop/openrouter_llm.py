"""OpenRouter chat model with the llm/llm.py model interface.

Select it with ``-m openrouter:<model-id>`` (e.g. ``openrouter:z-ai/<model>``).
The key comes from ``OPENROUTER_API_KEY`` (environment or ``.env``).
llm/llm.py is left unchanged (verification B4); this class mirrors its GPT class.
"""
from __future__ import annotations

import os
import time
from typing import Callable, List, Optional

PREFIX = "openrouter:"
BASE_URL = "https://openrouter.ai/api/v1"
RATE_LIMIT_WAIT = 30.0      # first wait after HTTP 429, doubled each time
RATE_LIMIT_MAX_WAIT = 300.0  # longest single wait
RATE_LIMIT_TOTAL = 3600.0   # give up (raise) after waiting this long in total


def is_openrouter(name: str) -> bool:
    return name.startswith(PREFIX) and len(name) > len(PREFIX)


def _is_rate_limit(exc: Exception) -> bool:
    return getattr(exc, "status_code", None) == 429 or type(exc).__name__ == "RateLimitError"


class OpenRouterLLM:
    def __init__(self, model_name: str, temp: float = 0., top_p: float = 1.,
                 client=None, sleep: Callable[[float], None] = time.sleep) -> None:
        self.model_id = model_name[len(PREFIX):] if model_name.startswith(PREFIX) else model_name
        self.temperature = temp
        self.top_p = top_p
        self.prompt_chain = []  # type: List[dict]
        self._sleep = sleep
        self._encoding = None
        if client is None:
            from dotenv import load_dotenv
            from openai import OpenAI
            load_dotenv()
            key = os.getenv("OPENROUTER_API_KEY")
            if not key:
                raise RuntimeError("OPENROUTER_API_KEY is not set (put it in .env)")
            client = OpenAI(base_url=BASE_URL, api_key=key)
        self.client = client

    # --- llm/llm.py model interface -------------------------------------
    def reset(self) -> None:
        self.prompt_chain = []

    def init_prompt_chain(self, content: str, prompt: str) -> None:
        assert len(self.prompt_chain) == 0, "Prompt chain is not empty!"
        self.prompt_chain.extend([{"role": "system", "content": content},
                                  {"role": "user", "content": prompt}])

    def update_prompt_chain(self, content: str, prompt: str) -> None:
        self.prompt_chain[0]["content"] = content
        self.prompt_chain.append({"role": "user", "content": prompt})

    def update_prompt_chain_w_response(self, response: str, role: str = "assistant") -> None:
        self.prompt_chain.append({"role": role, "content": response})

    def query(self, content: str, prompt: str) -> str:
        return self._complete([{"role": "system", "content": content},
                               {"role": "user", "content": prompt}])

    def query_msg_chain(self) -> str:
        return self._complete(self.prompt_chain)

    @staticmethod
    def log(context: str, save_name: str) -> None:
        with open(save_name, "w") as f:
            f.write(context)

    def count_tokens(self, string: str) -> int:
        """Approximate (o200k_base); the model's own tokenizer is not available."""
        if self._encoding is None:
            try:
                import tiktoken
                self._encoding = tiktoken.get_encoding("o200k_base")
            except Exception:  # noqa: BLE001 - no tiktoken / no network for its file
                self._encoding = False
        if self._encoding is False:
            return len(str(string).split())
        return len(self._encoding.encode(str(string)))

    # --- internals -------------------------------------------------------
    def _complete(self, messages: List[dict]) -> str:
        waited, wait = 0.0, RATE_LIMIT_WAIT
        while True:
            try:
                response = self.client.chat.completions.create(
                    model=self.model_id, temperature=self.temperature, messages=messages)
            except Exception as e:  # noqa: BLE001
                if not _is_rate_limit(e) or waited >= RATE_LIMIT_TOTAL:
                    raise
                print("OpenRouter rate limit, waiting %.0fs ..." % wait)
                self._sleep(wait)
                waited += wait
                wait = min(wait * 2, RATE_LIMIT_MAX_WAIT)
                continue
            content = _content(response)
            if not content:
                # API-level problem (provider error, filtered, empty choice):
                # raise so the caller's retry / skip logic handles it.
                raise RuntimeError("OpenRouter returned no content: %r" % (response,))
            return content


def _content(response) -> Optional[str]:
    choices = getattr(response, "choices", None)
    if not choices:
        return None
    message = getattr(choices[0], "message", None)
    return getattr(message, "content", None)
