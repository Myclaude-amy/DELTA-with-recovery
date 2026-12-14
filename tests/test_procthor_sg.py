from __future__ import annotations

import json
import os

from closed_loop.naming import NameMap
from data.scene_graph import extract_accessible_items_from_sg, prune_sg_with_item
from sim.interface import room_of
from sim.procthor_sg import build_scene_graph, rooms_from_house

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def load(name):
    with open(os.path.join(FIX, name)) as f:
        return json.load(f)


def test_room_of_polygon():
    rooms, _ = rooms_from_house(load("mini_house.json"))
    assert room_of(1.0, 1.0, rooms) == "kitchen_1"
    assert room_of(5.0, 1.0, rooms) == "livingroom_1"
    assert room_of(10.0, 3.0, rooms) == "bedroom_1"
    assert room_of(-1.0, 1.0, rooms) is None


def test_rooms_from_house_neighbors_symmetric():
    rooms, nb = rooms_from_house(load("mini_house.json"))
    assert [r.name for r in rooms] == ["kitchen_1", "livingroom_1", "bedroom_1"] or \
        sorted(r.name for r in rooms) == ["bedroom_1", "kitchen_1", "livingroom_1"]
    assert ("kitchen_1", "livingroom_1") in nb
    assert ("livingroom_1", "kitchen_1") in nb
    assert ("bedroom_1", "livingroom_1") in nb
    assert ("kitchen_1", "bedroom_1") not in nb


def test_build_scene_graph_matches_delta_helpers():
    rooms, nb = rooms_from_house(load("mini_house.json"))
    objs = load("mini_metadata.json")["objects"]
    names = NameMap(objs, [r.name for r in rooms])
    sg = build_scene_graph("mini", rooms, nb, objs, names)
    assert sg["name"] == "mini"
    items = extract_accessible_items_from_sg(sg)
    assert "plate_1" in items
    pruned = prune_sg_with_item(sg, ["plate_1", "diningtable_1"])
    assert set(pruned["rooms"]["kitchen_1"]["items"]) == {"plate_1", "diningtable_1"}
    k = sg["rooms"]["kitchen_1"]
    assert k["items"]["mug_1"]["state"] == "dirty"
    assert k["items"]["cabinet_1"]["state"] == "closed"
    assert k["items"]["fork_1"]["state"] == "free"
    assert k["items"]["plate_1"]["affordance"] == ["pick", "drop"]
    assert k["items"]["cabinet_1"]["affordance"] == ["open", "close", "place_on"]
    assert k["neighbor"] == ["livingroom_1"]
    assert "tissuebox_1" in sg["rooms"]["livingroom_1"]["items"]
    assert "laundryhamper_1" in sg["rooms"]["bedroom_1"]["items"]


def _sq(x0, z0, x1, z1):
    return [{"x": x0, "y": 0, "z": z0}, {"x": x1, "y": 0, "z": z0},
            {"x": x1, "y": 0, "z": z1}, {"x": x0, "y": 0, "z": z1}]


def test_open_wall_connects_rooms_without_a_door():
    """ProcTHOR open plans: the shared wall is 'empty' on both sides, no door."""
    house = {
        "rooms": [{"id": "room|6", "roomType": "Kitchen", "floorPolygon": _sq(0, 0, 4, 4)},
                  {"id": "room|7", "roomType": "LivingRoom", "floorPolygon": _sq(0, 4, 4, 8)},
                  {"id": "room|8", "roomType": "Bedroom", "floorPolygon": _sq(4, 4, 8, 8)}],
        "doors": [{"id": "door|7|8", "room0": "room|7", "room1": "room|8"}],
        "walls": [{"id": "wall|6|0.00|4.00|4.00|4.00", "roomId": "room|6", "empty": True},
                  {"id": "wall|7|0.00|4.00|4.00|4.00", "roomId": "room|7", "empty": True},
                  {"id": "wall|7|4.00|4.00|4.00|8.00", "roomId": "room|7"},
                  {"id": "wall|8|4.00|4.00|4.00|8.00", "roomId": "room|8"}],
    }
    _, pairs = rooms_from_house(house)
    assert set(pairs) == {("kitchen_1", "livingroom_1"), ("livingroom_1", "kitchen_1"),
                          ("livingroom_1", "bedroom_1"), ("bedroom_1", "livingroom_1")}


def test_non_empty_shared_wall_is_not_a_connection():
    house = {
        "rooms": [{"id": "room|1", "roomType": "Kitchen", "floorPolygon": _sq(0, 0, 4, 4)},
                  {"id": "room|2", "roomType": "Bedroom", "floorPolygon": _sq(0, 4, 4, 8)}],
        "doors": [],
        "walls": [{"id": "wall|1|0.00|4.00|4.00|4.00", "roomId": "room|1"},
                  {"id": "wall|2|0.00|4.00|4.00|4.00", "roomId": "room|2"}],
    }
    assert rooms_from_house(house)[1] == []
