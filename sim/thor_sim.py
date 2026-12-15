from __future__ import annotations

"""AI2-THOR + ProcTHOR implementation of SimInterface (GPU machine only).

Thin by design: every action is forwarded to ``controller.step``. This is the
only module allowed to use ai2thor; it is imported inside ``__init__`` so that
``import sim.thor_sim`` works without ai2thor installed (tests inject a fake
controller).
"""

import math
from typing import List, Optional, Tuple

from sim.interface import Room, StepResult, room_of
from sim.procthor_sg import rooms_from_house

# PlaceObjectAtPoint setup retries at this many nearest reachable positions
PLACE_RETRIES = 5


class ThorSim:
    def __init__(self, house: dict, platform: str = "CloudRendering", controller=None):
        self.house = house
        self._rooms, self._neighbors = rooms_from_house(house)
        self._reach: Optional[List[dict]] = None
        if controller is None:
            from ai2thor.controller import Controller  # lazy: GPU machine only
            kw = {}
            if platform == "CloudRendering":
                from ai2thor.platform import CloudRendering
                kw["platform"] = CloudRendering
            controller = Controller(scene=house, gridSize=0.25, visibilityDistance=1.5, **kw)
            self._fresh = True
        else:
            self._fresh = False
        self.controller = controller

    # ---------------------------------------------------------- interface
    def reset(self, setup: List[dict]) -> None:
        """Reload the house, put the agent at its start pose, apply ``setup``.

        A failing PlaceObjectAtPoint is retried at the PLACE_RETRIES reachable
        positions nearest to the target point in the target room (y taken from
        the object's current position). Raises RuntimeError when a setup step
        still fails (the caller skips the episode)."""
        if self._fresh:
            self._fresh = False  # the constructor already loaded this house
        else:
            self.controller.reset(scene=self.house)
        start = (self.house.get("metadata") or {}).get("agent")
        if start and start.get("position"):
            self.controller.step(action="Teleport", position=start["position"],
                                 rotation=start.get("rotation", {"x": 0, "y": 0, "z": 0}),
                                 horizon=start.get("horizon", 30),
                                 standing=start.get("standing", True))
        self._reach = None
        for act in setup:
            kw = {k: v for k, v in act.items() if k != "action"}
            res = self.step(act["action"], **kw)
            if not res.success and act["action"] == "PlaceObjectAtPoint":
                res = self._retry_place(kw, res)
            if not res.success:
                raise RuntimeError("setup %s(%s) failed: %s"
                                   % (act["action"], kw.get("objectId", ""), res.error))

    def step(self, action: str, **kwargs) -> StepResult:
        if action == "Teleport":
            kwargs.setdefault("horizon", 30)
            kwargs.setdefault("standing", True)
        event = self.controller.step(action=action, **kwargs)
        return StepResult(success=bool(event.metadata["lastActionSuccess"]),
                          error=event.metadata.get("errorMessage") or "", action=action)

    def objects(self) -> List[dict]:
        return self.controller.last_event.metadata["objects"]

    def agent(self) -> dict:
        md = self.controller.last_event.metadata
        inv = md.get("inventoryObjects") or []
        return {"position": dict(md["agent"]["position"]),
                "rotation": dict(md["agent"]["rotation"]),
                "heldObjectId": inv[0]["objectId"] if inv else None}

    def reachable_positions(self) -> List[dict]:
        if self._reach is None:
            event = self.controller.step(action="GetReachablePositions")
            self._reach = list(event.metadata.get("actionReturn") or [])
        return [dict(p) for p in self._reach]

    def interactable_poses(self, object_id: str) -> List[dict]:
        """AI2-THOR poses (x, y, z, rotation, horizon, standing) from which the
        object can be interacted with; [] when the query fails."""
        event = self.controller.step(action="GetInteractablePoses", objectId=object_id)
        if not event.metadata.get("lastActionSuccess"):
            return []
        return [dict(p) for p in (event.metadata.get("actionReturn") or [])]

    def rooms(self) -> List[Room]:
        return list(self._rooms)

    def neighbors(self) -> List[Tuple[str, str]]:
        return list(self._neighbors)

    def stop(self) -> None:
        try:
            self.controller.stop()
        except Exception:  # noqa: BLE001
            pass

    # ---------------------------------------------------------- helpers
    def _retry_place(self, kw: dict, res: StepResult) -> StepResult:
        target = kw["position"]
        room = room_of(target["x"], target["z"], self._rooms)
        y = target.get("y", 0.9)
        for o in self.objects():
            if o["objectId"] == kw.get("objectId"):
                y = o["position"]["y"]
                break
        cands = [p for p in self.reachable_positions()
                 if room is None or room_of(p["x"], p["z"], self._rooms) == room]
        cands.sort(key=lambda p: math.hypot(p["x"] - target["x"], p["z"] - target["z"]))
        for p in cands[:PLACE_RETRIES]:
            retry = dict(kw)
            retry["position"] = {"x": p["x"], "y": y, "z": p["z"]}
            res = self.step("PlaceObjectAtPoint", **retry)
            if res.success:
                return res
        return res
