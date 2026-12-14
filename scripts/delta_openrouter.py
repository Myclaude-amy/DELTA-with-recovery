"""Run the original, unmodified delta.py with an OpenRouter model (verification B5).

delta.py only accepts its fixed model names, so pass one of them (e.g. -m gpt-4o)
and name the real model with --openrouter-model; result folders keep the -m name.

    python scripts/delta_openrouter.py --openrouter-model z-ai/<model> \
        -d dining -s parole --domain-example laundry --scene-example kemblesville -e 1 -m gpt-4o
"""
from __future__ import annotations

import os
import runpy
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main() -> None:
    argv = sys.argv[1:]
    if "--openrouter-model" not in argv:
        raise SystemExit("usage: delta_openrouter.py --openrouter-model <id> <delta.py args>")
    i = argv.index("--openrouter-model")
    model_id = argv[i + 1]
    del argv[i:i + 2]

    sys.path.insert(0, ROOT)
    os.chdir(ROOT)
    import llm.llm as llm
    from closed_loop.openrouter_llm import OpenRouterLLM

    llm.load_llm = lambda name, temp=0., top_p=1.: OpenRouterLLM("openrouter:" + model_id, temp, top_p)
    sys.argv = [os.path.join(ROOT, "delta.py")] + argv
    runpy.run_path(sys.argv[0], run_name="__main__")


if __name__ == "__main__":
    main()
