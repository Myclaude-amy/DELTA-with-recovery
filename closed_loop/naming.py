from __future__ import annotations

from typing import Dict, List, Sequence


class NameMap:
    """Stable mapping between THOR objectIds and PDDL object names.

    Names are ``<objecttype lowercase>_<n>`` with n starting at 1, assigned per
    objectType in lexicographic objectId order (so the result does not depend on
    the order of ``objects``). ``rooms`` are names already; they map to themselves
    and ``type_of`` returns ``"room"`` for them. The agent name ``robot`` is not
    registered, so ``type_of("robot")`` raises KeyError.
    """

    def __init__(self, objects: List[dict], rooms: Sequence[str] = ()):
        self._to_pddl: Dict[str, str] = {}
        self._to_thor: Dict[str, str] = {}
        self._type: Dict[str, str] = {}
        by_type: Dict[str, List[str]] = {}
        for o in objects:
            by_type.setdefault(o["objectType"], []).append(o["objectId"])
        for otype in sorted(by_type):
            for n, oid in enumerate(sorted(set(by_type[otype])), start=1):
                name = "%s_%d" % (otype.lower(), n)
                self._to_pddl[oid] = name
                self._to_thor[name] = oid
                self._type[name] = otype
        self._rooms = list(rooms)
        for r in self._rooms:
            self._to_thor[r] = r
            self._type[r] = "room"

    def to_pddl(self, object_id: str) -> str:
        return self._to_pddl[object_id]

    def to_thor(self, name: str) -> str:
        return self._to_thor[name]

    def type_of(self, name: str) -> str:
        return self._type[name]

    def names(self) -> List[str]:
        return sorted(self._to_thor)
