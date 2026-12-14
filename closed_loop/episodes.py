from __future__ import annotations

import json
import random
from dataclasses import asdict, dataclass
from typing import Dict, List, Optional, Set, Tuple

from closed_loop.naming import NameMap
from closed_loop.pddl_io import Atom, Domain, Problem, parse_goal, render_problem
from sim.interface import Room, room_of

_DINING_TYPES = ["Plate", "Fork", "ButterKnife", "Spoon", "Cup", "Candle"]
_TRASH_TYPES = ["TissueBox", "Newspaper"]
_DISH_TYPES = ["Plate", "Bowl", "Mug"]
_LINEN_TYPES = ["Cloth", "Towel"]
# laundry target when the house has no LaundryHamper (only ~1% of houses do).
# Not Bed: AI2-THOR refuses Cloth on a Bed (PutObject "cannot be placed").
_LAUNDRY_FALLBACK = "Dresser"


@dataclass
class EpisodeSpec:
    house_id: str
    domain: str
    seed: int
    setup: List[dict]
    goal_nl: str
    gt_goal: List[str]


def house_types(house: dict) -> Set[str]:
    """Object types named in a ProcTHOR house JSON (ids are ``<Type>|...``,
    children nested). Matches the simulator's objectType except for structure
    (Floor, Wall, Doorway), which no domain needs."""
    out = set()  # type: Set[str]
    stack = list(house.get("objects") or [])
    while stack:
        o = stack.pop()
        out.add(str(o.get("id", "")).split("|")[0])
        stack.extend(o.get("children") or [])
    return out


def may_fit(domain: str, types: Set[str]) -> bool:
    """Necessary type conditions for ``make_episode(domain, ...)`` to return an
    episode; used to skip houses without loading them in the simulator."""
    types = set(types)
    if domain == "dining":
        return "DiningTable" in types and all(t in types for t in _DINING_TYPES if t != "Candle")
    if domain == "clean":
        return ("GarbageCan" in types and bool(types & set(_TRASH_TYPES))
                and bool(types & set(_DISH_TYPES)))
    if domain == "laundry":
        return bool(types & set(_LINEN_TYPES)) and bool(types & {"LaundryHamper", _LAUNDRY_FALLBACK})
    raise ValueError("unknown domain %r" % domain)


def _of_type(objects: List[dict], types) -> List[dict]:
    return sorted((o for o in objects if o["objectType"] in types),
                  key=lambda o: o["objectId"])


def _room_point(room: Room, rooms: List[Room]) -> Optional[dict]:
    """A point that ``room_of`` maps into ``room``: the vertex centroid if it
    lies inside, else the first grid point (0.5 step) that does."""
    xs = [p[0] for p in room.polygon]
    zs = [p[1] for p in room.polygon]
    cands = [(sum(xs) / len(xs), sum(zs) / len(zs))]
    x = min(xs) + 0.25
    while x < max(xs):
        z = min(zs) + 0.25
        while z < max(zs):
            cands.append((x, z))
            z += 0.5
        x += 0.5
    for cx, cz in cands:
        if room_of(cx, cz, rooms) == room.name:
            return {"x": cx, "y": 0.9, "z": cz}
    return None


def make_episode(domain: str, house_id: str, objects: List[dict], names: NameMap,
                 rooms: List[Room], seed: int) -> Optional[EpisodeSpec]:
    """Deterministic for the same (domain, house_id, objects, seed); uses a
    local ``random.Random`` and iterates objects in sorted objectId order."""
    rng = random.Random(seed)
    setup = []  # type: List[dict]
    goal = []  # type: List[str]
    if domain == "dining":
        tables = _of_type(objects, ["DiningTable"])
        if not tables:
            return None
        table = tables[0]
        for t in _DINING_TYPES:
            c = _of_type(objects, [t])
            if not c:
                if t == "Candle":
                    continue
                return None
            off = [o for o in c if table["objectId"] not in (o.get("parentReceptacles") or [])]
            o = rng.choice(off or c)
            goal.append("(item_on %s %s)" % (names.to_pddl(o["objectId"]),
                                             names.to_pddl(table["objectId"])))
    elif domain == "clean":
        cans = _of_type(objects, ["GarbageCan"])
        trash = _of_type(objects, _TRASH_TYPES)
        dishes = [o for o in _of_type(objects, _DISH_TYPES) if o.get("dirtyable")]
        if not cans or not trash or not dishes or not rooms:
            return None
        can = names.to_pddl(cans[0]["objectId"])
        for o in rng.sample(trash, rng.randint(1, min(2, len(trash)))):
            room = rng.choice(rooms)
            pt = _room_point(room, rooms)
            if pt is None:
                return None
            setup.append({"action": "PlaceObjectAtPoint", "objectId": o["objectId"],
                          "position": pt})
            goal.append("(item_in %s %s)" % (names.to_pddl(o["objectId"]), can))
        for o in rng.sample(dishes, min(2, len(dishes))):
            setup.append({"action": "DirtyObject", "objectId": o["objectId"],
                          "forceAction": True})
            goal.append("(not (item_dirty %s))" % names.to_pddl(o["objectId"]))
    elif domain == "laundry":
        linen = [o for o in _of_type(objects, _LINEN_TYPES) if o.get("dirtyable")]
        targets = _of_type(objects, ["LaundryHamper"]) or _of_type(objects, [_LAUNDRY_FALLBACK])
        if not linen or not targets:
            return None
        tgt = names.to_pddl(targets[0]["objectId"])
        for o in rng.sample(linen, rng.randint(1, min(2, len(linen)))):
            n = names.to_pddl(o["objectId"])
            setup.append({"action": "DirtyObject", "objectId": o["objectId"],
                          "forceAction": True})
            goal.append("(not (item_dirty %s))" % n)
            goal.append("(item_on %s %s)" % (n, tgt))
    else:
        raise ValueError("unknown domain %r" % domain)
    return EpisodeSpec(house_id=house_id, domain=domain, seed=seed, setup=setup,
                       goal_nl=goal_sentence(domain, goal), gt_goal=goal)


def _join(names: List[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return "%s and %s" % (", ".join(names[:-1]), names[-1])


def _unique(seq) -> List[str]:
    out = []  # type: List[str]
    for x in seq:
        if x not in out:
            out.append(x)
    return out


def goal_sentence(domain: str, gt_goal: List[str]) -> str:
    """Per-episode NL goal naming exactly the instances of ``gt_goal`` (the
    generic THOR_* "goal" of data/example.py does not identify them)."""
    lits = parse_goal("(and %s)" % " ".join(gt_goal))
    if domain == "dining":
        on = [l.atom for l in lits if l.positive and l.atom[0] == "item_on"]
        table = on[0][2]
        items = [a[1] for a in on if not a[1].startswith("candle_")]
        candles = [a[1] for a in on if a[1].startswith("candle_")]
        text = "Set up the dining table: place %s on %s." % (_join(items), table)
        if candles:
            text += " Also bring %s to %s." % (_join(candles), table)
        return text
    if domain == "clean":
        trash = [l.atom for l in lits if l.positive and l.atom[0] == "item_in"]
        dishes = [l.atom[1] for l in lits if not l.positive and l.atom[0] == "item_dirty"]
        return "Dispose of %s into %s, and wash %s in a sink." % (
            _join([a[1] for a in trash]), _join(_unique(a[2] for a in trash)), _join(dishes))
    if domain == "laundry":
        on = [l.atom for l in lits if l.positive and l.atom[0] == "item_on"]
        linen = [a[1] for a in on]
        return "Wash %s in a sink and put %s on %s." % (
            _join(linen), "them" if len(linen) > 1 else "it", _join(_unique(a[2] for a in on)))
    raise ValueError("unknown domain %r" % domain)


def example_subgoals(gt_goal: List[str]) -> Tuple[List[str], List[str]]:
    """(NL subgoals, PDDL subgoal blocks) for an in-context example episode: one
    single-literal subgoal per gt literal, in gt order, in the style of the
    THOR_* "subgoal"/"subgoal_pddl" entries of data/example.py."""
    nl = []  # type: List[str]
    pddl = []  # type: List[str]
    for g, lit in zip(gt_goal, parse_goal("(and %s)" % " ".join(gt_goal))):
        a = lit.atom
        if not lit.positive and a[0] == "item_dirty":
            nl.append("Wash %s in the sink" % a[1])
        elif lit.positive and a[0] == "item_in":
            nl.append("Dispose of %s into %s" % (a[1], a[2]))
        elif lit.positive and a[0] == "item_on" and (a[2].startswith("diningtable_")):
            nl.append("Place %s on %s" % (a[1], a[2]))
        elif lit.positive and a[0] == "item_on":
            nl.append("Put %s on %s" % (a[1], a[2]))
        else:
            nl.append("Achieve %s" % g)
        pddl.append("\n    (:goal\n        %s\n    )\n" % " ".join(g.split()))
    return nl, pddl


def make_episodes(domain: str,
                  houses: List[Tuple[str, List[dict], NameMap, List[Room]]],
                  n_per_house: int, seed: int) -> List[EpisodeSpec]:
    rng = random.Random(seed)
    out = []  # type: List[EpisodeSpec]
    for house_id, objects, names, rooms in houses:
        for _ in range(n_per_house):
            spec = make_episode(domain, house_id, objects, names, rooms,
                                rng.randrange(2 ** 31))
            if spec is not None:
                out.append(spec)
    return out


def gt_problem(spec: EpisodeSpec, ref_domain: Domain, init: Set[Atom],
               objects: Dict[str, str]) -> str:
    """Render a VAL-ready problem: observed init + the episode's gt_goal.

    ``objects`` maps name -> reference-domain type (agent/room/item); ``robot``
    is added as agent, and any name used in init/goal but missing is typed item.
    """
    objs = dict(objects)
    objs.setdefault("robot", "agent")
    goal = parse_goal("(and %s)" % " ".join(spec.gt_goal))
    for atom in list(init) + [l.atom for l in goal]:
        for arg in atom[1:]:
            objs.setdefault(arg, "item")
    return render_problem(Problem(
        name="gt_%s_%s_%d" % (spec.domain, spec.house_id, spec.seed),
        domain=ref_domain.name, objects=objs, init=set(init), goal=goal))


# unobserved static predicates of the reference domains -> THOR objectTypes
_TYPE_PREDICATES = {
    "item_is_dining_table": ("DiningTable",),
    "item_is_sink": ("SinkBasin",),
    "item_is_rubbish_bin": ("GarbageCan",),
    "item_is_laundry_target": ("LaundryHamper",),
}


def static_facts(ref_domain: Domain, objects: List[dict], names: NameMap,
                 rooms: List[Room], neighbors) -> Set[Atom]:
    """Static (never observed) facts of the reference domain for this house.

    neighbor (both directions), item_pickable (pickupable), item_accessible
    (every named object), item_openable (openable) and the item_is_* type
    predicates; item_is_laundry_target falls back to Dresser when the house has
    no LaundryHamper. Only predicates declared in ``ref_domain`` are returned.
    ``rooms`` is accepted for symmetry with the other builders (neighbors
    already name the rooms)."""
    facts = set()  # type: Set[Atom]
    for a, b in neighbors:
        facts.add(("neighbor", a, b))
        facts.add(("neighbor", b, a))
    types = {o["objectType"] for o in objects}
    type_preds = dict(_TYPE_PREDICATES)
    if "LaundryHamper" not in types:
        type_preds["item_is_laundry_target"] = (_LAUNDRY_FALLBACK,)
    for o in objects:
        try:
            n = names.to_pddl(o["objectId"])
        except KeyError:
            continue
        facts.add(("item_accessible", n))
        if o.get("pickupable"):
            facts.add(("item_pickable", n))
        if o.get("openable"):
            facts.add(("item_openable", n))
        for pred, otypes in type_preds.items():
            if o["objectType"] in otypes:
                facts.add((pred, n))
    return {f for f in facts if f[0] in ref_domain.predicates}


def save_episodes(specs: List[EpisodeSpec], path: str) -> None:
    with open(path, "w") as f:
        json.dump([asdict(s) for s in specs], f, indent=2)


def load_episodes(path: str) -> List[EpisodeSpec]:
    with open(path) as f:
        return [EpisodeSpec(**d) for d in json.load(f)]
