"""File-bridge chat model with the llm/llm.py model interface.

Select it with ``-m bridge:<name>`` (e.g. ``bridge:sonnet``). No API is called:
every query is written as a request file and answered by an outside responder
(e.g. a separate Claude session) that writes the response file.

Protocol, under the bridge directory (``LLM_BRIDGE_DIR``, default
``result/llm_bridge``):

* ``requests/<id>.json``  - ``{"id", "model", "created", "messages": [...]}``;
  ``messages`` is the full chat (system / user / assistant), so the responder
  needs no memory of earlier requests.
* ``responses/<id>.json`` - ``{"id", "content"}``, written by the responder.
  A file that does not parse yet (still being written) is read again later.
* ``done/<id>.request.json`` and ``done/<id>.response.json`` - both files are
  moved here once the response is read, as the record of the exchange.

If no response arrives within ``timeout`` seconds the request is withdrawn
and ``QuotaExhausted`` is raised: the run stops cleanly (exit 3) and is
continued later with ``--resume``, as when an API's daily quota is spent.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from typing import List

from closed_loop.api_llm import QuotaExhausted

PREFIX = "bridge:"
DEFAULT_DIR = os.path.join("result", "llm_bridge")
DEFAULT_TIMEOUT = 3600.0
DEFAULT_POLL = 1.0


def is_bridge_model(name: str) -> bool:
    return name.startswith(PREFIX) and len(name) > len(PREFIX)


class BridgeLLM:
    def __init__(self, model_name: str, temp: float = 0., top_p: float = 1.,
                 bridge_dir: str = None, poll: float = None, timeout: float = None) -> None:
        self.model_id = model_name[len(PREFIX):] if model_name.startswith(PREFIX) else model_name
        self.temperature = temp
        self.top_p = top_p
        self.prompt_chain = []  # type: List[dict]
        self.bridge_dir = bridge_dir or os.environ.get("LLM_BRIDGE_DIR", DEFAULT_DIR)
        self.poll = poll if poll is not None else DEFAULT_POLL
        self.timeout = timeout if timeout is not None else float(
            os.environ.get("LLM_BRIDGE_TIMEOUT", DEFAULT_TIMEOUT))
        self._encoding = None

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
        """Approximate (o200k_base); the responder's tokenizer is not available."""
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
    def _dir(self, name: str) -> str:
        path = os.path.join(self.bridge_dir, name)
        os.makedirs(path, exist_ok=True)
        return path

    def _complete(self, messages: List[dict]) -> str:
        rid = "%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), uuid.uuid4().hex[:8])
        req_path = os.path.join(self._dir("requests"), rid + ".json")
        resp_path = os.path.join(self._dir("responses"), rid + ".json")
        tmp = req_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"id": rid, "model": self.model_id, "created": time.time(),
                       "messages": [dict(m) for m in messages]}, f, indent=1)
        os.replace(tmp, req_path)  # the responder never sees a half-written request

        deadline = time.time() + self.timeout
        while True:
            content = self._read_response(resp_path)
            if content is not None:
                break
            if time.time() >= deadline:
                try:
                    os.remove(req_path)
                except OSError:
                    pass
                raise QuotaExhausted("no bridge response for %s within %.0fs (%s)"
                                     % (rid, self.timeout, self.bridge_dir))
            time.sleep(self.poll)

        done = self._dir("done")
        os.replace(req_path, os.path.join(done, rid + ".request.json"))
        os.replace(resp_path, os.path.join(done, rid + ".response.json"))
        if not content.strip():
            raise RuntimeError("bridge responder returned no content for %s" % rid)
        return content

    @staticmethod
    def _read_response(path: str):
        if not os.path.isfile(path):
            return None
        try:
            with open(path) as f:
                data = json.load(f)
        except (ValueError, OSError):
            return None  # still being written
        content = data.get("content") if isinstance(data, dict) else None
        return content if isinstance(content, str) else None
