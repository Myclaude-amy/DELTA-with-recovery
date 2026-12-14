from __future__ import annotations

import itertools

import pytest

from closed_loop.naming import NameMap


def _objs(*ids):
    return [{"objectId": i, "objectType": i.split("|")[0]} for i in ids]


def test_names_stable_across_order():
    objs = _objs("Plate|1|2|3", "Plate|0|0|0")
    for perm in itertools.permutations(objs):
        nm = NameMap(list(perm))
        assert nm.to_pddl("Plate|0|0|0") == "plate_1"
        assert nm.to_pddl("Plate|1|2|3") == "plate_2"


def test_namemap_roundtrip_and_unknown():
    nm = NameMap(_objs("SinkBasin|1|1|1", "Mug|0|0|0"), rooms=["kitchen_1"])
    for oid in ("SinkBasin|1|1|1", "Mug|0|0|0"):
        assert nm.to_thor(nm.to_pddl(oid)) == oid
    assert nm.type_of("sinkbasin_1") == "SinkBasin"
    assert nm.type_of("kitchen_1") == "room"
    assert "kitchen_1" in nm.names() and "mug_1" in nm.names()
    assert nm.to_thor("kitchen_1") == "kitchen_1"
    with pytest.raises(KeyError):
        nm.to_thor("ghost_9")
    with pytest.raises(KeyError):
        nm.to_pddl("Ghost|0|0|0")
    with pytest.raises(KeyError):
        nm.type_of("ghost_9")
