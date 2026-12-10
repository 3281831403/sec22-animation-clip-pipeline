"""Run summary.

The summary is the only thing most operators look at, so it stays small and
flat: intake and plan counters, cache accounting and the busiest rig names.
It carries no wall clock reading, which keeps two runs over the same batch
byte for byte identical; :func:`render` sorts every key so the rendered text
is deterministic as well.
"""

from __future__ import annotations

import json


def build(state):
    """Collect the counters for a run."""
    stats = state["stats"]
    cache = state["cache"]

    per_kind = {}
    for record in state["records"]:
        name = record["kind"]
        per_kind[name] = per_kind.get(name, 0) + 1
    busiest = sorted(per_kind.items(), key=lambda entry: (-entry[1], entry[0]))[:3]

    accepted = int(stats.get("accepted", 0))
    rejected = int(stats.get("rejected", 0))
    return {
        "clips": accepted,
        "rejected": rejected,
        "reject_reasons": dict(stats.get("reject_reasons", {})),
        "total": accepted + rejected,
        "indexed": int(state["index"].get("indexed", 0)),
        "plans": int(stats.get("plans", 0)),
        "candidates": int(stats.get("candidates", 0)),
        "cache_hits": int(cache.hits),
        "cache_misses": int(cache.misses),
        "top_rigs": [list(entry) for entry in busiest],
        "version": "1",
    }


def render(report):
    """Render a summary as deterministic text."""
    return json.dumps(report, indent=1, sort_keys=True)
