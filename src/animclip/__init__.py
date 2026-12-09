"""Animation clip streaming planner.

Stages talk to each other through plain dicts.  The shapes below are part of the
public contract and must stay stable:

    Record = {"id": int, "key": str, "kind": str, "a": int, "b": int,
              "rate": int, "span": int}
    Hit    = {"id": str, "tier": str, "score": int, "kps": int}
    Spec   = {"tier": str, "min_quality": int, "limit": int}
    State  = see :mod:`animclip.pipeline`

Tier names are k0, k1, k2, k3 and k4; the tier table lives in :mod:`animclip.index`.

Work is accounted in abstract units.  Every stage charges a unit for each item
it touches (an input line, a filed clip, a posting entry, an emitted
hit).  When a caller supplies a meter the stage charges that one, otherwise it
charges a throw-away meter; that keeps the accounting free of module level state
and reproducible from run to run.
"""

__all__ = ["Meter", "__version__"]

__version__ = "1"


class Meter:
    """Accumulates abstract work units."""

    __slots__ = ("ops",)

    def __init__(self):
        self.ops = 0

    def charge(self, units=1):
        units = int(units)
        if units > 0:
            self.ops += units

    def reset(self):
        self.ops = 0

    def __repr__(self):  # pragma: no cover - debugging aid
        return "Meter(ops=%d)" % self.ops