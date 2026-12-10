"""Scores and LOD tier postings.

Every accepted clip is filed only under the LOD tiers whose extent it can feed
without upscaling.  Each tier's posting list is kept ordered by descending
score and ascending key, so a request walks the head of one short list and
stops as soon as its limit or quality floor is reached.

The score is the share of the LOD tier rate that reaches the screen, worked
out from the rate the tier receives per unit of its own extent, with the
clip's own rate capped at the tier rate and the result clamped to the
documented quality range.

Serialisation uses a compact, fixed layout binary payload with no wall clock
field, so the same index always produces the same bytes and a payload
round-trips byte for byte.  Record ids equal acceptance order, so they are
rebuilt from the record position rather than stored.

One unit is charged per accepted clip when its postings are built.
"""

from __future__ import annotations

import struct

from . import Meter
from .ingest import KINDS

TIERS = (
    {"name": "k0", "a": 384, "b": 216, "rate": 320},
    {"name": "k1", "a": 768, "b": 432, "rate": 700},
    {"name": "k2", "a": 1080, "b": 608, "rate": 1300},
    {"name": "k3", "a": 1440, "b": 810, "rate": 2400},
    {"name": "k4", "a": 2048, "b": 1152, "rate": 4200},
)

TIER_BY_NAME = {tier["name"]: tier for tier in TIERS}

FPS = 30
QUALITY_MAX = 1000
BASE = 200
MULT = 6

_MAGIC = b"AQP1"
_KIND_CODE = {name: position for position, name in enumerate(KINDS)}
_KIND_NAME = {position: name for name, position in _KIND_CODE.items()}
# magic(4) + version(1) + record count(2)
_HEADER = struct.Struct(">4sBH")
# a(u16) b(u16) rate(u16) kind(u8) key length(u8); span is 3 raw bytes
_FIXED = struct.Struct(">HHHBB")
_SPAN_WIDTH = 3


def score_of(record, tier):
    """Predicted score for one clip at one LOD tier.

    The clip rate is capped at the tier rate and the estimate is clamped to
    the documented quality range.  Integer floor division keeps the result
    reproducible bit for bit.
    """
    units = tier["a"] * tier["b"] * FPS
    rate = record["rate"] if record["rate"] < tier["rate"] else tier["rate"]
    return min(QUALITY_MAX, max(0, BASE + MULT * ((rate * 1000 * 1000) // units)))


def feeds(record, tier):
    """True when the LOD tier only has to shrink the source."""
    return record["a"] >= tier["a"] and record["b"] >= tier["b"]


def _build_postings(records):
    postings = {tier["name"]: [] for tier in TIERS}
    for record in records:
        for tier in TIERS:
            if feeds(record, tier):
                postings[tier["name"]].append(
                    (score_of(record, tier), record["key"], record["id"])
                )
    for name in postings:
        postings[name].sort(key=lambda entry: (-entry[0], entry[1]))
    return postings


def _structure(records, postings):
    by_id = {record["id"]: record for record in records}
    return {
        "records": list(records),
        "tiers": [dict(tier) for tier in TIERS],
        "postings": postings,
        "by_id": by_id,
        "indexed": sum(len(ids) for ids in postings.values()),
    }


def build(records, meter=None):
    """File every clip under every LOD tier it feeds; one unit per clip."""
    meter = meter if meter is not None else Meter()
    postings = _build_postings(records)
    for record in records:
        meter.charge(1)
    return _structure(records, postings)


def serialize(index):
    """Write the index out as deterministic compact bytes."""
    records = index["records"]
    chunks = [_HEADER.pack(_MAGIC, 1, len(records))]
    for record in records:
        chunks.append(
            _FIXED.pack(
                record["a"],
                record["b"],
                record["rate"],
                _KIND_CODE[record["kind"]],
                len(record["key"]),
            )
        )
        chunks.append(record["span"].to_bytes(_SPAN_WIDTH, "big"))
        chunks.append(record["key"].encode("ascii"))
    return b"".join(chunks)


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    if len(data) < _HEADER.size:
        raise ValueError("short index payload")
    magic, version, count = _HEADER.unpack_from(data, 0)
    if magic != _MAGIC:
        raise ValueError("unknown index payload")
    if version != 1:
        raise ValueError("unsupported index payload version")
    offset = _HEADER.size
    records = []
    for record_id in range(count):
        a, b, rate, kind_code, key_len = _FIXED.unpack_from(data, offset)
        offset += _FIXED.size
        span = int.from_bytes(data[offset : offset + _SPAN_WIDTH], "big")
        offset += _SPAN_WIDTH
        key = data[offset : offset + key_len].decode("ascii")
        offset += key_len
        records.append(
            {
                "id": record_id,
                "key": key,
                "kind": _KIND_NAME[kind_code],
                "a": a,
                "b": b,
                "rate": rate,
                "span": span,
            }
        )
    if offset != len(data):
        raise ValueError("trailing bytes in index payload")
    return _structure(records, _build_postings(records))
