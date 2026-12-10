"""Intake for raw animation clip manifest lines.

A line is kept only when it passes every documented constraint, checked in the
same order the reference reader uses:

* exactly six ``|`` separated segments;
* the key matches ``[a-z][a-z0-9_-]{1,15}``;
* the rig name (case insensitive) is one of :data:`KINDS`;
* the four numeric segments are 1 to 7 decimal digits each;
* both dimensions are even and inside their documented ranges;
* the rate and span sit inside their documented ranges.

Anything else is dropped and counted under a short reason code; a dropped line
never becomes a record and never moves a downstream counter.

Each input line is charged one unit for the split; an accepted record is
charged one more unit when it is filed by the index builder.
"""

from __future__ import annotations

import re

from . import Meter

KINDS = ('humanoid', 'quadruped', 'winged', 'mech')

A_MIN, A_MAX = 128, 7680
B_MIN, B_MAX = 128, 4320
RATE_MIN, RATE_MAX = 40, 40000
SPAN_MIN, SPAN_MAX = 1000, 3600000

_KEY = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
_DIGITS = re.compile(r"[0-9]{1,7}\Z")


def clean_kind(kind):
    """Normalise a rig spelling for display and lookup."""
    return kind.strip().lower()


def _bump(reasons, code):
    reasons[code] = reasons.get(code, 0) + 1


def parse_lines(lines, meter=None):
    """Split raw lines into validated records.

    Returns ``(records, reasons)``.  ``reasons`` maps a short code to the
    number of lines dropped for it; records receive ids in acceptance order
    starting at 0.  Each examined line costs one unit.
    """
    meter = meter if meter is not None else Meter()
    records = []
    reasons = {}
    for line in lines:
        meter.charge(1)
        parts = line.strip().split("|")
        if len(parts) != 6:
            _bump(reasons, "bad_fields")
            continue
        key, kind, a_text, b_text, rate_text, span_text = parts
        if not _KEY.match(key):
            _bump(reasons, "bad_key")
            continue
        kind = clean_kind(kind)
        if kind not in KINDS:
            _bump(reasons, "bad_kind")
            continue
        if not (
            _DIGITS.match(a_text)
            and _DIGITS.match(b_text)
            and _DIGITS.match(rate_text)
            and _DIGITS.match(span_text)
        ):
            _bump(reasons, "bad_number")
            continue
        a, b = int(a_text), int(b_text)
        if a % 2 or b % 2 or not (A_MIN <= a <= A_MAX) or not (B_MIN <= b <= B_MAX):
            _bump(reasons, "bad_geometry")
            continue
        rate, span = int(rate_text), int(span_text)
        if not RATE_MIN <= rate <= RATE_MAX:
            _bump(reasons, "bad_rate")
            continue
        if not SPAN_MIN <= span <= SPAN_MAX:
            _bump(reasons, "bad_span")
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
    return records, reasons
