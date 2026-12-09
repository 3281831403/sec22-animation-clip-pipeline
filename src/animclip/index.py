"""Scores and LOD tier postings.

Every accepted clip is filed under each LOD tier it can actually serve (the
source extent must be at least the tier extent), so a request walks only that
tier's short, best-first posting list instead of the whole bank.  The score is
the integer share of the tier's received rate that reaches the screen, using
the same floor division and clamping as the independent reference reader; it
is recomputed at query time rather than stored twice.

Serialisation is a small deterministic binary container behind the ``AQP1``
magic: varints, a one-byte rig id and length-prefixed keys.  There are no
timestamps, no host dependent whitespace and no derived postings in the wire
payload -- postings are rebuilt from the record table on read -- so the same
index always yields the same bytes and a round trip is byte identical.

One unit is charged per record filed (the posting placement itself is free to
the meter); query-time walks charge per posting entry examined.
"""

from __future__ import annotations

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
TIER_NAMES = tuple(tier["name"] for tier in TIERS)

FPS = 30
QUALITY_MAX = 1000
BASE = 200
MULT = 6

_MAGIC = b"AQP1"
_VERSION = 1
_KIND_ID = {kind: position for position, kind in enumerate(KINDS)}
_KIND_BY_ID = {position: kind for kind, position in _KIND_ID.items()}


def score_of(record, tier):
    """Predicted integer score for one clip at one LOD tier.

    The incoming rate is capped at the tier's own rate and the screen share is
    floor-divided exactly like the reference scoring, so results are plain
    ints in ``[0, QUALITY_MAX]``.
    """
    units = tier["a"] * tier["b"] * FPS
    rate = record["rate"] if record["rate"] < tier["rate"] else tier["rate"]
    score = BASE + MULT * ((rate * 1_000_000) // units)
    if score < 0:
        return 0
    if score > QUALITY_MAX:
        return QUALITY_MAX
    return score


def feeds(record, tier):
    """True when the LOD tier only has to shrink the source."""
    return record["a"] >= tier["a"] and record["b"] >= tier["b"]


def _structure(records, postings):
    return {
        "records": list(records),
        "tiers": [dict(tier) for tier in TIERS],
        "postings": postings,
        "indexed": sum(len(ids) for ids in postings.values()),
    }


def build_postings(records):
    """File every record under every tier it feeds, best first.

    Each posting list holds record ids ordered by ``(-score, clip key, id)``,
    which is exactly the reference answer order, so a request can stop at the
    head of the list.
    """
    postings = {name: [] for name in TIER_NAMES}
    for record in records:
        for tier in TIERS:
            if feeds(record, tier):
                postings[tier["name"]].append(record["id"])
    for tier in TIERS:
        name = tier["name"]
        postings[name].sort(
            key=lambda record_id: (
                -score_of(records[record_id], tier),
                records[record_id]["key"],
                record_id,
            )
        )
    return postings


def build(records, meter=None):
    """Build the tier structure for accepted records.

    One unit is charged per record filed, matching the intake mouth's per-line
    charge so build accounting stays linear in the batch size.
    """
    meter = meter if meter is not None else Meter()
    postings = build_postings(records)
    for _record in records:
        meter.charge(1)
    return _structure(records, postings)


def _encode_varint(value):
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _decode_varint(data, position):
    value = 0
    shift = 0
    while True:
        if position >= len(data):
            raise ValueError("truncated index payload")
        byte = data[position]
        position += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, position
        shift += 7
        if shift > 63:
            raise ValueError("varint too long")


def serialize(index):
    """Write the record table out as deterministic compact bytes."""
    out = bytearray()
    out += _MAGIC
    out.append(_VERSION)
    records = index["records"]
    out += _encode_varint(len(records))
    for record in records:
        key = record["key"].encode("utf-8")
        out += _encode_varint(len(key))
        out += key
        kind_id = _KIND_ID.get(record["kind"])
        if kind_id is None:
            raise ValueError("unknown rig kind in index payload: %r" % record["kind"])
        out.append(kind_id)
        out += _encode_varint(record["a"])
        out += _encode_varint(record["b"])
        out += _encode_varint(record["rate"])
        out += _encode_varint(record["span"])
    return bytes(out)


def deserialize(data):
    """Rebuild an index from :func:`serialize` output.

    Posting lists are derived again from the record table with the same
    deterministic ordering, so the restored index answers exactly like the
    original.
    """
    if not isinstance(data, (bytes, bytearray)) or not data.startswith(_MAGIC):
        raise ValueError("unknown index payload")
    position = len(_MAGIC)
    if position >= len(data) or data[position] != _VERSION:
        raise ValueError("unsupported index payload version")
    position += 1
    record_count, position = _decode_varint(data, position)
    records = []
    for record_id in range(record_count):
        key_len, position = _decode_varint(data, position)
        if key_len < 0 or position + key_len > len(data):
            raise ValueError("truncated index payload")
        key = bytes(data[position:position + key_len]).decode("utf-8")
        position += key_len
        if position >= len(data):
            raise ValueError("truncated index payload")
        kind = _KIND_BY_ID.get(data[position])
        if kind is None:
            raise ValueError("unknown rig kind in index payload")
        position += 1
        record = {"id": record_id, "key": key, "kind": kind}
        for field in ("a", "b", "rate", "span"):
            value, position = _decode_varint(data, position)
            record[field] = value
        records.append(record)
    if position != len(data):
        raise ValueError("trailing bytes in index payload")
    return _structure(records, build_postings(records))
