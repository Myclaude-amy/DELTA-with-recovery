from __future__ import annotations

"""Shared helpers for the analysis scripts.

A result root holds one run per domain and setting: ``<root>/<domain>/<setting>/``
(the layout of ``results/<llm>/`` in this repo) or, for fresh runs of
``scripts/run_closed_loop.sh``, ``<root>/<domain>/<setting>/<timestamp>/`` (the
newest timestamp is used). Each run has ``log.csv`` and one ``e_XXX/`` folder
per episode.
"""

import csv
import glob
import json
import os
from math import comb
from typing import List, Tuple

DOMAINS = ["dining", "clean", "laundry"]
SETTINGS = ["open", "cape", "closed", "tiers_3", "tiers_2_3", "fb_success", "fb_implicit",
            "no_few_shot"]


def run_dir(root: str, domain: str, setting: str) -> str:
    d = os.path.join(root, domain, setting)
    if os.path.exists(os.path.join(d, "log.csv")):
        return d
    subs = sorted(glob.glob(os.path.join(d, "*", "log.csv")))
    if not subs:
        raise FileNotFoundError("no log.csv under %s" % d)
    return os.path.dirname(subs[-1])


def load(root: str, domain: str, setting: str) -> Tuple[str, List[dict]]:
    d = run_dir(root, domain, setting)
    with open(os.path.join(d, "log.csv")) as f:
        return d, list(csv.DictReader(f))


def episode_dir(run: str, episode) -> str:
    return os.path.join(run, "e_%03d" % int(episode))


def events(run: str, episode) -> List[dict]:
    with open(os.path.join(episode_dir(run, episode), "events.jsonl")) as f:
        return [json.loads(line) for line in f if line.strip()]


def all_event_files(root: str, setting: str = "*", domain: str = "*") -> List[str]:
    """events.jsonl files of every episode, for either layout."""
    out = []
    for dom in (DOMAINS if domain == "*" else [domain]):
        for s in (SETTINGS if setting == "*" else [setting]):
            try:
                d = run_dir(root, dom, s)
            except FileNotFoundError:
                continue
            out += sorted(glob.glob(os.path.join(d, "e_*", "events.jsonl")))
    return out


def fisher_two_sided(k1: int, k2: int, n1: int, n2: int) -> float:
    """Two-sided Fisher exact test for successes k1/n1 vs k2/n2."""
    tot = k1 + k2

    def p(k):
        return comb(n1, k) * comb(n2, tot - k) / comb(n1 + n2, tot)

    obs = p(k1)
    return sum(p(k) for k in range(max(0, tot - n2), min(n1, tot) + 1) if p(k) <= obs + 1e-12)
