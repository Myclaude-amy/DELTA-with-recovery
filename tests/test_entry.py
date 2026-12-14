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
    assert len(recs) == 1
    tb = recs[0].pop("traceback")
    assert recs == [{"episode": 0, "house": "mini_test_0",
                     "reason": "RuntimeError: setup PlaceObjectAtPoint(x) failed: blocked"}]
    assert "Traceback (most recent call last)" in tb
    assert "Traceback" not in out  # verification C1: no traceback on the console


def test_thor_backend_restart_drops_controller():
    import delta_closed_loop as dcl

    class Ctl:
        stopped = 0

        def stop(self):
            Ctl.stopped += 1

    b = dcl.ThorBackend("CloudRendering")
    b.controller = Ctl()
    b.restart()
    assert b.controller is None and Ctl.stopped == 1
    b.restart()  # no controller: no-op
    assert Ctl.stopped == 1


def _fixture(tmp_path, name, mutate):
    with open(FAKE) as f:
        data = json.load(f)
    mutate(data["stages"])
    p = tmp_path / name
    with open(str(p), "w") as f:
        json.dump(data, f)
    return str(p)


def _run_main(responses, out, cache=None, method="closed"):
    argv = [sys.executable, "delta_closed_loop.py", "--sim", "fake", "--method", method,
            "--domain", "dining", "--houses", "1", "--fake-llm-responses", responses,
            "--out", str(out)]
    if cache is not None:
        argv += ["--cache-dir", str(cache)]
    return subprocess.run(argv, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          universal_newlines=True, timeout=600)


def _only_row(out):
    run_dir, header, rows = read_log(out)
    assert header == COLUMNS and len(rows) == 1
    assert not os.path.exists(os.path.join(run_dir, "skipped.jsonl"))
    return run_dir, dict(zip(header, rows[0]))


def test_bad_prune_response_is_failed_and_cached(tmp_path):
    def bad_prune(st):
        st[1] = "I would keep the plate and the fork."  # no [...] list

    resp = _fixture(tmp_path, "bad_prune.json", bad_prune)
    cache = tmp_path / "cache"
    p = _run_main(resp, tmp_path / "out1", cache)
    assert p.returncode == 0, p.stdout
    run_dir, row = _only_row(tmp_path / "out1")
    assert row["Success"] == "False" and row["DomainError"] == "False"
    assert row["FailPDDL"] == "1"
    with open(os.path.join(run_dir, "e_000", "stages.json")) as f:
        stages = json.load(f)
    assert stages["error"].startswith("prune:")
    with open(os.path.join(run_dir, "e_000", "events.jsonl")) as f:
        events = [json.loads(l) for l in f if l.strip()]
    assert any(ev["event"] == "failure" and ev["type"] == "pddl_error" for ev in events)
    # second run with the same cache and no canned responses at all: served from cache
    empty = _fixture(tmp_path, "empty.json", lambda st: st.clear())
    p = _run_main(empty, tmp_path / "out2", cache, method="cape")
    assert p.returncode == 0, p.stdout
    run_dir2, row2 = _only_row(tmp_path / "out2")
    assert row2["FailPDDL"] == "1"
    with open(os.path.join(run_dir2, "e_000", "stages.json")) as f:
        assert json.load(f) == stages


def test_garbage_domain_and_problem_is_domain_error(tmp_path):
    def garbage(st):
        st[0] = "```\n(define (domain broken (:action\n```"
        st[2] = "```\n(define (problem p) (:init (oops\n```"

    p = _run_main(_fixture(tmp_path, "garbage.json", garbage), tmp_path / "out")
    assert p.returncode == 0, p.stdout
    _, row = _only_row(tmp_path / "out")
    assert row["DomainError"] == "True" and row["Success"] == "False"
    assert row["FailPDDL"] == "0"


def test_no_subgoals_is_pddl_failure(tmp_path):
    def no_subgoals(st):
        st[3] = "I cannot decompose this task."

    p = _run_main(_fixture(tmp_path, "nosg.json", no_subgoals), tmp_path / "out")
    assert p.returncode == 0, p.stdout
    _, row = _only_row(tmp_path / "out")
    assert row["Success"] == "False" and row["DomainError"] == "False"
    assert row["FailPDDL"] == "1" and row["SubgoalsTotal"] == "0"


def test_simulator_crash_mid_episode_is_skipped(tmp_path, monkeypatch, capsys):
    import delta_closed_loop as dcl

    restarts = []
    real_sim = dcl.FakeBackend.sim

    def crashing_sim(self, house):
        sim = real_sim(self, house)

        def step(action, **kw):
            raise RuntimeError("Unity process exited")

        sim.step = step
        return sim

    monkeypatch.setattr(dcl.FakeBackend, "sim", crashing_sim)
    monkeypatch.setattr(dcl.FakeBackend, "restart", lambda self: restarts.append(1))
    rc = dcl.main(["--sim", "fake", "--method", "closed", "--domain", "dining",
                   "--houses", "1", "--fake-llm-responses", FAKE, "--out", str(tmp_path)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Skipped: 1" in out and "Traceback" not in out
    run_dir, header, rows = read_log(tmp_path)
    assert rows == []
    with open(os.path.join(run_dir, "skipped.jsonl")) as f:
        recs = [json.loads(l) for l in f]
    assert len(recs) == 1 and recs[0]["reason"].startswith("InfraError")
    assert "Unity process exited" in recs[0]["reason"]
    assert "Traceback" in recs[0]["traceback"]
    assert restarts == [1]
    # the partial event log is kept for diagnosis
    with open(os.path.join(run_dir, "e_000", "events.jsonl")) as f:
        evs = [json.loads(l)["event"] for l in f if l.strip()]
    assert "infra_error" in evs


@pytest.mark.parametrize("qry", ["thor_dining", "thor_clean", "thor_laundry"])
def test_example_is_consistent_with_its_episode(qry):
    import delta_closed_loop as dcl
    from closed_loop.delta_stages import EXAMPLE_FOR
    from closed_loop.episodes import make_episode
    from closed_loop.pddl_io import parse_goal, parse_problem
    from llm.llm_utils import export_subgoal_list

    backend = dcl.FakeBackend()
    ex = dcl.build_example(backend, qry, "train", 0)
    info, _ = dcl.load_house(backend, ex.house_id, backend.house)
    spec = make_episode(EXAMPLE_FOR[qry][len("thor_"):], ex.house_id, info.objects,
                        info.names, info.rooms, 0)
    ov = ex.override
    assert ov["goal"] == spec.goal_nl
    gt = [str(l) for l in parse_goal("(and %s)" % " ".join(spec.gt_goal))]
    resp = "".join("```" + p + "```\n" for p in ov["subgoal_pddl"])
    subgoals = export_subgoal_list(resp)
    assert len(subgoals) == len(ov["subgoal"]) == len(spec.gt_goal)
    assert [str(l) for sg in subgoals for l in parse_goal(sg)] == gt
    gt_objs = {a for l in parse_goal("(and %s)" % " ".join(spec.gt_goal)) for a in l.atom[1:]}
    assert gt_objs <= set(ov["item_keep"])
    if EXAMPLE_FOR[qry] != "thor_dining":
        assert "sinkbasin_1" in ov["item_keep"]
    # the example problem declares exactly the kept items (plus rooms and robot)
    objs = parse_problem(ex.problem_text).objects
    assert {n for n, t in objs.items() if t == "item"} == set(ov["item_keep"])


def _fake_args(out, *extra):
    return ["--sim", "fake", "--method", "closed", "--domain", "dining", "--houses", "1",
            "--episodes-per-house", "2", "--fake-llm-responses", FAKE, "--out", str(out)] + list(extra)


def test_quota_stop_then_resume(tmp_path, monkeypatch):
    import delta_closed_loop as entry
    from closed_loop.api_llm import QuotaExhausted

    real = entry.run_one

    def quota_on_second(idx, *a, **k):
        if idx == 1:
            raise QuotaExhausted("google daily quota spent")
        return real(idx, *a, **k)

    monkeypatch.setattr(entry, "run_one", quota_on_second)
    assert entry.main(_fake_args(tmp_path)) == entry.QUOTA_EXIT
    (run_dir,) = [p for p in tmp_path.iterdir() if p.is_dir()]
    assert not (run_dir / "DONE").exists()
    assert len(list(csv.reader(open(run_dir / "log.csv")))) == 2  # header + episode 0

    monkeypatch.setattr(entry, "run_one", real)
    assert entry.main(_fake_args(tmp_path, "--resume")) == 0
    assert [p for p in tmp_path.iterdir() if p.is_dir()] == [run_dir]  # same run dir
    rows = list(csv.reader(open(run_dir / "log.csv")))
    assert rows[0] == COLUMNS and [r[0] for r in rows[1:]] == ["0", "1"]
    assert (run_dir / "DONE").exists()

    assert entry.main(_fake_args(tmp_path, "--resume")) == 0  # already finished: no-op
    assert len(list(csv.reader(open(run_dir / "log.csv")))) == 3


def test_resume_refuses_other_settings(tmp_path, monkeypatch):
    import delta_closed_loop as entry
    from closed_loop.api_llm import QuotaExhausted

    def quota(idx, *a, **k):
        raise QuotaExhausted("spent")

    monkeypatch.setattr(entry, "run_one", quota)
    assert entry.main(_fake_args(tmp_path)) == entry.QUOTA_EXIT
    assert entry.main(_fake_args(tmp_path, "--resume", "--feedback", "implicit")) == 2


def test_resume_without_previous_run_starts_new(tmp_path):
    import delta_closed_loop as entry
    assert entry.main(_fake_args(tmp_path, "--resume")) == 0
    (run_dir,) = [p for p in tmp_path.iterdir() if p.is_dir()]
    assert (run_dir / "DONE").exists() and (run_dir / "config.json").exists()


def test_prefilter_skips_houses_without_loading_them():
    """select_houses / build_example do not load houses the backend's prefilter rejects."""
    import delta_closed_loop as dcl

    class Backend(dcl.FakeBackend):
        def __init__(self):
            super().__init__()
            self.loaded = 0

        def houses(self, split, start=0):
            for i in range(start, 3):
                yield "%s_%d" % (split, i), self.house

        def prefilter(self, house_id, house, domain):
            return house_id.endswith("_2")

        def sim(self, house):
            self.loaded += 1
            return super().sim(house)

    b = Backend()
    infos = dcl.select_houses(b, "dining", "test", 1)
    assert [i.house_id for i in infos] == ["test_2"] and b.loaded == 1
    b.loaded = 0
    ex = dcl.build_example(b, "thor_clean", "train", 0)
    assert ex.house_id == "train_2" and b.loaded == 1


def test_thor_backend_prefilter_uses_house_json():
    import delta_closed_loop as dcl
    b = dcl.ThorBackend("CloudRendering")
    house = {"objects": [{"id": "GarbageCan|1", "children": [{"id": "Newspaper|1|2"}]},
                         {"id": "Mug|3|4"}]}
    assert b.prefilter("h", house, "clean")
    assert not b.prefilter("h", house, "dining")
