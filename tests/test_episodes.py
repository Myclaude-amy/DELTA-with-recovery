from __future__ import annotations

import copy
import json
import os

from closed_loop.episodes import (EpisodeSpec, gt_problem, load_episodes,
                                  make_episode, make_episodes, save_episodes)
from closed_loop.naming import NameMap
from closed_loop.observer import OBSERVED_PREDICATES, observe
from closed_loop.pddl_io import parse_domain, parse_goal
from sim.fake_sim import FakeSim

FIX = os.path.join(os.path.dirname(__file__), "fixtures")
DOM = os.path.join(os.path.dirname(__file__), "..", "data", "pddl", "domain")


def load():
    with open(os.path.join(FIX, "mini_house.json")) as f:
        house = json.load(f)
    with open(os.path.join(FIX, "mini_metadata.json")) as f:
        meta = json.load(f)
    return house, meta


def extra(oid, typ, x, z, **kw):
    o = {"objectId": oid, "objectType": typ,
         "position": {"x": x, "y": 0.9, "z": z}, "parentReceptacles": [],
         "receptacleObjectIds": [], "pickupable": True, "receptacle": False,
         "openable": False, "isOpen": False, "dirtyable": False, "isDirty": False,
         "toggleable": False, "isToggled": False, "isPickedUp": False}
    o.update(kw)
    return o


def build(dining_extras=True):
    house, meta = load()
    meta = copy.deepcopy(meta)
    if dining_extras:
        meta["objects"] += [extra("ButterKnife|1", "ButterKnife", 2.0, 2.0),
                            extra("Spoon|1", "Spoon", 2.2, 2.0),
                            extra("Candle|1", "Candle", 2.4, 2.0),
                            extra("Bowl|1", "Bowl", 2.0, 3.0, dirtyable=True),
                            extra("Newspaper|1", "Newspaper", 6.0, 3.0),
                            extra("Towel|1", "Towel", 6.0, 2.0, dirtyable=True)]
    sim = FakeSim(house, meta)
    names = NameMap(sim.objects(), [r.name for r in sim.rooms()])
    return sim, names, meta["objects"]


def test_same_seed_same_episode():
    sim, names, objs = build()
    for dom in ("dining", "clean", "laundry"):
        a = make_episode(dom, "h1", objs, names, sim.rooms(), 7)
        b = make_episode(dom, "h1", objs, names, sim.rooms(), 7)
        assert a == b and a is not None


def test_different_seed_differs():
    sim, names, objs = build()
    setups = set()
    for s in range(12):
        e = make_episode("clean", "h1", objs, names, sim.rooms(), s)
        setups.add(json.dumps(e.setup, sort_keys=True))
    assert len(setups) > 1


def test_missing_required_object_returns_none():
    sim, names, objs = build(dining_extras=False)
    assert make_episode("dining", "h1", objs, names, sim.rooms(), 0) is None
    no_garbage = [o for o in objs if o["objectType"] != "GarbageCan"]
    assert make_episode("clean", "h1", no_garbage, names, sim.rooms(), 0) is None


def test_gt_goal_parses_and_unsatisfied_at_start():
    sim, names, objs = build()
    house, meta = load()
    for dom in ("dining", "clean", "laundry"):
        e = make_episode(dom, "h1", objs, names, sim.rooms(), 3)
        lits = parse_goal("(and %s)" % " ".join(e.gt_goal))
        assert lits and all(l.atom[0] in OBSERVED_PREDICATES for l in lits)
        sim.reset(e.setup)
        obs = observe(sim, names)
        assert any((l.atom in obs) != l.positive for l in lits), dom
    e = make_episode("dining", "h1", objs, names, sim.rooms(), 3)
    sim.reset(e.setup)
    obs = observe(sim, names)
    assert any(l.atom not in obs for l in parse_goal("(and %s)" % " ".join(e.gt_goal)))


def test_save_load_roundtrip(tmp_path):
    sim, names, objs = build()
    specs = make_episodes("clean", [("h1", objs, names, sim.rooms())], 3, 5)
    assert len(specs) == 3
    p = str(tmp_path / "eps.json")
    save_episodes(specs, p)
    assert load_episodes(p) == specs
    assert isinstance(load_episodes(p)[0], EpisodeSpec)


def test_gt_problem_renders():
    sim, names, objs = build()
    e = make_episode("laundry", "h1", objs, names, sim.rooms(), 1)
    with open(os.path.join(DOM, "thor_laundry_domain.pddl")) as f:
        dom = parse_domain(f.read())
    sim.reset(e.setup)
    init = observe(sim, names)
    objects = {n: names.type_of(n) and ("room" if names.type_of(n) == "room" else "item")
               for n in names.names()}
    text = gt_problem(e, dom, init, objects)
    assert "robot - agent" in text and "(:goal" in text


def test_non_dirtyable_never_chosen_and_none_if_only_those():
    sim, names, objs = build()
    objs = copy.deepcopy(objs)
    for o in objs:
        if o["objectId"] == "Towel|1":
            o["dirtyable"] = False
    for s in range(15):
        e = make_episode("laundry", "h1", objs, names, sim.rooms(), s)
        assert all(a["objectId"] != "Towel|1" for a in e.setup)
    only_bad = [o for o in objs if o["objectType"] not in ("Cloth", "Plate", "Bowl", "Mug")]
    assert make_episode("laundry", "h1", only_bad, names, sim.rooms(), 0) is None
    assert make_episode("clean", "h1", only_bad, names, sim.rooms(), 0) is None
    nd = copy.deepcopy(objs)
    for o in nd:
        o["dirtyable"] = False
    assert make_episode("laundry", "h1", nd, names, sim.rooms(), 0) is None
    assert make_episode("clean", "h1", nd, names, sim.rooms(), 0) is None


def test_static_facts():
    from closed_loop.episodes import static_facts
    sim, names, objs = build()
    with open(os.path.join(DOM, "thor_laundry_domain.pddl")) as f:
        laundry = parse_domain(f.read())
    with open(os.path.join(DOM, "thor_clean_domain.pddl")) as f:
        clean = parse_domain(f.read())
    facts = static_facts(laundry, sim.objects(), names, sim.rooms(), sim.neighbors())
    assert ("neighbor", "kitchen_1", "livingroom_1") in facts
    assert ("neighbor", "livingroom_1", "kitchen_1") in facts
    assert ("item_pickable", "plate_1") in facts
    assert ("item_pickable", "diningtable_1") not in facts
    assert ("item_accessible", "diningtable_1") in facts
    assert ("item_is_laundry_target", "laundryhamper_1") in facts
    assert ("item_is_sink", "sinkbasin_1") in facts
    assert all(f[0] in laundry.predicates for f in facts)
    assert not any(f[0] == "item_is_rubbish_bin" for f in facts)
    cf = static_facts(clean, sim.objects(), names, sim.rooms(), sim.neighbors())
    assert ("item_is_rubbish_bin", "garbagecan_1") in cf
    assert ("item_openable", "cabinet_1") in cf or "item_openable" not in clean.predicates
    # Dresser is the laundry target only when the house has no hamper (AI2-THOR
    # refuses Cloth on a Bed, so Bed cannot be the target)
    dresser = extra("Dresser|1", "Dresser", 10.0, 1.0, pickupable=False, receptacle=True)
    bed = extra("Bed|1", "Bed", 11.0, 1.0, pickupable=False, receptacle=True)
    with_dresser = sim.objects() + [dresser, bed]
    n2 = NameMap(with_dresser, [r.name for r in sim.rooms()])
    f2 = static_facts(laundry, with_dresser, n2, sim.rooms(), sim.neighbors())
    assert ("item_is_laundry_target", "dresser_1") not in f2
    no_hamper = [o for o in with_dresser if o["objectType"] != "LaundryHamper"]
    n3 = NameMap(no_hamper, [r.name for r in sim.rooms()])
    f3 = static_facts(laundry, no_hamper, n3, sim.rooms(), sim.neighbors())
    assert ("item_is_laundry_target", "dresser_1") in f3
    assert ("item_is_laundry_target", "bed_1") not in f3


def test_setup_dirty_uses_force_action():
    # AI2-THOR rejects DirtyObject on objects the agent cannot see unless forced
    sim, names, objs = build()
    seen = 0
    for dom in ("clean", "laundry"):
        for s in range(5):
            e = make_episode(dom, "h1", objs, names, sim.rooms(), s)
            for a in e.setup:
                if a["action"] == "DirtyObject":
                    seen += 1
                    assert a.get("forceAction") is True, a
            sim.reset(e.setup)  # FakeSim accepts and ignores forceAction
            assert any(o.get("isDirty") for o in sim.objects())
    assert seen


def test_goal_sentence_names_exact_instances():
    from closed_loop.episodes import goal_sentence
    dining = ["(item_on %s diningtable_1)" % n
              for n in ("plate_2", "fork_1", "butterknife_1", "spoon_1", "cup_1", "candle_1")]
    assert goal_sentence("dining", dining) == (
        "Set up the dining table: place plate_2, fork_1, butterknife_1, spoon_1 and cup_1 on "
        "diningtable_1. Also bring candle_1 to diningtable_1.")
    assert goal_sentence("dining", dining[:5]) == (
        "Set up the dining table: place plate_2, fork_1, butterknife_1, spoon_1 and cup_1 on "
        "diningtable_1.")
    clean = ["(item_in tissuebox_1 garbagecan_1)", "(item_in newspaper_1 garbagecan_1)",
             "(not (item_dirty plate_1))", "(not (item_dirty mug_2))"]
    assert goal_sentence("clean", clean) == (
        "Dispose of tissuebox_1 and newspaper_1 into garbagecan_1, and wash plate_1 and mug_2 "
        "in a sink.")
    laundry = ["(not (item_dirty cloth_1))", "(item_on cloth_1 laundryhamper_1)",
               "(not (item_dirty towel_2))", "(item_on towel_2 laundryhamper_1)"]
    assert goal_sentence("laundry", laundry) == (
        "Wash cloth_1 and towel_2 in a sink and put them on laundryhamper_1.")
    assert goal_sentence("laundry", ["(not (item_dirty cloth_1))", "(item_on cloth_1 dresser_1)"]) \
        == "Wash cloth_1 in a sink and put it on dresser_1."


def test_episode_goal_nl_names_every_gt_object():
    sim, names, objs = build()
    for dom in ("dining", "clean", "laundry"):
        for s in range(6):
            e = make_episode(dom, "h1", objs, names, sim.rooms(), s)
            for lit in parse_goal("(and %s)" % " ".join(e.gt_goal)):
                for arg in lit.atom[1:]:
                    assert arg in e.goal_nl, (dom, s, arg, e.goal_nl)


def test_example_subgoals_match_gt_and_parse():
    from llm.llm_utils import export_subgoal_list
    from closed_loop.episodes import example_subgoals
    gt = ["(not (item_dirty cloth_1))", "(item_on cloth_1 laundryhamper_1)"]
    nl, pddl = example_subgoals(gt)
    assert nl == ["Wash cloth_1 in the sink", "Put cloth_1 on laundryhamper_1"]
    assert pddl == ["\n    (:goal\n        (not (item_dirty cloth_1))\n    )\n",
                    "\n    (:goal\n        (item_on cloth_1 laundryhamper_1)\n    )\n"]
    # same style as the THOR entries of data/example.py, parseable by DELTA's helper
    from data.example import THOR_LAUNDRY
    assert pddl == THOR_LAUNDRY["subgoal_pddl"]
    resp = "".join("```" + p + "```\n" for p in pddl)
    assert len(export_subgoal_list(resp)) == 2
    nl, _ = example_subgoals(["(item_on plate_2 diningtable_1)",
                              "(item_in newspaper_1 garbagecan_1)"])
    assert nl == ["Place plate_2 on diningtable_1", "Dispose of newspaper_1 into garbagecan_1"]


def _house_with(types):
    """ProcTHOR-style house JSON: ids are '<Type>|...', children nested."""
    objs = [{"id": "%s|surface|1|%d" % (t, i), "children": []} for i, t in enumerate(types)]
    return {"objects": [{"id": "CounterTop|1|0", "children": objs}]}


def test_house_types_walks_children():
    from closed_loop.episodes import house_types
    assert house_types(_house_with(["Fork", "Plate"])) == {"CounterTop", "Fork", "Plate"}


def test_may_fit_matches_make_episode_requirements():
    from closed_loop.episodes import may_fit
    dining = {"DiningTable", "Plate", "Fork", "ButterKnife", "Spoon", "Cup"}
    assert may_fit("dining", dining)
    assert may_fit("dining", dining | {"Candle"})
    assert not may_fit("dining", dining - {"ButterKnife"})
    assert not may_fit("dining", dining - {"DiningTable"})
    clean = {"GarbageCan", "Newspaper", "Mug"}
    assert may_fit("clean", clean)
    assert not may_fit("clean", clean - {"GarbageCan"})
    assert not may_fit("clean", {"GarbageCan", "Mug"})
    assert not may_fit("clean", {"GarbageCan", "Newspaper"})
    assert may_fit("laundry", {"Cloth", "Dresser"})
    assert may_fit("laundry", {"Towel", "LaundryHamper"})
    assert not may_fit("laundry", {"Cloth", "Bed"})
    assert not may_fit("laundry", {"Cloth"})
    assert not may_fit("laundry", {"Dresser", "LaundryHamper"})


def test_may_fit_is_necessary_for_make_episode():
    """Whenever make_episode builds an episode, may_fit accepts the object types."""
    from closed_loop.episodes import may_fit
    sim, names, objects = build()
    types = {o["objectType"] for o in objects}
    for domain in ("dining", "clean", "laundry"):
        if make_episode(domain, "h", objects, names, sim.rooms(), 0) is not None:
            assert may_fit(domain, types), domain


def test_laundry_episode_uses_dresser_without_hamper():
    sim, names, objects = build()
    objs = [o for o in objects if o["objectType"] != "LaundryHamper"]
    objs += [extra("Dresser|1", "Dresser", 6.5, 2.0, pickupable=False, receptacle=True),
             extra("Bed|1", "Bed", 6.5, 3.0, pickupable=False, receptacle=True)]
    n = NameMap(objs, [r.name for r in sim.rooms()])
    spec = make_episode("laundry", "h", objs, n, sim.rooms(), 0)
    assert spec is not None
    assert all(g.endswith("dresser_1)") for g in spec.gt_goal if g.startswith("(item_on"))
    only_bed = [o for o in objs if o["objectType"] != "Dresser"]
    n2 = NameMap(only_bed, [r.name for r in sim.rooms()])
    assert make_episode("laundry", "h", only_bed, n2, sim.rooms(), 0) is None
