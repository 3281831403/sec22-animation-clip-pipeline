"""Intake for raw animation clip manifest lines.

A line is accepted only when it passes every documented check, exactly the
same reading the independent reference batch parser uses:

* exactly six pipe separated segments;
* the clip key matches ``[a-z][a-z0-9_-]{1,15}`` (case is significant, so
  ``AC0001`` is rejected rather than folded);
* the rig spelling normalises (surrounding whitespace stripped, case folded)
  to one of :data:`KINDS`;
* the four numeric fields are plain digit strings of at most seven digits;
* both extents are even and inside ``[A_MIN, A_MAX]`` / ``[B_MIN, B_MAX]``;
* the rate is inside ``[RATE_MIN, RATE_MAX]`` and the span inside
  ``[SPAN_MIN, SPAN_MAX]``.

Every rejection is counted under a short reason code and the line never reaches
the records, so junk cannot shift the ids of the clips behind it or move any
later statistic.

Each raw line costs one unit at the intake mouth, kept or dropped; the charge
does not depend on how many segments survived.
"""

from __future__ import annotations

import re

from . import Meter

KINDS = ('humanoid', 'quadruped', 'winged', 'mech')

KEY_RE = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
DIGITS_RE = re.compile(r"[0-9]{1,7}\Z")

A_MIN, A_MAX = 128, 7680
B_MIN, B_MAX = 128, 4320
RATE_MIN, RATE_MAX = 40, 40000
SPAN_MIN, SPAN_MAX = 1000, 3600000


def clean_kind(kind):
    """Normalise a rig spelling for comparison and display."""
    return kind.strip().lower()


def _bump(reasons, code):
    reasons[code] = reasons.get(code, 0) + 1


def check_line(line):
    """Validate one raw line.

    Returns ``(record_without_id, "")`` when accepted or
    ``(None, reason_code)`` when the line must be dropped.
    """
    parts = line.strip().split("|")
    if len(parts) != 6:
        return None, "bad_fields"
    key, kind_text, a_text, b_text, rate_text, span_text = parts
    if not KEY_RE.match(key):
        return None, "bad_key"
    kind = clean_kind(kind_text)
    if kind not in KINDS:
        return None, "bad_kind"
    if not (
        DIGITS_RE.match(a_text)
        and DIGITS_RE.match(b_text)
        and DIGITS_RE.match(rate_text)
        and DIGITS_RE.match(span_text)
    ):
        return None, "bad_number"
    a = int(a_text)
    b = int(b_text)
    rate = int(rate_text)
    span = int(span_text)
    if a % 2 or b % 2:
        return None, "bad_geometry"
    if not (A_MIN <= a <= A_MAX and B_MIN <= b <= B_MAX):
        return None, "bad_geometry"
    if not RATE_MIN <= rate <= RATE_MAX:
        return None, "bad_rate"
    if not SPAN_MIN <= span <= SPAN_MAX:
        return None, "bad_span"
    return (
        {
            "key": key,
            "kind": kind,
            "a": a,
            "b": b,
            "rate": rate,
            "span": span,
        },
        "",
    )


def parse_lines(lines, meter=None):
    """Split and validate raw lines into records.

    Returns ``(records, reasons)``.  ``reasons`` maps a short code to the
    number of lines dropped for it; ids are assigned in acceptance order
    starting at 0.
    """
    meter = meter if meter is not None else Meter()
    records = []
    reasons = {}
    for line in lines:
        meter.charge(1)
        payload, code = check_line(line)
        if payload is None:
            _bump(reasons, code)
            continue
        payload["id"] = len(records)
        records.append(payload)
    return records, reasons
