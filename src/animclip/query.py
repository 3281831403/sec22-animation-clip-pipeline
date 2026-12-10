"""Request validation and result assembly.

A request is accepted only when it is a mapping carrying exactly usable
values: a known LOD tier, an integer quality floor inside the documented
quality range, and an integer limit between one and the documented maximum.
Extra keys are rejected so an ambiguous request can never silently reuse a
cached answer.

Assembly walks the pre-ordered posting list for the request's tier, charging
one unit per entry examined, and stops as soon as the quality floor drops
below an entry (the list is score ordered) or the limit is reached.  The
cache stores the full filtered answer under the whole request shape, so a
repeat request answers without touching the postings at all.
"""

from __future__ import annotations

from . import Meter
from . import index as index_mod

QUALITY_MAX = 1000
LIMIT_MAX = 50

_FIELDS = ("tier", "min_quality", "limit")


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def validate(spec):
    """Return ``(ok, reason)`` for a request."""
    if not isinstance(spec, dict):
        return False, "bad_spec"
    if set(spec) != set(_FIELDS):
        return False, "bad_keys"
    if spec["tier"] not in index_mod.TIER_BY_NAME:
        return False, "bad_tier"
    floor = spec["min_quality"]
    if not _is_int(floor) or not 0 <= floor <= QUALITY_MAX:
        return False, "bad_floor"
    limit = spec["limit"]
    if not _is_int(limit) or not 1 <= limit <= LIMIT_MAX:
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
    """Assemble the hits for a request.

    The caller must have passed :func:`validate`; an invalid request raises
    :class:`ValueError` rather than touching any state.
    """
    meter = meter if meter is not None else Meter()
    ok, reason = validate(spec)
    if not ok:
        raise ValueError(reason)
    name = spec["tier"]
    limit = spec["limit"]
    floor = spec["min_quality"]

    cached = cache.get(spec)
    if cached is not None:
        return cached

    hits = []
    by_id = index["by_id"]
    for score, key, record_id in index["postings"][name]:
        meter.charge(1)
        if score < floor:
            break
        hits.append(_hit(by_id[record_id], name, score))
        if len(hits) >= limit:
            break
    cache.put(spec, hits)
    return [dict(hit) for hit in hits]
