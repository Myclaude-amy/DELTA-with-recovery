from __future__ import annotations

import csv
import glob
import json
import os
import subprocess
import sys

import pytest

from tests.helpers import ROOT

COLUMNS = ["Episode", "House", "Domain", "Method", "Tiers", "Feedback", "FewShot", "LLM",
           "Success", "DomainError", "VALValid", "SubgoalsTotal", "SubgoalsCompleted",
           "FailExecution", "FailInfeasible", "FailPDDL", "L1Triggered", "L1Succeeded",
           "L2Triggered", "L2Succeeded", "L3Triggered", "L3Succeeded", "LLMCalls",
           "LLMTokens", "LLMSeconds", "PlanSeconds", "ActionsExecuted",
           "AllActionsSucceeded"]
FAKE = os.path.join(ROOT, "tests", "fixtures", "fake_llm_dining.json")


def run(method, out):
    return subprocess.run(
        [sys.executable, "delta_closed_loop.py", "--sim", "fake", "--method", method,
         "--domain", "dining", "--houses", "1", "--fake-llm-responses", FAKE,
         "--out", str(out)],
        cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        universal_newlines=True, timeout=600)


def read_log(out):
    logs = glob.glob(os.path.join(str(out), "*", "log.csv"))
    assert len(logs) == 1, logs
    with open(logs[0]) as f:
        rows = list(csv.reader(f))
    return os.path.dirname(logs[0]), rows[0], rows[1:]


def test_fake_smoke_run(tmp_path):
    p = run("closed", tmp_path)
    assert p.returncode == 0, p.stdout
    run_dir, header, rows = read_log(tmp_path)
    assert header == COLUMNS
    assert len(rows) == 1
    row = dict(zip(header, rows[0]))
    assert row["Success"] == "True", p.stdout
    assert row["Method"] == "closed" and row["Domain"] == "dining"
    assert row["VALValid"] == ""
    e = os.path.join(run_dir, "e_000")
    for name in ("scene_graph.json", "stages.json", "episode.json", "events.jsonl",
                 "result.json"):
        assert os.path.isfile(os.path.join(e, name)), name
    with open(os.path.join(e, "events.jsonl")) as f:
        events = [json.loads(l) for l in f if l.strip()]
    assert any(ev["event"] == "action" for ev in events)
    assert "Success rate: 100.00%" in p.stdout
    assert "Domain error rate: 0.00%" in p.stdout
    assert "Skipped: 0" in p.stdout


@pytest.mark.parametrize("method", ["open", "cape"])
def test_fake_smoke_run_baselines(tmp_path, method):
    p = run(method, tmp_path)
    assert p.returncode == 0, p.stdout
    _, header, rows = read_log(tmp_path)
    assert header == COLUMNS and len(rows) == 1
    row = dict(zip(header, rows[0]))
    assert row["Method"] == method
    if method == "open":
        assert row["LLMCalls"] == "0"


def test_entry_has_no_heavy_imports():
    code = ("import sys, delta_closed_loop, sim.thor_sim\n"
            "bad = [m for m in ('ai2thor', 'prior', 'pddlgym', 'planner', 'llm.llm')"
            " if m in sys.modules]\n"
            "assert not bad, bad\n")
    subprocess.check_call([sys.executable, "-c", code], cwd=ROOT)


def test_failing_episode_is_skipped_not_fatal(tmp_path, monkeypatch, capsys):
    import delta_closed_loop as dcl

    def boom(*a, **kw):
        raise RuntimeError("setup PlaceObjectAtPoint(x) failed: blocked")

    monkeypatch.setattr(dcl, "run_one", boom)
    rc = dcl.main(["--sim", "fake", "--method", "closed", "--domain", "dining",
                   "--houses", "1", "--fake-llm-responses", FAKE, "--out", str(tmp_path)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Skipped: 1" in out and "Success rate: 0.00%" in out
    run_dir, header, rows = read_log(tmp_path)
    assert header == COLUMNS and rows == []
    with open(os.path.join(run_dir, "skipped.jsonl")) as f:
        recs = [json.loads(l) for l in f]
    assert recs == [{"episode": 0, "house": "mini_test_0",
                     "reason": "RuntimeError: setup PlaceObjectAtPoint(x) failed: blocked"}]
