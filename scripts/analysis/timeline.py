"""Compact, readable timeline of one episode: python timeline.py <episode dir> [--full-l3]"""
from __future__ import annotations
import json, sys
d = sys.argv[1]; full = "--full-l3" in sys.argv
ep = json.load(open(d + "/episode.json")); res = json.load(open(d + "/result.json"))
print("HOUSE", ep["house_id"], "| goal:", ep["goal_nl"][:150]); print("GT:", ep["gt_goal"])
print("RESULT:", {k: res[k] for k in list(res)[:12]})
for l in open(d + "/events.jsonl"):
    e = json.loads(l); k = e["event"]
    if k == "plan":
        print("PLAN  sg=%s exit=%s plan=%s" % (" ".join(e["subgoal"].split())[:110], e["exit_code"], e["plan"]))
    elif k == "action":
        print("  ACT %s %s %s" % ("ok " if e["success"] else "ERR", e["pddl"], ("" if e["success"] else "-> " + e["error"][:140])))
    elif k == "failure":
        print("  FAIL type=%s tier=%s" % (e["type"], e["tier"]))
    elif k == "sync":
        if e["added"] or e["removed"]:
            print("  SYNC +%s -%s" % (e["added"][:6], e["removed"][:6]))
        else:
            print("  SYNC (no change)")
    elif k == "llm_prompt":
        p = e["prompt"]
        if full: print("  L3 PROMPT >>>\n" + p + "\n  <<<")
        else:
            i = p.rfind("Failure:"); print("  L3 PROMPT tail:", " ".join(p[max(0, i - 900):].split())[:1300])
    elif k == "llm_response":
        print("  L3 RESP:", " ".join(e["text"].split())[:400])
    elif k == "final_observation":
        print("FINAL obs (%d literals)" % len(e["state"]))
    else:
        print("  ", k, {x: str(y)[:120] for x, y in e.items() if x != "event"})
