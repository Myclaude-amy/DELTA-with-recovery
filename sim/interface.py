from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

try:  # typing.Protocol exists on Python 3.8+
    from typing import Protocol
except ImportError:  # pragma: no cover
    Protocol = object  # type: ignore


@dataclass
class Room:
    name: str
    polygon: List[Tuple[float, float]]  # (x, z) vertices


@dataclass
class StepResult:
    success: bool
    error: str
    action: str


class SimInterface(Protocol):
    def reset(self, setup: List[dict]) -> None: ...

    def step(self, action: str, **kwargs) -> StepResult: ...

    def objects(self) -> List[dict]: ...

    def agent(self) -> dict: ...

    def reachable_positions(self) -> List[dict]: ...

    def rooms(self) -> List[Room]: ...

    def neighbors(self) -> List[Tuple[str, str]]: ...


def _inside(x: float, z: float, poly: List[Tuple[float, float]]) -> bool:
    """Ray casting point-in-polygon test."""
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, zi = poly[i]
        xj, zj = poly[j]
        if (zi > z) != (zj > z):
            if x < (xj - xi) * (z - zi) / (zj - zi) + xi:
                inside = not inside
        j = i
    return inside


def room_of(x: float, z: float, rooms: List[Room]) -> Optional[str]:
    for r in rooms:
        if _inside(x, z, r.polygon):
            return r.name
    return None
