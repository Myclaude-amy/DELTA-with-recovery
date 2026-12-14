"""Chat models behind OpenAI-compatible APIs, with the llm/llm.py model interface.

Select one with ``-m <provider>:<model-id>``:

* ``openrouter:<id>`` - OpenRouter, key ``OPENROUTER_API_KEY``
* ``google:<id>``     - Google Gemini API, key ``GEMINI_API_KEY``

Keys come from the environment or ``.env``. llm/llm.py is left unchanged
(verification B4); this class mirrors its GPT class.

Per-minute rate limits (HTTP 429) are waited out. A spent *daily* quota raises
``QuotaExhausted``, which derives from BaseException so that no per-episode or
per-attempt ``except Exception`` turns it into a method failure or a skip: the
run stops and is resumed later with ``--resume``.
"""
from __future__ import annotations

import os
import time
from typing import Callable, List, Optional

PROVIDERS = {
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "google": ("https://generativelanguage.googleapis.com/v1beta/openai/", "GEMINI_API_KEY"),
}
RATE_LIMIT_WAIT = 30.0      # first wait after HTTP 429, doubled each time
RATE_LIMIT_MAX_WAIT = 300.0  # longest single wait
RATE_LIMIT_TOTAL = 3600.0   # give up (raise) after waiting this long in total
_DAILY_MARKERS = ("perday", "per_day", "per-day", "per day")


class QuotaExhausted(BaseException):
    """The provider's daily quota is spent: stop the run, resume it later."""


def split_model(name: str):
    """'google:gemini-x' -> ('google', 'gemini-x'); None for other names."""
    provider, sep, model_id = name.partition(":")
    if sep and provider in PROVIDERS and model_id:
        return provider, model_id
    return None


def is_api_model(name: str) -> bool:
    return split_model(name) is not None


def _is_rate_limit(exc: Exception) -> bool:
    return getattr(exc, "status_code", None) == 429 or type(exc).__name__ == "RateLimitError"


def _is_daily_quota(exc: Exception) -> bool:
    text = (str(exc) + " " + str(getattr(exc, "body", "") or "")).lower()
    return any(m in text for m in _DAILY_MARKERS)


class ApiLLM:
    def __init__(self, model_name: str, temp: float = 0., top_p: float = 1.,
                 client=None, sleep: Callable[[float], None] = time.sleep) -> None:
        parsed = split_model(model_name)
        if parsed is None:
            raise ValueError("expected <provider>:<model-id> with provider in %s, got %r"
                             % (sorted(PROVIDERS), model_name))
        self.provider, self.model_id = parsed
        self.temperature = temp
        self.top_p = top_p
        self.prompt_chain = []  # type: List[dict]
        self._sleep = sleep
        self._encoding = None
        if client is None:
            from dotenv import load_dotenv
            from openai import OpenAI
            load_dotenv()
            base_url, key_var = PROVIDERS[self.provider]
            key = os.getenv(key_var)
            if not key:
                raise RuntimeError("%s is not set (put it in .env)" % key_var)
            client = OpenAI(base_url=base_url, api_key=key)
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
                if not _is_rate_limit(e):
                    raise
                if _is_daily_quota(e):
                    raise QuotaExhausted("%s daily quota spent: %s" % (self.provider, e)) from e
                if waited >= RATE_LIMIT_TOTAL:
                    raise
                print("%s rate limit, waiting %.0fs ..." % (self.provider, wait))
                self._sleep(wait)
                waited += wait
                wait = min(wait * 2, RATE_LIMIT_MAX_WAIT)
                continue
            content = _content(response)
            if not content:
                # API-level problem (provider error, filtered, empty choice):
                # raise so the caller's retry / skip logic handles it.
                raise RuntimeError("%s returned no content: %r" % (self.provider, response))
            return content


def _content(response) -> Optional[str]:
    choices = getattr(response, "choices", None)
    if not choices:
        return None
    message = getattr(choices[0], "message", None)
    return getattr(message, "content", None)
