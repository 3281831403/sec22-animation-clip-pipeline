"""Scores and LOD tier postings.

Every accepted clip is filed under each target LOD tier, so a
request can walk the short list for its tier instead of the whole bank.  The
estimate is the share of the LOD tier rate that reaches the screen, worked
out from the rate the LOD tier receives per unit of its own extent.

Serialisation writes the whole structure out as JSON with one space of
indentation: easy to inspect by hand, which matters while the tier table is
still moving.

One unit is charged per clip and LOD tier placement.
"""

from __future__ import annotations

import json
import time

from . import Meter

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

_MAGIC = "AQP1"


def score_of(record, tier):
    """Predicted score for one clip at one LOD tier."""
    units = tier["a"] * tier["b"] * FPS
    rate = record["rate"] * 1000 * 1000 / units
    return round(BASE + rate * MULT, 3)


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


def build(records, meter=None):
    """File every clip under every target LOD tier; one unit per placement."""
    meter = meter if meter is not None else Meter()
    postings = {tier["name"]: [] for tier in TIERS}
    for record in records:
        for tier in TIERS:
            meter.charge(1)
            postings[tier["name"]].append(record["id"])
    return _structure(records, postings)


def serialize(index):
    """Write the index out as bytes."""
    payload = {
        "magic": _MAGIC,
        "written_at": round(time.time(), 6),
        "records": index["records"],
        "postings": index["postings"],
    }
    return json.dumps(payload, indent=1).encode("utf-8")


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("magic") != _MAGIC:
        raise ValueError("unknown index payload")
    postings = {name: list(ids) for name, ids in payload["postings"].items()}
    return _structure(payload["records"], postings)