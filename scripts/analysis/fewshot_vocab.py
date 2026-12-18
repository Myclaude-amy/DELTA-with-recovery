from __future__ import annotations

"""clean domain: share of L3 responses that ask for ``(item_on <x> <table/counter>)``.

The clean domain has no place_on action, so such subgoals cannot be planned.
The few-shot example of the L3 prompt uses dining vocabulary (place_on, a
dining table); this counts how often the LLM copies it, per setting.

Usage: python scripts/analysis/fewshot_vocab.py <result root>
"""

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import all_event_files  # noqa: E402

PAT = re.compile(r"\(item_on \S+ (diningtable|countertop|table)")


def main(argv=None) -> int:
    root = (argv or sys.argv[1:])[0]
    for s in ("closed", "fb_success", "fb_implicit", "no_few_shot", "tiers_3", "tiers_2_3"):
        n = k = 0
        for f in all_event_files(root, s, "clean"):
            with open(f) as fh:
                for line in fh:
                    e = json.loads(line)
                    if e["event"] == "llm_response":
                        n += 1
                        k += bool(PAT.search(e["text"]))
        print("%-12s L3 responses=%3d  asking item_on table/counter=%3d (%.0f%%)"
              % (s, n, k, 100.0 * k / max(n, 1)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
