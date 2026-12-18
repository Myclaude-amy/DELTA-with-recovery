from __future__ import annotations

"""Verification D8: compare a rerun of one setting with the original run.

Usage: python scripts/analysis/compare_runs.py <original run dir> <rerun dir>
  e.g. results/gemini/dining/closed results/gemini_d8_rerun/dining/closed

Checks that episode.json files are byte-identical, the Stage 1 domain is the
same (when stages.json is present) and the Success column is the same; lists
the episodes whose L3 responses or executed actions differ.
"""

import csv
import filecmp
import json
import os
import sys


def main(argv=None) -> int:
    a, b = (argv or sys.argv[1:])[:2]
    with open(os.path.join(a, "log.csv")) as f:
        ra = list(csv.DictReader(f))
    with open(os.path.join(b, "log.csv")) as f:
        rb = list(csv.DictReader(f))
    ep = lambda d, i, n: os.path.join(d, "e_%03d" % i, n)  # noqa: E731
    same_ep = all(filecmp.cmp(ep(a, i, "episode.json"), ep(b, i, "episode.json"), shallow=False)
                  for i in range(len(ra)))
    print("rows", len(ra), len(rb), "| episode.json identical:", same_ep)
    if all(os.path.exists(ep(d, i, "stages.json")) for d in (a, b) for i in range(len(ra))):
        same_st = all(json.load(open(ep(a, i, "stages.json")))["domain_text"]
                      == json.load(open(ep(b, i, "stages.json")))["domain_text"]
                      for i in range(len(ra)))
        print("Stage-1 domain identical:", same_st)
    diff = [(x["House"], x["Success"], y["Success"]) for x, y in zip(ra, rb)
            if x["Success"] != y["Success"]]
    print("Success column identical:", not diff, diff)

    def trace(d, i, kind):
        out = []
        for line in open(ep(d, i, "events.jsonl")):
            e = json.loads(line)
            if e["event"] == kind:
                out.append((e.get("pddl"), e.get("success")) if kind == "action"
                           else " ".join(e.get("text", "").split())[:200])
        return out

    for i, (x, y) in enumerate(zip(ra, rb)):
        llm_same = trace(a, i, "llm_response") == trace(b, i, "llm_response")
        act_same = trace(a, i, "action") == trace(b, i, "action")
        if not (llm_same and act_same):
            print("  e_%03d %s: L3 responses same=%s, actions same=%s, LLMCalls %s->%s, "
                  "Success %s->%s" % (i, x["House"], llm_same, act_same, x["LLMCalls"],
                                      y["LLMCalls"], x["Success"], y["Success"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
