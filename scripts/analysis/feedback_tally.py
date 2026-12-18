from __future__ import annotations

"""Verification D6: the feedback sentence actually sent in every L3 prompt.

The prompt's few-shot examples also contain ``Failure:`` lines, so only the
last one is the real feedback. Usage: python scripts/analysis/feedback_tally.py <result root>
"""

import collections
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import all_event_files  # noqa: E402


def main(argv=None) -> int:
    root = (argv or sys.argv[1:])[0]
    for s in ("fb_success", "fb_implicit", "closed", "no_few_shot"):
        c = collections.Counter()
        ex = {}
        for f in all_event_files(root, s):
            with open(f) as fh:
                for line in fh:
                    x = json.loads(line)
                    if x["event"] != "llm_prompt":
                        continue
                    fl = [q for q in x["prompt"].split("\n") if q.startswith("Failure:")]
                    last = fl[-1] if fl else "<none>"
                    k = ("Task failed." if "Task failed." in last else
                         "because" if "because" in last else
                         "I cannot" if "I cannot" in last else last[:40])
                    c[k] += 1
                    ex.setdefault(k, last[:150])
        print(s, dict(c))
        for k, v in ex.items():
            print("   ", k, "|", v)
    return 0


if __name__ == "__main__":
    sys.exit(main())
