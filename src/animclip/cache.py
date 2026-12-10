"""Bounded store for assembled request results.

The key of an entry is the whole request shape -- LOD tier, quality floor and
limit -- because any of the three changes the result list.  When the store is
full the oldest resident is dropped (FIFO), so admission is deterministic and
a burst of distinct requests cannot grow the store past its capacity.  A
capacity of zero makes the store a no-op: nothing is ever retained.

Cached values are stored as tuples and copied on read, so a caller mutating a
result can never corrupt a later answer.
"""

from __future__ import annotations


class Cache:
    """A small key/value store with a bounded resident count."""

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
        value = self._data.get(key)
        if value is None:
            self.misses += 1
            return None
        self.hits += 1
        return [dict(hit) for hit in value]

    def put(self, spec, value):
        if self.capacity <= 0:
            return
        key = self.key_of(spec)
        if key in self._data:
            self._data[key] = tuple(dict(hit) for hit in value)
            return
        if len(self._data) >= self.capacity:
            oldest = next(iter(self._data))
            del self._data[oldest]
        self._data[key] = tuple(dict(hit) for hit in value)

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return list(self._data)
