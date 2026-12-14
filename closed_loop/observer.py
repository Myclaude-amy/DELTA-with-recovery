from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Set, Tuple

from closed_loop.naming import NameMap
from closed_loop.pddl_io import Atom, Domain
from sim.interface import SimInterface, room_of

OBSERVED_PREDICATES = {
    "agent_at", "item_at", "agent_has_item", "agent_loaded",
    "item_on", "item_in", "item_inside", "item_open", "item_dirty",
}

# Receptacle types whose contents are always observed as item_in + item_inside,
# and surface types whose contents are always item_on (even if openable).
# Other receptacles follow the ``openable`` rule.
CONTAINMENT_TYPES = {"GarbageCan"}
SURFACE_TYPES = {"DiningTable", "LaundryHamper", "Dresser"}


def _name(names: NameMap, object_id: Optional[str]) -> Optional[str]:
    if not object_id:
        return None
    try:
        return names.to_pddl(object_id)
    except KeyError:
        return None


def observe(sim: SimInterface, names: NameMap) -> Set[Atom]:
    """Read simulator state into PDDL atoms (only for objects with a name)."""
    atoms = set()  # type: Set[Atom]
    rooms = sim.rooms()
    objs = {o["objectId"]: o for o in sim.objects()}
    agent = sim.agent()
    pos = agent["position"]
    arm = room_of(pos["x"], pos["z"], rooms)
    if arm is not None:
        atoms.add(("agent_at", "robot", arm))
    held = agent.get("heldObjectId")
    held_name = _name(names, held)
    if held_name is not None:
        atoms.add(("agent_has_item", "robot", held_name))
        atoms.add(("agent_loaded", "robot"))
    for oid, o in objs.items():
        n = _name(names, oid)
        if n is None:
            continue
        is_held = oid == held or o.get("isPickedUp")
        if not is_held:
            p = o["position"]
            room = room_of(p["x"], p["z"], rooms)
            if room is not None:
                atoms.add(("item_at", n, room))
            for rid in o.get("parentReceptacles") or []:
                rn = _name(names, rid)
                r = objs.get(rid)
                if rn is None or r is None:
                    continue
                rtype = r.get("objectType")
                if rtype in CONTAINMENT_TYPES or (
                        rtype not in SURFACE_TYPES and r.get("openable")):
                    atoms.add(("item_in", n, rn))
                    atoms.add(("item_inside", n))
                else:
                    atoms.add(("item_on", n, rn))
        if o.get("openable") and o.get("isOpen"):
            atoms.add(("item_open", n))
        if o.get("dirtyable") and o.get("isDirty"):
            atoms.add(("item_dirty", n))
    return atoms


@dataclass
class SyncReport:
    replaced: Set[str]
    kept: Set[str]
    removed: Set[Atom]
    added: Set[Atom]


def sync_init(old_init: Set[Atom], observed: Set[Atom], llm_domain: Domain,
              ref_domain: Domain) -> Tuple[Set[Atom], SyncReport]:
    """Overwrite shared observed predicates in ``old_init`` with observations."""
    shared = {p for p in OBSERVED_PREDICATES
              if p in llm_domain.predicates and p in ref_domain.predicates}
    kept_atoms = {a for a in old_init if a[0] not in shared}
    old_rep = {a for a in old_init if a[0] in shared}
    new_rep = {a for a in observed if a[0] in shared}
    new_init = kept_atoms | new_rep
    report = SyncReport(
        replaced=set(shared),
        kept={a[0] for a in kept_atoms},
        removed=old_rep - new_rep,
        added=new_rep - old_rep,
    )
    return new_init, report
