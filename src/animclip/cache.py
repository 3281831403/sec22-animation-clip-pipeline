"""Bounded store for assembled request results.

The key of an entry is the whole request -- tier, quality floor and limit --
because the stored answer is already floor-filtered and limit-trimmed; two
requests that share a tier and limit but differ in the floor must not share a
resident.  When the store is full the oldest resident is dropped, so eviction
is fully deterministic and a burst of distinct requests cannot grow it without
bound.  A store with capacity zero admits nothing at all.

Stored values are copied on the way in and on the way out, so a caller that
mutates an answer can neither poison a later lookup nor change the resident
list.  The cache is a pure memoisation layer: a miss always rebuilds the same
answer the manifest scan would give, independent of the configured capacity.
"""

from __future__ import annotations

import copy


class Cache:
    """A small key/value store with a bounded resident count."""

    __slots__ = ("capacity", "_data", "hits", "misses")

    def __init__(self, capacity=8):
        self.capacity = int(capacity)
        self._data = {}
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key_of(spec):
        return (spec.get("tier"), spec.get("min_quality"), spec.get("limit"))

    def get(self, spec):
        key = self.key_of(spec)
        if key in self._data:
            self.hits += 1
            return copy.deepcopy(self._data[key])
        self.misses += 1
        return None

    def put(self, spec, value):
        if self.capacity <= 0:
            return
        key = self.key_of(spec)
        if key not in self._data:
            while len(self._data) >= self.capacity:
                oldest = next(iter(self._data))
                del self._data[oldest]
        self._data[key] = copy.deepcopy(value)

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return sorted(self._data, key=repr)
