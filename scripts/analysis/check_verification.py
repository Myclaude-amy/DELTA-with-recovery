from __future__ import annotations

"""Automatic verification checks D1-D7 and D9-D12 for one LLM's result root,
plus the section E candidates and the D13 failure sample (seed 0).

Usage: python scripts/analysis/check_verification.py <result root>
See docs/superpowers/plans/2026-12-14-closed-loop-replanning-ai2thor-verification.md.
"""

import json
import os
import random
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DOMAINS as D, SETTINGS as S, events as _events, load as _load  # noqa: E402

root = sys.argv[1]
rnd = random.Random(0)


def load(dom, s):
    return _load(root, dom, s)


def events(d, ep):
    return _events(d, ep)


I = lambda x, k: int(x[k])
out = {}
# D1
out["D1"] = all(len(load(dm, s)[1]) == 20 for dm in D for s in S)
# D2
d2 = {}
for dm in D:
    sets = {s: frozenset(x["House"] for x in load(dm, s)[1] if x["DomainError"] == "True") for s in S}
    d2[dm] = (len(set(sets.values())) == 1, len(next(iter(sets.values()))))
out["D2"] = d2
# D3
out["D3"] = all(I(x, k) == 0 for dm in D for x in load(dm, "open")[1]
                for k in ("L1Triggered", "L2Triggered", "L3Triggered", "LLMCalls"))
# D4
out["D4"] = (all(I(x, "L1Triggered") == 0 and I(x, "L2Triggered") == 0 for dm in D for x in load(dm, "tiers_3")[1])
             and all(I(x, "L1Triggered") == 0 for dm in D for x in load(dm, "tiers_2_3")[1]))
# D5
out["D5"] = max(I(x, "L3Triggered") for dm in D for s in S if s not in ("open", "cape") for x in load(dm, s)[1])
# D6
def prompts(s):
    res = []
    for dm in D:
        d, rows = load(dm, s)
        for x in rows:
            res += [e["prompt"] for e in events(d, x["Episode"]) if e["event"] == "llm_prompt"]
    return res
def fb_part(p):  # the feedback sentence(s) only
    lines = [q for q in p.split("\n") if q.startswith("Failure:")]
    return lines[-1] if lines else ""
d6 = {}
for s, want, bad in (("fb_success", "Task failed.", "because"), ("fb_implicit", "I cannot", "because"), ("closed", "because", None)):
    ps = prompts(s)
    p = rnd.choice(ps)
    fb = fb_part(p)
    ok = want in fb_part(p) and (bad is None or bad not in fb)
    allok = all(want in fb_part(q) and (bad is None or bad not in fb_part(q)) for q in ps)
    d6[s] = {"sample_ok": ok, "all_%d_ok" % len(ps): allok, "feedback": fb[:140]}
out["D6"] = d6
# D7
def holds(lit, state):
    m = re.match(r"\(not\s+(\(.*\))\)$", lit.strip())
    return (m.group(1) not in state) if m else (lit in state)
cands = []
for dm in D:
    d, rows = load(dm, "closed")
    cands += [(dm, d, x["Episode"]) for x in rows if x["Success"] == "True"]
d7 = []
for dm, d, ep in rnd.sample(cands, 3):
    gt = json.load(open(os.path.join(d, "e_%03d" % int(ep), "episode.json")))["gt_goal"]
    st = set([e for e in events(d, ep) if e["event"] == "final_observation"][-1]["state"])
    d7.append((dm, ep, all(holds(l, st) for l in gt), [l for l in gt if not holds(l, st)]))
out["D7"] = d7
# D9-D12 tables
tab = {}
for dm in D:
    r = {}
    for s in S:
        rows = load(dm, s)[1]
        n = len(rows)
        r[s] = {"succ": sum(x["Success"] == "True" for x in rows) / n,
                "calls": sum(I(x, "LLMCalls") for x in rows) / n,
                "allok": sum(x["AllActionsSucceeded"] == "True" for x in rows) / n}
    tab[dm] = r
out["D9_open_natural_failure_rate"] = {dm: round(1 - tab[dm]["open"]["allok"], 2) for dm in D}
out["D10_closed_ge_open"] = {dm: (tab[dm]["closed"]["succ"], tab[dm]["open"]["succ"]) for dm in D}
out["D11_closed_vs_cape"] = {dm: {"closed": (tab[dm]["closed"]["succ"], round(tab[dm]["closed"]["calls"], 2)),
                                  "cape": (tab[dm]["cape"]["succ"], round(tab[dm]["cape"]["calls"], 2))} for dm in D}
out["D12_calls_closed_lt_tiers3"] = {dm: (round(tab[dm]["closed"]["calls"], 2), round(tab[dm]["tiers_3"]["calls"], 2)) for dm in D}
# §E candidates
ecand = {"L2": [], "L3": []}
for dm in D:
    d, rows = load(dm, "closed")
    for x in rows:
        if I(x, "L2Succeeded") >= 1: ecand["L2"].append((dm, x["Episode"], x["House"], x["Success"]))
        if I(x, "L3Succeeded") >= 1: ecand["L3"].append((dm, x["Episode"], x["House"], x["Success"]))
out["E_candidates"] = ecand
fails = []
for dm in D:
    d, rows = load(dm, "closed")
    fails += [(dm, x["Episode"], x["House"]) for x in rows if x["Success"] == "False" and x["DomainError"] == "False"]
out["D13_sample"] = rnd.sample(fails, min(5, len(fails)))
print(json.dumps(out, indent=1, ensure_ascii=False))
