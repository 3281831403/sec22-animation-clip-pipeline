"""End to end wiring.

``build`` turns a batch of animation clip manifest lines into the state every
later call works against; ``plan`` answers one target request; ``summarize``
and ``text`` expose the run summary.

The intake is fed one line at a time so a very large batch never has to be
materialised twice, which keeps peak memory flat when the collector replays a
busy hour.  A rejected request is answered with ``ok`` false and moves no
counter, cache entry or meter unit, so bad traffic can never poison a run's
accounting.
"""

from __future__ import annotations

from . import Meter
from . import cache as cache_mod
from . import index as index_mod
from . import ingest as ingest_mod
from . import query as query_mod
from . import report as report_mod

DEFAULT_CAPACITY = 8


def build(lines, capacity=DEFAULT_CAPACITY, meter=None):
    """Build the state for a batch of animation clip manifest lines."""
    meter = meter if meter is not None else Meter()
    records = []
    reasons = {}
    total = 0
    for line in lines:
        total += 1
        kept, dropped = ingest_mod.parse_lines([line], meter=meter)
        records.extend(kept)
        for code, count in dropped.items():
            reasons[code] = reasons.get(code, 0) + count
    rejected = sum(reasons.values())
    for position, record in enumerate(records):
        record["id"] = position
    index_obj = index_mod.build(records, meter=meter)
    # The state's meter starts at zero: build accounting stays with the
    # caller-supplied meter and request accounting is measured on its own.
    return {
        "capacity": capacity,
        "records": records,
        "index": index_obj,
        "cache": cache_mod.Cache(capacity),
        "meter": Meter(),
        "stats": {
            "accepted": len(records),
            "rejected": rejected,
            "reject_reasons": reasons,
            "plans": 0,
            "candidates": 0,
        },
        "total": total,
    }


def plan(state, spec):
    """Answer one request; ``{"ok": bool, "hits": [...]}``.

    A rejected request returns ``ok`` false with an empty hit list and leaves
    every counter, the cache and the meter untouched.
    """
    ok, _reason = query_mod.validate(spec)
    if not ok:
        return {"ok": False, "hits": []}
    hits = query_mod.run(state["index"], state["cache"], spec, meter=state["meter"])
    state["stats"]["plans"] += 1
    state["stats"]["candidates"] += len(hits)
    return {"ok": True, "hits": hits}


def summarize(state):
    """Return the run summary for a state."""
    return report_mod.build(state)


def text(state):
    """Return the rendered run summary for a state."""
    return report_mod.render(report_mod.build(state))
