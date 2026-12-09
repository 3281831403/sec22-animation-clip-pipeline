"""Public checks for the animation clip streaming planner pipeline.

The batch below is generated deterministically so a failure is reproducible.
Nothing here measures a budget; it pins the contract the counted targets are
built on: what a batch reports about itself, what a hit looks like, how the
score floor narrows a result, that the payload round-trips and that the summary
carries the documented fields.
"""

from __future__ import annotations

import json
import random
import re

from animclip import cache, index, pipeline, query

GEOMETRIES = (
    (3840, 2160), (2560, 1440), (1920, 1080), (1440, 810),
    (1080, 608), (768, 432), (576, 324), (384, 216),
)
RATES = (
    60, 90, 140, 220,
    340, 520, 800, 1200,
    2000,
)
KINDS = ('humanoid', 'quadruped', 'winged', 'mech')
SPANS = (
    1000, 4000, 8000, 15000,
    30000, 60000,
)
TIERS = index.TIERS
TIER_BY_NAME = index.TIER_BY_NAME
FPS = index.FPS
BASE = index.BASE
MULT = index.MULT
QUALITY_MAX = index.QUALITY_MAX

A_MIN, A_MAX = 128, 7680
B_MIN, B_MAX = 128, 4320
RATE_MIN, RATE_MAX = 40, 40000
SPAN_MIN, SPAN_MAX = 1000, 3600000

_KEY = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
_DIGITS = re.compile(r"[0-9]{1,7}\Z")


def make_lines(seed, n):
    """Deterministic batch of well formed lines."""
    rng = random.Random(seed)
    lines = []
    for position in range(n):
        a, b = rng.choice(GEOMETRIES)
        kind = rng.choice(KINDS)
        if rng.random() < 0.15:
            kind = kind.upper()
        lines.append(
            "ac%04d|%s|%d|%d|%d|%d"
            % (position + 1, kind, a, b, rng.choice(RATES), rng.choice(SPANS))
        )
    return lines


def bad_lines():
    """Eight malformed lines covering the rejection reasons."""
    return [
        "not-a-line",
        "ac0001|humanoid|1920|1080|8000",
        "ac0001|humanoid|1920|1080|8000|120000|extra",
        "AC0001|humanoid|1920|1080|8000|120000",
        "ac0001|zzz|1920|1080|8000|120000",
        "ac0001|humanoid|1921|1080|8000|120000",
        "ac0001|humanoid|1920|1080|39|120000",
        "ac0001|humanoid|1920|1080|8000|999",
    ]


def parse_reference(lines):
    """Independent reading of a batch, used as ground truth."""
    records = []
    for line in lines:
        parts = line.strip().split("|")
        if len(parts) != 6:
            continue
        key, kind, a_text, b_text, rate_text, span_text = parts
        if not _KEY.match(key):
            continue
        kind = kind.lower()
        if kind not in KINDS:
            continue
        if not _DIGITS.match(a_text) or not _DIGITS.match(b_text):
            continue
        if not _DIGITS.match(rate_text) or not _DIGITS.match(span_text):
            continue
        a, b = int(a_text), int(b_text)
        if a % 2 or b % 2:
            continue
        if not (A_MIN <= a <= A_MAX and B_MIN <= b <= B_MAX):
            continue
        rate, span = int(rate_text), int(span_text)
        if not RATE_MIN <= rate <= RATE_MAX:
            continue
        if not SPAN_MIN <= span <= SPAN_MAX:
            continue
        records.append(
            {
                "id": len(records),
                "key": key,
                "kind": kind,
                "a": a,
                "b": b,
                "rate": rate,
                "span": span,
            }
        )
    return records


def reference_score(record, tier):
    units = tier["a"] * tier["b"] * FPS
    rate = record["rate"] if record["rate"] < tier["rate"] else tier["rate"]
    return min(QUALITY_MAX, max(0, BASE + MULT * ((rate * 1000 * 1000) // units)))


def reference_hits(records, spec):
    tier = TIER_BY_NAME[spec["tier"]]
    rows = []
    for record in records:
        if record["a"] < tier["a"] or record["b"] < tier["b"]:
            continue
        score = reference_score(record, tier)
        if score < spec["min_quality"]:
            continue
        rows.append((score, record))
    rows.sort(key=lambda pair: (-pair[0], pair[1]["key"]))
    return [
        {
            "id": record["key"],
            "tier": tier["name"],
            "score": score,
            "kps": record["rate"],
        }
        for score, record in rows[: spec["limit"]]
    ]


def test_batch_counts_clean_and_malformed():
    lines = make_lines(11, 40) + bad_lines()
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["clips"] == 40
    assert report["rejected"] == len(bad_lines())
    assert report["total"] == len(lines)
    assert sum(report["reject_reasons"].values()) == len(bad_lines())


def test_plan_shape_and_order():
    lines = make_lines(12, 60)
    state = pipeline.build(lines)
    spec = {"tier": TIERS[0]["name"], "min_quality": 250, "limit": 5}
    answer = pipeline.plan(state, spec)
    assert answer["ok"] is True
    hits = answer["hits"]
    assert isinstance(hits, list) and len(hits) == 5
    for hit in hits:
        assert set(hit) == {"id", "tier", "score", "kps"}
        assert isinstance(hit["id"], str)
        assert hit["tier"] == TIERS[0]["name"]
        assert isinstance(hit["score"], int) and not isinstance(hit["score"], bool)
        assert isinstance(hit["kps"], int) and not isinstance(hit["kps"], bool)
    order = [(-hit["score"], hit["id"]) for hit in hits]
    assert order == sorted(order)


def test_quality_floor_narrows_result():
    lines = make_lines(13, 80)
    records = parse_reference(lines)
    state = pipeline.build(lines)
    for tier, floor, limit in (
        (TIERS[3], 550, 4),
        (TIERS[4], 400, 3),
        (TIERS[0], 250, 6),
    ):
        spec = {"tier": tier["name"], "min_quality": floor, "limit": limit}
        got = [hit["id"] for hit in pipeline.plan(state, spec)["hits"]]
        want = [hit["id"] for hit in reference_hits(records, spec)]
        assert got == want, spec


def test_serialized_payload_roundtrips():
    lines = make_lines(14, 60) + bad_lines()
    records = parse_reference(lines)
    state = pipeline.build(lines)
    data = index.serialize(state["index"])
    assert isinstance(data, bytes) and data
    restored = index.deserialize(data)
    assert index.serialize(restored) == data
    for tier, floor, limit in (
        (TIERS[1], 400, 4),
        (TIERS[3], 550, 2),
        (TIERS[4], 250, 6),
    ):
        spec = {"tier": tier["name"], "min_quality": floor, "limit": limit}
        from_copy = query.run(restored, cache.Cache(8), spec)
        assert [hit["id"] for hit in from_copy] == [
            hit["id"] for hit in reference_hits(records, spec)
        ], spec


def test_summary_schema_and_rendered_text():
    lines = make_lines(15, 50)
    state = pipeline.build(lines)
    assert pipeline.plan(state, {"tier": TIERS[1]["name"], "min_quality": 400, "limit": 3})["ok"] is True
    report = pipeline.summarize(state)
    expected = {
    "clips",
    "rejected",
    "reject_reasons",
    "total",
    "indexed",
    "plans",
    "candidates",
    "cache_hits",
    "cache_misses",
    "top_rigs",
    "version",
}
    assert set(report) == expected
    assert report["version"] == "1"
    assert report["plans"] == 1
    assert report["clips"] == 50
    rendered = pipeline.text(state)
    parsed = json.loads(rendered)
    assert parsed == report
    assert parsed["top_rigs"]
    for entry in parsed["top_rigs"]:
        assert isinstance(entry, list) and len(entry) == 2
        assert isinstance(entry[0], str) and isinstance(entry[1], int)