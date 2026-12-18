"""Starter API for Practice 11. Complete the classes without changing their signatures."""

import time

MISSING = object()          # "no entry" marker returned by SharedStore.get


# ===================================================== Part A: the two-tier cache
class SharedStore:
    """The L2 tier (like Redis), shared by every TieredCache. Must be thread-safe."""

    def __init__(self, clock=time.monotonic, max_keys=None):
        self.clock = clock
        self.max_keys = max_keys
        raise NotImplementedError("Store values with optional TTLs, LRU eviction, and subscribers")

    def get(self, key):
        raise NotImplementedError

    def set(self, key, value, ttl=None) -> None:
        raise NotImplementedError

    def delete(self, key) -> bool:
        raise NotImplementedError

    def subscribe(self, callback) -> None:
        raise NotImplementedError

    def publish(self, message) -> None:
        raise NotImplementedError


class TieredCache:
    """One application server's cache: L1 (in process) -> L2 (SharedStore) -> loader."""

    def __init__(self, loader, store, clock=time.monotonic, l1_size=128, l1_ttl=5.0, l2_ttl=60.0,
                 negative_ttl=10.0):
        self.stats = {"l1_hits": 0, "l2_hits": 0, "loads": 0, "negative_hits": 0}
        self.last_tier = None
        raise NotImplementedError("Read path, negative caching, single flight, invalidation, no stale fills")

    def get(self, key):
        raise NotImplementedError

    def put(self, key, value) -> None:
        raise NotImplementedError

    def invalidate(self, key) -> None:
        raise NotImplementedError


# ========================================== Part B: an error-bounded learned index
class LearnedIndex:
    def __init__(self, keys, eps=32, buffer_limit=256):
        self.segments = []
        self.last_probes = 0
        self.retrains = 0
        raise NotImplementedError("Build segments that predict every position within eps")

    def predict(self, key) -> int:
        raise NotImplementedError

    def lookup(self, key):
        raise NotImplementedError

    def contains(self, key) -> bool:
        raise NotImplementedError

    def insert(self, key) -> None:
        raise NotImplementedError

    def range(self, lo, hi) -> list:
        raise NotImplementedError

    def __len__(self) -> int:
        raise NotImplementedError


# ============================================ Part C: a compressed time-series store
class TimeSeriesStore:
    def __init__(self, chunk_seconds=3600):
        self.last_chunks_scanned = 0
        raise NotImplementedError("Time chunks with byte-level compression")

    def insert(self, ts, series, value) -> None:
        raise NotImplementedError

    def compress(self, before_ts) -> int:
        raise NotImplementedError

    def query(self, series, start, end) -> list:
        raise NotImplementedError

    def downsample(self, series, start, end, width) -> list:
        raise NotImplementedError

    def drop_before(self, ts) -> int:
        raise NotImplementedError

    def size_bytes(self) -> int:
        raise NotImplementedError

    def chunk_info(self) -> list:
        raise NotImplementedError
