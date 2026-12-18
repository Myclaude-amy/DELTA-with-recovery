from __future__ import annotations

"""How L2 re-planning behaves: is the new plan different from the failed one?

Usage: python scripts/analysis/l2_replans.py <result root> [--setting closed]

An L2 re-plan is a ``plan`` event for the same subgoal as the previous ``plan``
event with a ``sync`` and no LLM call in between. Reports how often the new
plan is identical, whether the sync changed the state, and the error of the
failed action that triggered it.
"""

import argparse
import collections
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import all_event_files  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--setting", default="closed", help="setting name or * for all")
    args = ap.parse_args(argv)
    same = diff = 0
    synced = collections.Counter()
    why = collections.Counter()
    for f in all_event_files(args.root, args.setting):
        with open(f) as fh:
            ev = [json.loads(line) for line in fh]
        plans = [i for i, e in enumerate(ev) if e["event"] == "plan"]
        for a, b in zip(plans, plans[1:]):
            if ev[a]["subgoal"] != ev[b]["subgoal"]:
                continue
            between = ev[a + 1:b]
            sync = [x for x in between if x["event"] == "sync"]
            if not sync or any(x["event"].startswith("llm") for x in between):
                continue
            s = sync[-1]
            synced["state changed" if (s["added"] or s["removed"]) else "no change"] += 1
            if ev[a]["plan"] == ev[b]["plan"]:
                same += 1
            else:
                diff += 1
            fails = [x for x in between if x["event"] == "action" and not x["success"]]
            why[fails[-1]["error"][:60] if fails else "(no failed action: subgoal unmet)"] += 1
    total = same + diff
    print("L2 re-plans in %s/%s: %d" % (args.root, args.setting, total))
    if total:
        print("  identical plan: %d (%.0f%%), different plan: %d" % (same, 100.0 * same / total, diff))
    print("  sync before the re-plan:", dict(synced))
    print("  error of the failed action:")
    for k, v in why.most_common(8):
        print("    %4d  %s" % (v, k))
    return 0


if __name__ == "__main__":
    sys.exit(main())
