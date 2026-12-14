from __future__ import annotations

from typing import Dict, List, Tuple

from sim.interface import Room, room_of


def rooms_from_house(house: dict) -> Tuple[List[Room], List[Tuple[str, str]]]:
    """Build Rooms (named ``<roomtype lower>_<n>``, n by sorted room id within type)
    and symmetric neighbor pairs from ProcTHOR doors and open (empty) shared walls."""
    raw = house.get("rooms", [])
    by_type: Dict[str, List[dict]] = {}
    for r in raw:
        by_type.setdefault(r["roomType"], []).append(r)
    id_to_name: Dict[str, str] = {}
    rooms: List[Room] = []
    for rtype in sorted(by_type):
        for n, r in enumerate(sorted(by_type[rtype], key=lambda r: r["id"]), start=1):
            name = "%s_%d" % (rtype.lower(), n)
            id_to_name[r["id"]] = name
            poly = [(p["x"], p["z"]) for p in r["floorPolygon"]]
            rooms.append(Room(name=name, polygon=poly))
    pairs = set()
    for d in house.get("doors", []):
        a = id_to_name.get(d.get("room0"))
        b = id_to_name.get(d.get("room1"))
        if a is None or b is None or a == b:
            continue
        pairs.add((a, b))
        pairs.add((b, a))
    # Open plans: rooms joined by an opening instead of a door. Each side of the
    # shared wall is a wall "wall|<room>|<x0>|<z0>|<x1>|<z1>" with empty=True.
    open_segments: Dict[str, List[str]] = {}
    for w in house.get("walls", []):
        if not w.get("empty"):
            continue
        parts = str(w.get("id", "")).split("|", 2)
        name = id_to_name.get(w.get("roomId"))
        if len(parts) == 3 and name is not None:
            open_segments.setdefault(parts[2], []).append(name)
    for names in open_segments.values():
        if len(names) == 2 and names[0] != names[1]:
            pairs.add((names[0], names[1]))
            pairs.add((names[1], names[0]))
    return rooms, sorted(pairs)


def _affordance(o: dict) -> List[str]:
    aff: List[str] = []
    if o.get("pickupable"):
        aff += ["pick", "drop"]
    if o.get("openable"):
        aff += ["open", "close"]
    if o.get("receptacle"):
        aff += ["place_on"]
    return aff


def _state(o: dict) -> str:
    if o.get("dirtyable"):
        return "dirty" if o.get("isDirty") else "clean"
    if o.get("openable"):
        return "open" if o.get("isOpen") else "closed"
    return "free"


def build_scene_graph(name: str, rooms: List[Room], neighbors, objects: List[dict], names) -> dict:
    """Scene graph in the same structure as data/scene_graph.py.

    Objects outside every room are skipped; the agent is not an item.
    """
    sg: dict = {"name": name, "rooms": {}}
    for r in rooms:
        sg["rooms"][r.name] = {
            "items": {},
            "neighbor": sorted(b for a, b in neighbors if a == r.name),
        }
    for o in sorted(objects, key=lambda o: o["objectId"]):
        pos = o["position"]
        room = room_of(pos["x"], pos["z"], rooms)
        if room is None:
            continue
        sg["rooms"][room]["items"][names.to_pddl(o["objectId"])] = {
            "accessible": True,
            "affordance": _affordance(o),
            "state": _state(o),
        }
    return sg
