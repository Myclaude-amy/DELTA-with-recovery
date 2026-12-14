from __future__ import annotations

import copy
import math
from typing import Dict, List, Tuple

from sim.interface import Room, StepResult, room_of
from sim.procthor_sg import rooms_from_house

REACH = 1.5
FAR = "object not visible or too far"


class FakeSim:
    """Pure-Python stand-in for ThorSim with AI2-THOR-like metadata semantics.

    Error strings: "Agent hand is full", "Agent hand is empty",
    "object not visible or too far" (distance in x,z > 1.5, or target is inside a
    closed receptacle, or the receptacle for PutObject is too far),
    "object not pickupable", "object not found", "receptacle is closed",
    "object not a receptacle", "object not openable", "object not toggleable",
    "object not dirtyable", "unknown action <name>".
    Teleport always succeeds (no reachability check).
    """

    def __init__(self, house: dict, metadata: dict):
        self._rooms, self._neighbors = rooms_from_house(house)
        self._init_objects = copy.deepcopy(metadata["objects"])
        self._init_agent = copy.deepcopy(metadata.get("agent") or {
            "position": {"x": 0.5, "y": 0.9, "z": 0.5},
            "rotation": {"x": 0, "y": 0, "z": 0},
        })
        reach = metadata.get("reachable_positions")
        if reach is None:
            reach = []
            for r in self._rooms:
                xs = [p[0] for p in r.polygon]
                zs = [p[1] for p in r.polygon]
                x = math.floor(min(xs)) + 0.5
                while x < max(xs):
                    z = math.floor(min(zs)) + 0.5
                    while z < max(zs):
                        if room_of(x, z, [r]):
                            reach.append({"x": x, "y": 0.9, "z": z})
                        z += 1.0
                    x += 1.0
        self._reach = reach
        self._injected: Dict[str, List] = {}
        self._objs: Dict[str, dict] = {}
        self._agent: dict = {}
        self.reset([])

    # ---- interface ----
    def reset(self, setup: List[dict]) -> None:
        self._objs = {o["objectId"]: copy.deepcopy(o) for o in self._init_objects}
        self._agent = {
            "position": dict(self._init_agent["position"]),
            "rotation": dict(self._init_agent.get("rotation", {"x": 0, "y": 0, "z": 0})),
            "heldObjectId": None,
        }
        for act in setup:
            kw = {k: v for k, v in act.items() if k != "action"}
            self._do(act["action"], **kw)

    def objects(self) -> List[dict]:
        return copy.deepcopy(list(self._objs.values()))

    def agent(self) -> dict:
        return copy.deepcopy(self._agent)

    def reachable_positions(self) -> List[dict]:
        return copy.deepcopy(self._reach)

    def rooms(self) -> List[Room]:
        return list(self._rooms)

    def neighbors(self) -> List[Tuple[str, str]]:
        return list(self._neighbors)

    def inject_failure(self, action: str, times: int, error: str) -> None:
        """The next ``times`` calls of ``action`` fail with ``error``."""
        self._injected[action] = [times, error]

    def step(self, action: str, **kwargs) -> StepResult:
        inj = self._injected.get(action)
        if inj and inj[0] > 0:
            inj[0] -= 1
            return StepResult(False, inj[1], action)
        return self._do(action, **kwargs)

    # ---- helpers ----
    def _res(self, action: str, error: str = "") -> StepResult:
        return StepResult(error == "", error, action)

    def _dist(self, o: dict) -> float:
        a = self._agent["position"]
        p = o["position"]
        return math.hypot(a["x"] - p["x"], a["z"] - p["z"])

    def _in_closed(self, o: dict) -> bool:
        for rid in o.get("parentReceptacles") or []:
            r = self._objs.get(rid)
            if r is not None and r.get("openable") and not r.get("isOpen"):
                return True
        return False

    def _visible(self, o: dict) -> bool:
        return self._dist(o) <= REACH and not self._in_closed(o)

    def _detach(self, o: dict) -> None:
        for rid in o.get("parentReceptacles") or []:
            r = self._objs.get(rid)
            if r is not None and o["objectId"] in r["receptacleObjectIds"]:
                r["receptacleObjectIds"].remove(o["objectId"])
        o["parentReceptacles"] = []

    def _do(self, action: str, **kw) -> StepResult:
        if action == "Teleport":
            self._agent["position"] = dict(kw["position"])
            if kw.get("rotation") is not None:
                self._agent["rotation"] = dict(kw["rotation"])
            held = self._agent["heldObjectId"]
            if held:
                self._objs[held]["position"] = dict(kw["position"])
            return self._res(action)
        if action == "DropHandObject":
            held = self._agent["heldObjectId"]
            if not held:
                return self._res(action, "Agent hand is empty")
            o = self._objs[held]
            o["isPickedUp"] = False
            o["parentReceptacles"] = []
            o["position"] = dict(self._agent["position"])
            self._agent["heldObjectId"] = None
            return self._res(action)
        if action == "PlaceObjectAtPoint":
            o = self._objs.get(kw.get("objectId"))
            if o is None:
                return self._res(action, "object not found")
            if self._agent["heldObjectId"] == o["objectId"]:
                self._agent["heldObjectId"] = None
                o["isPickedUp"] = False
            self._detach(o)
            o["position"] = dict(kw["position"])
            return self._res(action)
        handlers = {
            "PickupObject": self._pickup, "PutObject": self._put,
            "OpenObject": self._open, "CloseObject": self._close,
            "ToggleObjectOn": self._toggle_on, "ToggleObjectOff": self._toggle_off,
            "DirtyObject": self._dirty, "CleanObject": self._clean,
        }
        h = handlers.get(action)
        if h is None:
            return self._res(action, "unknown action %s" % action)
        o = self._objs.get(kw.get("objectId"))
        if o is None:
            return self._res(action, "object not found")
        return self._res(action, h(o))

    def _pickup(self, o: dict) -> str:
        if self._agent["heldObjectId"]:
            return "Agent hand is full"
        if not o.get("pickupable"):
            return "object not pickupable"
        if not self._visible(o):
            return FAR
        self._detach(o)
        o["isPickedUp"] = True
        self._agent["heldObjectId"] = o["objectId"]
        o["position"] = dict(self._agent["position"])
        return ""

    def _put(self, r: dict) -> str:
        held = self._agent["heldObjectId"]
        if not held:
            return "Agent hand is empty"
        if not r.get("receptacle"):
            return "object not a receptacle"
        if not self._visible(r):
            return FAR
        if r.get("openable") and not r.get("isOpen"):
            return "receptacle is closed"
        o = self._objs[held]
        o["isPickedUp"] = False
        o["parentReceptacles"] = [r["objectId"]]
        r["receptacleObjectIds"].append(held)
        o["position"] = dict(r["position"])
        self._agent["heldObjectId"] = None
        return ""

    def _open(self, o: dict) -> str:
        if not o.get("openable"):
            return "object not openable"
        if not self._visible(o):
            return FAR
        o["isOpen"] = True
        return ""

    def _close(self, o: dict) -> str:
        if not o.get("openable"):
            return "object not openable"
        if not self._visible(o):
            return FAR
        o["isOpen"] = False
        return ""

    def _toggle_on(self, o: dict) -> str:
        if not o.get("toggleable"):
            return "object not toggleable"
        if not self._visible(o):
            return FAR
        o["isToggled"] = True
        if o["objectType"] == "Faucet":
            room = room_of(o["position"]["x"], o["position"]["z"], self._rooms)
            for s in self._objs.values():
                if s["objectType"] != "SinkBasin":
                    continue
                if room_of(s["position"]["x"], s["position"]["z"], self._rooms) != room:
                    continue
                for oid in s["receptacleObjectIds"]:
                    c = self._objs[oid]
                    if c.get("dirtyable"):
                        c["isDirty"] = False
        return ""

    def _toggle_off(self, o: dict) -> str:
        if not o.get("toggleable"):
            return "object not toggleable"
        if not self._visible(o):
            return FAR
        o["isToggled"] = False
        return ""

    def _dirty(self, o: dict) -> str:
        if not o.get("dirtyable"):
            return "object not dirtyable"
        o["isDirty"] = True
        return ""

    def _clean(self, o: dict) -> str:
        if not o.get("dirtyable"):
            return "object not dirtyable"
        o["isDirty"] = False
        return ""
