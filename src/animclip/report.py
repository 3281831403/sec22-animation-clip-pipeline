"""Run summary.

The summary is the only thing most operators look at, so it stays small and
flat: intake counters, the index placement count, the cache counters and the
three busiest rig names with their accepted clip counts.  Every field is
derived from the state alone -- there is no wall clock reading and no
randomness -- so the same state renders to byte-identical text on every
replay and the rendered JSON parses back to the exact report dict.
"""

from __future__ import annotations

import json

from . import __version__


def build(state):
    """Collect the counters for a run."""
    stats = state["stats"]

    per_kind = {}
    for record in state["records"]:
        name = record["kind"]
        per_kind[name] = per_kind.get(name, 0) + 1
    busiest = sorted(per_kind.items(), key=lambda pair: (-pair[1], pair[0]))[:3]

    cache_stats = state["cache"].stats()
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
        "cache_hits": cache_stats["hits"],
        "cache_misses": cache_stats["misses"],
        "top_rigs": [[name, count] for name, count in busiest],
        "version": __version__,
    }


def render(report):
    """Render a summary as deterministic text."""
    return json.dumps(report, indent=1)
