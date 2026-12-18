from __future__ import annotations

"""Pair two settings of one domain house by house: Fisher exact test and the
L3 responses of the houses where only one setting succeeded.

Usage: python scripts/analysis/compare_settings.py <result root> <domain> <setting A> <setting B>
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import events, fisher_two_sided, load  # noqa: E402


def main(argv=None) -> int:
    root, dom, a, b = (argv or sys.argv[1:])[:4]
    da, la = load(root, dom, a)
    db, lb = load(root, dom, b)
    ra = {x["House"]: x for x in la}
    rb = {x["House"]: x for x in lb}
    sa = sum(x["Success"] == "True" for x in la)
    sb = sum(x["Success"] == "True" for x in lb)
    print("%s %d/%d vs %s %d/%d  Fisher p=%.3f"
          % (a, sa, len(la), b, sb, len(lb), fisher_two_sided(sa, sb, len(la), len(lb))))
    only_b = [h for h in ra if h in rb and ra[h]["Success"] == "False" and rb[h]["Success"] == "True"]
    only_a = [h for h in ra if h in rb and ra[h]["Success"] == "True" and rb[h]["Success"] == "False"]
    print("only %s succeeded:" % b, only_b)
    print("only %s succeeded:" % a, only_a)

    def l3(d, ep):
        return [" ".join(e["text"].split())[:260] for e in events(d, ep)
                if e["event"] == "llm_response"]

    for h in only_b[:3]:
        print("====", h)
        for name, d, r in ((a, da, ra), (b, db, rb)):
            print(" [%s]" % name)
            for t in l3(d, r[h]["Episode"]):
                print("   ", t)
    return 0


if __name__ == "__main__":
    sys.exit(main())
