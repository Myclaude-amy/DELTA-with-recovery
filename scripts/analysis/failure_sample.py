from __future__ import annotations

"""Verification D13: a random sample of failed (non-domain-error) closed-loop
episodes, with the facts needed to name each failure's cause.

Usage: python scripts/analysis/failure_sample.py <result root> [seed (default 0)] [n (default 5)]
"""

import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DOMAINS, episode_dir, events, load  # noqa: E402


def main(argv=None) -> int:
    args = argv or sys.argv[1:]
    root = args[0]
    rnd = random.Random(int(args[1]) if len(args) > 1 else 0)
    k = int(args[2]) if len(args) > 2 else 5
    fails = []
    for dom in DOMAINS:
        d, rows = load(root, dom, "closed")
        fails += [(dom, d, x) for x in rows
                  if x["Success"] == "False" and x["DomainError"] == "False"]
    for dom, d, x in rnd.sample(fails, min(k, len(fails))):
        ev = events(d, x["Episode"])
        acts = [e for e in ev if e["event"] == "action" and not e["success"]]
        plans = [e for e in ev if e["event"] == "plan"]
        resp = [" ".join(e["text"].split())[:160] for e in ev if e["event"] == "llm_response"]
        with open(os.path.join(episode_dir(d, x["Episode"]), "episode.json")) as f:
            gt = json.load(f)["gt_goal"]
        fin = set([e for e in ev if e["event"] == "final_observation"][-1]["state"])
        print("== %s %s e_%03d  subgoals %s/%s  L1 %s/%s L2 %s/%s L3 %s/%s" % (
            dom, x["House"], int(x["Episode"]), x["SubgoalsCompleted"], x["SubgoalsTotal"],
            x["L1Succeeded"], x["L1Triggered"], x["L2Succeeded"], x["L2Triggered"],
            x["L3Succeeded"], x["L3Triggered"]))
        print("   unmet ground-truth goal (positive):",
              [g for g in gt if not g.startswith("(not") and g not in fin])
        print("   last failed action:",
              acts[-1]["pddl"] + " -> " + acts[-1]["error"][:110] if acts else None)
        if plans:
            print("   last plan exit:", plans[-1]["exit_code"], "| subgoal:",
                  " ".join(plans[-1]["subgoal"].split())[:100])
        for r in resp[-2:]:
            print("   L3:", r)
    return 0


if __name__ == "__main__":
    sys.exit(main())
