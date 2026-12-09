"""Request validation and result assembly.

A request is accepted only when it is a mapping with exactly the three
documented keys, a known tier name, a quality floor that is a plain int
(booleans are not ints here) inside ``[0, QUALITY_MAX]`` and a limit that is a
plain int inside ``[1, LIMIT_MAX]``.  Rejected requests are answered
``{"ok": False}`` by the pipeline without touching the meter, the cache, the
counters or the index, so a bad request cannot move any count or byte.

Assembly walks only the requested tier's posting list.  The list is stored
best first with the reference tie break, so the walk stops as soon as the
limit of qualifying hits is reached or the first entry below the floor is
seen.  One unit is charged per posting entry examined; a cache hit costs
nothing.
"""

from __future__ import annotations

from . import Meter
from . import index as index_mod

QUALITY_MAX = index_mod.QUALITY_MAX
LIMIT_MAX = 50

_FIELDS = frozenset(("tier", "min_quality", "limit"))


def _is_plain_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def validate(spec):
    """Return ``(ok, reason)`` for a request."""
    if not isinstance(spec, dict):
        return False, "bad_spec"
    if frozenset(spec) != _FIELDS:
        return False, "bad_keys"
    if not isinstance(spec["tier"], str) or spec["tier"] not in index_mod.TIER_BY_NAME:
        return False, "bad_tier"
    floor = spec["min_quality"]
    if not _is_plain_int(floor) or not 0 <= floor <= QUALITY_MAX:
        return False, "bad_min_quality"
    limit = spec["limit"]
    if not _is_plain_int(limit) or not 1 <= limit <= LIMIT_MAX:
        return False, "bad_limit"
    return True, ""


def _hit(record, name, score):
    return {
        "id": record["key"],
        "tier": name,
        "score": score,
        "kps": record["rate"],
    }


def run(index, cache, spec, meter=None):
    """Assemble the hits for a validated request."""
    meter = meter if meter is not None else Meter()
    name = spec["tier"]
    limit = spec["limit"]
    floor = spec["min_quality"]
    tier = index_mod.TIER_BY_NAME[name]

    cached = cache.get(spec)
    if cached is not None:
        return cached

    records = index["records"]
    hits = []
    for record_id in index["postings"][name]:
        meter.charge(1)
        record = records[record_id]
        score = index_mod.score_of(record, tier)
        if score < floor:
            break
        hits.append(_hit(record, name, score))
        if len(hits) >= limit:
            break
    cache.put(spec, hits)
    return hits
