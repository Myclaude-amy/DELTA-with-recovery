from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

from closed_loop.naming import NameMap
from closed_loop.pddl_io import Domain, parse_action_str
from sim.interface import Room, room_of

TRANSLATABLE = {"goto": 3, "pick": 3, "drop": 3, "open": 3, "close": 3,
                "pick_from": 4, "place_on": 4, "dispose": 4, "wash": 4}

# argument kinds per action: A agent, R room, I item/object
_KINDS = {
    "goto": "ARR", "pick": "AIR", "drop": "AIR", "open": "AIR", "close": "AIR",
    "pick_from": "AIIR", "place_on": "AIIR", "dispose": "AIIR", "wash": "AIIR",
}


def check_alignment(llm_domain: Domain, ref_domain: Domain) -> List[str]:
    problems = []  # type: List[str]
    for name, act in llm_domain.actions.items():
        if name not in TRANSLATABLE:
            problems.append("action %s is not executable" % name)
            continue
        if len(act.params) != TRANSLATABLE[name]:
            problems.append("action %s has %d parameters, expected %d"
                            % (name, len(act.params), TRANSLATABLE[name]))
        if name not in ref_domain.actions:
            problems.append("action %s is not in the reference domain" % name)
    return problems


@dataclass
class ActionOutcome:
    success: bool
    thor_error: str
    thor_actions: List[str]
    pddl_action: str


class Executor:
    def __init__(self, sim, names: NameMap, rooms: Sequence[Room]):
        self.sim = sim
        self.names = names
        self.rooms = list(rooms)
        self._room_by_name = {r.name: r for r in self.rooms}

    # ---- helpers ----
    def _obj(self, object_id: str) -> Optional[dict]:
        for o in self.sim.objects():
            if o["objectId"] == object_id:
                return o
        return None

    def _agent_room(self) -> Optional[str]:
        p = self.sim.agent()["position"]
        return room_of(p["x"], p["z"], self.rooms)

    def _positions_in(self, room: str) -> List[dict]:
        r = self._room_by_name[room]
        return [p for p in self.sim.reachable_positions()
                if room_of(p["x"], p["z"], [r]) == room]

    def _issue(self, outcome_actions: List[str], action: str, **kw) -> str:
        outcome_actions.append(action)
        res = self.sim.step(action, **kw)
        return "" if res.success else (res.error or "action failed")

    def _approach(self, acts: List[str], object_id: str, attempt: int) -> str:
        o = self._obj(object_id)
        if o is None:
            return "object not found"
        room = self._agent_room()
        cands = self._positions_in(room) if room in self._room_by_name else []
        if not cands:
            return "no reachable position"
        ox, oz = o["position"]["x"], o["position"]["z"]
        cands.sort(key=lambda p: math.hypot(p["x"] - ox, p["z"] - oz))
        p = cands[min(attempt, len(cands) - 1)]
        dx, dz = ox - p["x"], oz - p["z"]
        yaw = 0.0
        if abs(dx) > 1e-9 or abs(dz) > 1e-9:
            yaw = round(math.degrees(math.atan2(dx, dz)) / 90.0) * 90 % 360
        return self._issue(acts, "Teleport", position=dict(p),
                           rotation={"x": 0, "y": float(yaw), "z": 0})

    def _approach_interactable(self, acts: List[str], object_id: str, attempt: int) -> str:
        """Teleport to an AI2-THOR interactable pose for the object in the agent's
        room (nearest distinct position first; ``attempt`` picks the next one).

        The nearest reachable position does not see items on the floor at the
        agent's feet (0 of 20 floor-placed items picked up in a diagnostic, 19 of
        20 from interactable poses). Falls back to ``_approach`` when the sim
        offers no poses for the object in this room."""
        get = getattr(self.sim, "interactable_poses", None)
        o = self._obj(object_id)
        room = self._agent_room()
        poses = []  # type: List[dict]
        if get is not None and o is not None and room in self._room_by_name:
            try:
                poses = [p for p in get(object_id)
                         if room_of(p["x"], p["z"], [self._room_by_name[room]]) == room]
            except Exception:  # noqa: BLE001 - pose query failure: use the plain approach
                poses = []
        if not poses:
            return self._approach(acts, object_id, attempt)
        ox, oz = o["position"]["x"], o["position"]["z"]
        poses.sort(key=lambda p: (math.hypot(p["x"] - ox, p["z"] - oz),
                                  bool(p.get("standing", True))))
        distinct = []  # type: List[dict]
        seen = set()
        for p in poses:
            key = (round(p["x"], 3), round(p["z"], 3))
            if key not in seen:
                seen.add(key)
                distinct.append(p)
        p = distinct[min(attempt, len(distinct) - 1)]
        return self._issue(acts, "Teleport", position={"x": p["x"], "y": p["y"], "z": p["z"]},
                           rotation={"x": 0, "y": float(p["rotation"]), "z": 0},
                           horizon=float(p["horizon"]), standing=bool(p.get("standing", True)))

    def _find_in_room(self, otype: str) -> Optional[str]:
        room = self._agent_room()
        for o in self.sim.objects():
            if o["objectType"] != otype:
                continue
            if room_of(o["position"]["x"], o["position"]["z"], self.rooms) == room:
                return o["objectId"]
        return None

    # ---- main ----
    def run(self, pddl_action: str, attempt: int = 0) -> ActionOutcome:
        def fail(err, acts=None):
            return ActionOutcome(False, err, acts or [], pddl_action)

        try:
            name, args = parse_action_str(pddl_action)
        except Exception as e:  # noqa: BLE001
            return fail("unparseable action: %s" % e)
        if name not in TRANSLATABLE:
            return fail("untranslatable action %s" % name)
        if len(args) != TRANSLATABLE[name]:
            return fail("action %s expects %d args, got %d" % (name, TRANSLATABLE[name], len(args)))

        ids = []  # type: List[str]
        room_args = []  # type: List[str]
        for kind, a in zip(_KINDS[name], args):
            if kind == "A":
                continue
            if kind == "R":
                if a not in self._room_by_name:
                    return fail("unknown object %s" % a)
                room_args.append(a)
                continue
            try:
                if self.names.type_of(a) == "room":
                    return fail("unknown object %s" % a)
                ids.append(self.names.to_thor(a))
            except KeyError:
                return fail("unknown object %s" % a)

        acts = []  # type: List[str]

        def done(err):
            return ActionOutcome(err == "", err, acts, pddl_action)

        if name == "goto":
            cands = self._positions_in(room_args[1])
            if not cands:
                return fail("no reachable position")
            poly = self._room_by_name[room_args[1]].polygon
            cx = sum(v[0] for v in poly) / len(poly)
            cz = sum(v[1] for v in poly) / len(poly)
            cands.sort(key=lambda p: math.hypot(p["x"] - cx, p["z"] - cz))
            p = cands[min(attempt, len(cands) - 1)]
            return done(self._issue(acts, "Teleport", position=dict(p),
                                    rotation={"x": 0, "y": 0.0, "z": 0}))
        if name == "drop":
            # without force AI2-THOR refuses when the held item touches the agent or
            # furniture (2 of 14 drops in a diagnostic; 5 of 5 with force)
            return done(self._issue(acts, "DropHandObject", forceAction=True))
        if name in ("pick", "pick_from"):
            err = self._approach_interactable(acts, ids[0], attempt)
            if not err:
                err = self._issue(acts, "PickupObject", objectId=ids[0])
            return done(err)
        if name in ("place_on", "dispose"):
            err = self._approach(acts, ids[1], attempt)
            if not err:
                err = self._issue(acts, "PutObject", objectId=ids[1])
            return done(err)
        if name in ("open", "close"):
            err = self._approach_interactable(acts, ids[0], attempt)
            if not err:
                err = self._issue(acts, "OpenObject" if name == "open" else "CloseObject",
                                  objectId=ids[0])
            return done(err)
        # wash: clean the held item at the sink with CleanObject. Putting it in the
        # SinkBasin and running the Faucet fails for most dishes in ProcTHOR (the
        # basins are too small for plates and bowls; verification A4 rule).
        sink = self._find_in_room("SinkBasin")
        faucet = self._find_in_room("Faucet")
        if sink is None or faucet is None:
            return fail("no sink or faucet in current room")
        if self.sim.agent().get("heldObjectId") != ids[0]:
            return fail("not holding %s" % args[1])
        err = self._approach(acts, sink, attempt)
        if not err:
            err = self._issue(acts, "CleanObject", objectId=ids[0])
        return done(err)
