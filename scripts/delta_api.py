"""Run the original, unmodified delta.py with an API model (verification B5).

delta.py only accepts its fixed model names, so pass one of them (e.g. -m gpt-4o)
and name the real model with --api-model <provider>:<model-id>
(openrouter:... or google:...); result folders keep the -m name.

    python scripts/delta_api.py --api-model "$MODEL" \
        -d dining -s parole --domain-example laundry --scene-example kemblesville -e 1 -m gpt-4o
"""
from __future__ import annotations

import os
import runpy
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main() -> None:
    argv = sys.argv[1:]
    if "--api-model" not in argv or argv.index("--api-model") + 1 >= len(argv):
        raise SystemExit("usage: delta_api.py --api-model <provider>:<model-id> <delta.py args>")
    i = argv.index("--api-model")
    model_name = argv[i + 1]
    del argv[i:i + 2]

    sys.path.insert(0, ROOT)
    os.chdir(ROOT)
    from closed_loop.api_llm import ApiLLM, is_api_model
    if not is_api_model(model_name):
        raise SystemExit("--api-model must be openrouter:<model-id> or google:<model-id>")
    import llm.llm as llm

    llm.load_llm = lambda name, temp=0., top_p=1.: ApiLLM(model_name, temp, top_p)
    sys.argv = [os.path.join(ROOT, "delta.py")] + argv
    runpy.run_path(sys.argv[0], run_name="__main__")


if __name__ == "__main__":
    main()
