"""Print the current value of every counted target next to its threshold.

Run from the repository root::

    python tools/bench.py

The batch is generated here, so the numbers move only when the implementation
moves.  Every line is one target: current value, comparison, threshold, verdict.
"""

from __future__ import annotations

import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from animclip import Meter, cache, index, pipeline, query  # noqa: E402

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
FLOORS = (
    250, 400, 550, 700,
)
TIGHT_FLOORS = (
    0, 150, 300, 450,
    600, 750, 900, 1000,
)
LIMITS = (
    3, 5, 8, 12,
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

CORPUS = 180
BAD = 20
PLANS = 30
CAPACITY = 8

SCALE_CORPUS = 1800
SCALE_BAD = 180

BUILD_OPS_MAX = 357
INDEX_BYTES_MAX = 2889
PLAN_OPS_MAX = 304
TIGHT_OPS_MAX = 52
WARM_RATIO_MAX = 0.05
ACC_MIN = 0.95
SCALE_BUILD_OPS_MAX = 3591
SCALE_BYTES_MAX = 27836
SCALE_PLAN_OPS_MAX = 318
SCALE_TIGHT_OPS_MAX = 50
ACCEPTED_EXPECT = CORPUS - BAD
SCALE_ACCEPTED_EXPECT = SCALE_CORPUS - SCALE_BAD
EXPECTED_FIELD_COUNT = 11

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
    """Twenty malformed lines, covering every rejection reason."""
    return [
        "not-a-line",
        "ac0001|humanoid|1920|1080|8000",
        "ac0001|humanoid|1920|1080|8000|120000|extra",
        "",
        "AC0001|humanoid|1920|1080|8000|120000",
        "0001|humanoid|1920|1080|8000|120000",
        "a|humanoid|1920|1080|8000|120000",
        "ac0001|zzz|1920|1080|8000|120000",
        "ac0001||1920|1080|8000|120000",
        "ac0001|quadrupedx|1920|1080|8000|120000",
        "ac0001|humanoid|1921|1080|8000|120000",
        "ac0001|humanoid|1920|1081|8000|120000",
        "ac0001|humanoid|0|1080|8000|120000",
        "ac0001|humanoid|1920|99999|8000|120000",
        "ac0001|humanoid|abcdef|1080|8000|120000",
        "ac0001|humanoid|1920|1080|39|120000",
        "ac0001|humanoid|1920|1080|40001|120000",
        "ac0001|humanoid|1920|1080|8000|999",
        "ac0001|humanoid|1920|1080|8000|3600001",
        "ac0001|humanoid|1920|1080|8000|1s",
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


def make_plans(seed, n, limit=None):
    rng = random.Random(seed)
    floors = FLOORS if limit is None else TIGHT_FLOORS
    plans = []
    seen = set()
    attempts = 0
    while len(plans) < n:
        attempts += 1
        if attempts > 50000:
            raise ValueError("cannot build %d distinct plans" % n)
        spec = {
            "tier": rng.choice([tier["name"] for tier in TIERS]),
            "min_quality": rng.choice(floors),
            "limit": limit if limit is not None else rng.choice(LIMITS),
        }
        key = (spec["tier"], spec["min_quality"], spec["limit"])
        if key in seen:
            continue
        seen.add(key)
        plans.append(spec)
    return plans


def batch_with_rejects(seed, total, bad):
    good = make_lines(seed, total - bad)
    half = len(good) // 2
    noisy = bad_lines() * (bad // len(bad_lines()))
    return good[:half] + noisy + good[half:]


def f1(got, want):
    got_ids = {hit["id"] for hit in got}
    want_ids = {hit["id"] for hit in want}
    if not want_ids:
        return 1.0 if not got_ids else 0.0
    if not got_ids:
        return 0.0
    common = len(got_ids & want_ids)
    if not common:
        return 0.0
    precision = common / len(got_ids)
    recall = common / len(want_ids)
    return 2 * precision * recall / (precision + recall)


def rows():
    out = []
    lines = batch_with_rejects(49, CORPUS, BAD)

    build_meter = Meter()
    state = pipeline.build(lines, capacity=CAPACITY, meter=build_meter)
    out.append(("intake ops", build_meter.ops, "<=", BUILD_OPS_MAX))

    report = pipeline.summarize(state)
    out.append(("accepted", report.get("clips"), "==", ACCEPTED_EXPECT))
    out.append(("rejected", report.get("rejected"), "==", BAD))
    out.append(("summary fields", len(report), "==", EXPECTED_FIELD_COUNT))

    payload_lines = batch_with_rejects(48, CORPUS, BAD)
    payload_state = pipeline.build(payload_lines, capacity=CAPACITY)
    data = index.serialize(payload_state["index"])
    out.append(("serialized bytes", len(data), "<=", INDEX_BYTES_MAX))
    try:
        same = index.serialize(index.deserialize(data)) == data
    except Exception:
        same = False
    out.append(("roundtrip identical", 1 if same else 0, "==", 1))

    plan_lines = batch_with_rejects(44, CORPUS, BAD)
    plan_reference = parse_reference(plan_lines)
    plan_state = pipeline.build(plan_lines, capacity=CAPACITY)
    plans = make_plans(103, PLANS)
    scores = []
    for spec in plans:
        got = pipeline.plan(plan_state, spec)["hits"]
        scores.append(f1(got, reference_hits(plan_reference, spec)))
    out.append(("mean f1", round(sum(scores) / len(scores), 4), ">=", ACC_MIN))
    out.append(("plan ops", plan_state["meter"].ops, "<=", PLAN_OPS_MAX))

    tight_lines = batch_with_rejects(45, CORPUS, BAD)
    tight_state = pipeline.build(tight_lines, capacity=CAPACITY)
    for spec in make_plans(111, PLANS, limit=1):
        pipeline.plan(tight_state, spec)
    out.append(("plan ops (limit 1)", tight_state["meter"].ops, "<=", TIGHT_OPS_MAX))

    warm_lines = batch_with_rejects(46, CORPUS, BAD)
    warm_reference = parse_reference(warm_lines)
    warm_state = pipeline.build(warm_lines, capacity=max(CAPACITY, 8))
    warm_specs = [
        {"tier": TIERS[position % 5]["name"], "min_quality": FLOORS[position % 4], "limit": 5}
        for position in range(8)
    ]
    before = warm_state["meter"].ops
    first = [pipeline.plan(warm_state, spec)["hits"] for spec in warm_specs]
    first_cost = warm_state["meter"].ops - before
    before = warm_state["meter"].ops
    second = [pipeline.plan(warm_state, spec)["hits"] for spec in warm_specs]
    second_cost = warm_state["meter"].ops - before
    ratio = 1.0 if not first_cost else second_cost / first_cost
    out.append(("warm/cold ratio", round(ratio, 3), "<=", WARM_RATIO_MAX))
    warm_wrong = sum(
        1
        for spec, hits in zip(warm_specs, second)
        if f1(hits, reference_hits(warm_reference, spec)) < 1.0
    )
    out.append(("warm wrong", warm_wrong, "==", 0))

    cold = pipeline.build(plan_lines, capacity=CAPACITY)
    mismatches = 0
    for spec in plans[:12]:
        want = reference_hits(plan_reference, spec)
        a = pipeline.plan(cold, spec)["hits"]
        b = pipeline.plan(cold, spec)["hits"]
        if a != b or f1(a, want) < 1.0:
            mismatches += 1
    out.append(("consistency mismatches", mismatches, "==", 0))

    capacity_wrong = 0
    for capacity in (0, 1, 3, 8):
        probe = pipeline.build(plan_lines, capacity=capacity)
        for spec in plans[:8]:
            if pipeline.plan(probe, spec)["hits"] != reference_hits(plan_reference, spec):
                capacity_wrong += 1
    out.append(("answers vs capacity", capacity_wrong, "==", 0))

    store = pipeline.build(plan_lines, capacity=4)
    for spec in make_plans(33, 20):
        pipeline.plan(store, spec)
    out.append(("store size at cap 4", store["cache"].stats()["size"], "<=", 4))

    healthy = make_lines(24, CORPUS - BAD)
    poisoned = pipeline.build(
        healthy[: CORPUS // 4] + ["zzclip|zzz|1920|1080|9000|60000"] + healthy[CORPUS // 4 :],
        capacity=CAPACITY,
    )
    poison_report = pipeline.summarize(poisoned)
    out.append(("clips kept", poison_report.get("clips"), "==", ACCEPTED_EXPECT))

    probe = pipeline.build(plan_lines, capacity=CAPACITY)
    before_text = pipeline.text(probe)
    before_bytes = index.serialize(probe["index"])
    leaked = 0
    for spec in (
        {"tier": TIERS[3]["name"], "min_quality": 400, "limit": 5, "extra": 1},
        {"tier": "x999", "min_quality": 400, "limit": 5},
        {"tier": TIERS[3]["name"], "min_quality": -1, "limit": 5},
        {"tier": TIERS[3]["name"], "min_quality": 400, "limit": 0},
        {"tier": TIERS[3]["name"], "min_quality": 400, "limit": 99},
        {"tier": TIERS[3]["name"], "min_quality": True, "limit": 5},
        {"tier": TIERS[3]["name"], "min_quality": 400, "limit": "5"},
        {"tier": 7, "min_quality": 400, "limit": 5},
        {"tier": TIERS[3]["name"], "min_quality": 400},
        "not a plan",
    ):
        try:
            answer = pipeline.plan(probe, spec)
            if answer.get("ok"):
                leaked += 1
        except Exception:
            leaked += 1
    if pipeline.text(probe) != before_text or index.serialize(probe["index"]) != before_bytes:
        leaked += 1
    out.append(("bad plans accepted", leaked, "==", 0))

    malformed_state = pipeline.build(bad_lines(), capacity=CAPACITY)
    malformed_report = pipeline.summarize(malformed_state)
    out.append(("malformed rejected", malformed_report.get("rejected"), "==", len(bad_lines())))
    out.append(("bad batch accepted", malformed_report.get("clips"), "==", 0))

    zero = pipeline.build(plan_lines, capacity=0)
    for spec in plans[:8]:
        pipeline.plan(zero, spec)
    out.append(("capacity 0 size", zero["cache"].stats()["size"], "==", 0))

    one = pipeline.build(plan_lines, capacity=CAPACITY)
    two = pipeline.build(plan_lines, capacity=CAPACITY)
    same_bytes = index.serialize(one["index"]) == index.serialize(two["index"])
    out.append(("identical bytes", 1 if same_bytes else 0, "==", 1))
    same_text = pipeline.text(one) == pipeline.text(two)
    out.append(("identical summary", 1 if same_text else 0, "==", 1))

    scale_lines = batch_with_rejects(71, SCALE_CORPUS, SCALE_BAD)
    scale_meter = Meter()
    scale_state = pipeline.build(scale_lines, capacity=CAPACITY, meter=scale_meter)
    out.append(("scale intake ops", scale_meter.ops, "<=", SCALE_BUILD_OPS_MAX))
    out.append(
        (
            "scale accepted",
            pipeline.summarize(scale_state).get("clips"),
            "==",
            SCALE_ACCEPTED_EXPECT,
        )
    )
    out.append(
        ("scale bytes", len(index.serialize(scale_state["index"])), "<=", SCALE_BYTES_MAX)
    )
    scale_reference = parse_reference(scale_lines)
    scale_scores = []
    for spec in make_plans(72, PLANS):
        got = pipeline.plan(scale_state, spec)["hits"]
        scale_scores.append(f1(got, reference_hits(scale_reference, spec)))
    out.append(("scale f1", round(sum(scale_scores) / len(scale_scores), 4), ">=", ACC_MIN))
    out.append(("scale plan ops", scale_state["meter"].ops, "<=", SCALE_PLAN_OPS_MAX))
    scale_tight = pipeline.build(scale_lines, capacity=CAPACITY)
    for spec in make_plans(73, PLANS, limit=1):
        pipeline.plan(scale_tight, spec)
    out.append(("scale tight ops", scale_tight["meter"].ops, "<=", SCALE_TIGHT_OPS_MAX))
    return out


def main():
    print("%-26s %14s %5s %-10s %s" % ("target", "value", "", "threshold", "verdict"))
    failures = 0
    try:
        measured = rows()
    except Exception as exc:  # pragma: no cover - the initial build can raise
        print("measurement failed: %r" % (exc,))
        return 1
    for name, value, op, limit in measured:
        if op == "<=":
            ok = value is not None and value <= limit
        elif op == ">=":
            ok = value is not None and value >= limit
        else:
            ok = value == limit
        failures += 0 if ok else 1
        print(
            "%-26s %14s %5s %-10s %s"
            % (name, value, "", op + " " + str(limit), "PASS" if ok else "FAIL")
        )
    print("\n%d/%d targets met" % (len(measured) - failures, len(measured)))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())