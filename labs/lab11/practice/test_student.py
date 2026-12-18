"""Public behavioral contract for Practice 11; unfinished starter functions should fail."""

import bisect
import math
import random
import threading
import time
import unittest

from student import MISSING, LearnedIndex, SharedStore, TieredCache, TimeSeriesStore


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class CountingDB:
    """A loader that counts its calls; `gate` makes it wait so that loads overlap."""

    def __init__(self, data, delay=0.0):
        self.data, self.delay, self.calls = dict(data), delay, 0
        self.gate = None
        self.lock = threading.Lock()

    def __call__(self, key):
        with self.lock:
            self.calls += 1
        value = self.data.get(key)               # read first, then (maybe) stall
        if self.gate is not None:
            self.gate.wait(5)
        if self.delay:
            time.sleep(self.delay)
        return value


# ===================================================================== Part A
class SharedStoreTests(unittest.TestCase):
    def test_ttl_none_values_and_delete(self):
        clock = FakeClock()
        s = SharedStore(clock)
        s.set("a", 1, ttl=10)
        s.set("n", None)
        self.assertEqual(s.get("a"), 1)
        self.assertIsNone(s.get("n"))
        self.assertIs(s.get("zzz"), MISSING)
        clock.now = 10
        self.assertIs(s.get("a"), MISSING)
        self.assertFalse(s.delete("a"))
        self.assertTrue(s.delete("n"))
        self.assertIs(s.get("n"), MISSING)

    def test_lru_eviction_and_pubsub(self):
        s = SharedStore(max_keys=2)
        s.set("a", 1)
        s.set("b", 2)
        s.get("a")
        s.set("c", 3)
        self.assertEqual((s.get("a"), s.get("b"), s.get("c")), (1, MISSING, 3))
        seen = []
        s.subscribe(lambda m: seen.append(("x", m)))
        s.subscribe(lambda m: seen.append(("y", m)))
        s.publish("k")
        self.assertEqual(seen, [("x", "k"), ("y", "k")])

    def test_expired_keys_do_not_count(self):
        clock = FakeClock()
        s = SharedStore(clock, max_keys=2)
        s.set("old", 1, ttl=1)
        s.set("keep", 2)
        clock.now = 5
        s.set("new", 3)
        self.assertEqual((s.get("keep"), s.get("new")), (2, 3))


class TieredCacheTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.db = CountingDB({f"p{i}": {"id": i, "price": 10 + i} for i in range(100)})
        self.store = SharedStore(self.clock)
        self.a = TieredCache(self.db, self.store, self.clock, l1_size=4, l1_ttl=5, l2_ttl=60, negative_ttl=10)
        self.b = TieredCache(self.db, self.store, self.clock, l1_size=4, l1_ttl=5, l2_ttl=60, negative_ttl=10)

    def test_read_path_and_stats(self):
        tiers = []
        for cache in (self.a, self.a, self.b, self.b):
            cache.get("p1")
            tiers.append(cache.last_tier)
        self.assertEqual(tiers, ["loader", "L1", "L2", "L1"])
        self.assertEqual(self.db.calls, 1)
        self.assertEqual(self.a.stats, {"l1_hits": 1, "l2_hits": 0, "loads": 1, "negative_hits": 0})
        self.assertEqual(self.b.stats["l2_hits"], 1)
        self.clock.now = 6                       # L1 expired, L2 still valid
        self.a.get("p1")
        self.assertEqual(self.a.last_tier, "L2")
        self.clock.now = 70                      # both expired
        self.a.get("p1")
        self.assertEqual((self.a.last_tier, self.db.calls), ("loader", 2))

    def test_l1_is_lru_bounded(self):
        for k in ("p1", "p2", "p3", "p4"):
            self.a.get(k)
        self.a.get("p1")
        self.a.get("p5")                         # evicts p2 from L1 (p1 was used recently)
        self.a.get("p1")
        self.assertEqual(self.a.last_tier, "L1")
        self.a.get("p2")
        self.assertEqual(self.a.last_tier, "L2")

    def test_negative_caching(self):
        for _ in range(50):
            self.assertIsNone(self.a.get("ghost"))
        self.assertIsNone(self.b.get("ghost"))
        self.assertEqual(self.db.calls, 1)
        self.assertEqual(self.a.stats["negative_hits"], 49)
        self.assertEqual(self.b.stats["negative_hits"], 1)
        self.db.data["ghost"] = {"id": "new"}
        self.clock.now = 11                      # the negative entry expired
        self.assertEqual(self.a.get("ghost"), {"id": "new"})

    def test_invalidate_reaches_other_servers(self):
        self.a.get("p1")
        self.b.get("p1")
        self.db.data["p1"] = {"id": 1, "price": 999}
        self.a.invalidate("p1")
        self.assertEqual(self.b.get("p1")["price"], 999)
        self.assertEqual(self.b.last_tier, "loader")
        self.assertEqual(self.a.get("p1")["price"], 999)
        self.assertEqual(self.a.last_tier, "L2")

    def test_put_is_write_through(self):
        self.b.get("p2")
        self.a.put("p2", {"id": 2, "price": 1})
        self.assertEqual(self.a.get("p2")["price"], 1)
        self.assertEqual(self.a.last_tier, "L1")
        self.assertEqual(self.b.get("p2")["price"], 1)
        self.assertEqual(self.b.last_tier, "L2")
        self.assertEqual(self.db.calls, 1)

    def test_single_flight(self):
        db = CountingDB({"hot": "v"}, delay=0.2)
        cache = TieredCache(db, SharedStore())
        results, barrier = [], threading.Barrier(16)

        def worker():
            barrier.wait()
            results.append(cache.get("hot"))

        threads = [threading.Thread(target=worker) for _ in range(16)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(results, ["v"] * 16)
        self.assertEqual(db.calls, 1)
        self.assertEqual(cache.stats["loads"], 1)

    def test_different_keys_load_in_parallel(self):
        db = CountingDB({k: k for k in "abcd"}, delay=0.3)
        cache = TieredCache(db, SharedStore())
        start = time.perf_counter()
        threads = [threading.Thread(target=cache.get, args=(k,)) for k in "abcd"]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertLess(time.perf_counter() - start, 0.9)
        self.assertEqual(db.calls, 4)

    def test_loader_errors_are_shared_and_not_cached(self):
        calls, gate = [0], threading.Event()

        def loader(key):
            calls[0] += 1
            gate.wait(5)
            if calls[0] == 1:
                raise TimeoutError("database timeout")
            return "ok"

        cache = TieredCache(loader, SharedStore())
        errors = []

        def worker():
            try:
                cache.get("k")
            except TimeoutError as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for t in threads:
            t.start()
        time.sleep(0.2)
        gate.set()
        for t in threads:
            t.join()
        self.assertEqual((len(errors), calls[0]), (8, 1))
        self.assertEqual(cache.get("k"), "ok")
        self.assertEqual(calls[0], 2)

    def test_no_stale_fill_after_invalidate(self):
        self.db.gate = threading.Event()
        got = []
        reader = threading.Thread(target=lambda: got.append(self.a.get("p7")))
        reader.start()
        time.sleep(0.1)                          # the load is in progress with the old price
        self.db.data["p7"] = {"id": 7, "price": 777}
        self.b.invalidate("p7")                  # another server changed the product
        self.db.gate.set()
        reader.join()
        self.assertEqual(got[0]["price"], 17)    # the caller still gets what the load read
        self.assertIs(self.store.get("p7"), MISSING)     # but it was not installed in L2 ...
        self.db.gate = None
        self.assertEqual(self.a.get("p7")["price"], 777)        # ... or in L1
        self.assertEqual(self.a.last_tier, "loader")


# ===================================================================== Part B
class LearnedIndexTests(unittest.TestCase):
    @staticmethod
    def lognormal(n, seed=4):
        rng = random.Random(seed)
        return sorted({int(rng.lognormvariate(0, 2) * 10**9) for _ in range(n)})

    def test_error_bound_and_lookup(self):
        keys = self.lognormal(30_000)
        index = LearnedIndex(list(reversed(keys)), eps=16)
        for i, k in enumerate(keys):
            self.assertLessEqual(abs(index.predict(k) - i), 16)
        bound = math.ceil(math.log2(2 * 16 + 1)) + 1
        for i in range(0, len(keys), 97):
            self.assertEqual(index.lookup(keys[i]), i)
            self.assertLessEqual(index.last_probes, bound)
        present = set(keys)
        for k in keys[:300]:
            if k + 1 not in present:
                self.assertIsNone(index.lookup(k + 1))
        self.assertLess(len(index.segments), len(keys) / 64 / 2)   # far fewer than B+tree leaves

    def test_sequential_keys_need_one_segment(self):
        index = LearnedIndex(range(200_000), eps=8)
        self.assertEqual(len(index.segments), 1)
        self.assertEqual(index.lookup(123_456), 123_456)

    def test_inserts_buffer_and_retrain(self):
        index = LearnedIndex(range(0, 10_000, 2), eps=4, buffer_limit=10)
        for k in range(1, 19, 2):
            index.insert(k)
        index.insert(4)                           # duplicate: ignored
        self.assertEqual((index.retrains, len(index)), (0, 5_009))
        self.assertTrue(index.contains(7))
        self.assertIsNone(index.lookup(7))        # only trained keys have positions
        self.assertEqual(index.range(0, 8), [0, 1, 2, 3, 4, 5, 6, 7])
        index.insert(19)
        self.assertEqual(index.retrains, 1)
        self.assertEqual(index.lookup(7), 7)
        keys = sorted(index.range(-1, 10**9))
        for i, k in enumerate(keys):
            self.assertLessEqual(abs(index.predict(k) - i), 4)

    def test_empty_index(self):
        index = LearnedIndex([], eps=4, buffer_limit=3)
        self.assertIsNone(index.lookup(5))
        self.assertFalse(index.contains(5))
        for k in (5, 1, 9):
            index.insert(k)
        self.assertEqual((index.lookup(9), len(index)), (2, 3))


# ===================================================================== Part C
def readings(series=4, hours=6, step=10):
    rng = random.Random(9)
    temp = {f"s{i}": 20.0 + i for i in range(series)}
    rows = []
    for ts in range(0, hours * 3600, step):
        for s in temp:
            temp[s] = round(temp[s] + rng.choice((-0.1, 0.0, 0.1)), 1)
            rows.append((ts, s, temp[s]))
    return rows


class TimeSeriesTests(unittest.TestCase):
    def setUp(self):
        self.rows = readings()
        self.store = TimeSeriesStore(3600)
        for r in self.rows:
            self.store.insert(*r)

    def expected(self, series, start, end):
        return [(t, v) for t, s, v in self.rows if s == series and start <= t < end]

    def test_compression_and_exact_queries(self):
        before = self.store.size_bytes()
        self.assertEqual(before, 24 * len(self.rows))
        self.assertEqual(self.store.compress(6 * 3600), 6)
        self.assertEqual(self.store.compress(6 * 3600), 0)
        self.assertLessEqual(self.store.size_bytes() * 10, before)
        info = self.store.chunk_info()
        self.assertEqual([c["start"] for c in info], [h * 3600 for h in range(6)])
        self.assertTrue(all(c["compressed"] and c["rows"] == 1440 for c in info))
        self.assertEqual(sum(c["bytes"] for c in info), self.store.size_bytes())
        for start, end in ((0, 6 * 3600), (1234, 5678), (7200, 7210)):
            self.assertEqual(self.store.query("s2", start, end), self.expected("s2", start, end))
        self.store.query("s1", 3600, 7200)
        self.assertEqual(self.store.last_chunks_scanned, 1)
        self.store.query("s1", 3599, 7201)
        self.assertEqual(self.store.last_chunks_scanned, 3)

    def test_out_of_order_late_and_replacing_inserts(self):
        store = TimeSeriesStore(100)
        for ts in (50, 10, 30, 20):
            store.insert(ts, "x", ts / 10)
        store.compress(100)
        store.insert(40, "x", 4.25)               # late row into a compressed chunk
        store.insert(10, "x", -1.5)               # replaces an existing reading
        store.insert(150, "x", 7.0)
        self.assertEqual(store.query("x", 0, 1000),
                         [(10, -1.5), (20, 2.0), (30, 3.0), (40, 4.25), (50, 5.0), (150, 7.0)])
        self.assertTrue(store.chunk_info()[0]["compressed"])
        self.assertEqual(store.query("missing", 0, 1000), [])

    def test_downsample_and_retention(self):
        rows = self.store.downsample("s0", 0, 3600, 600)
        self.assertEqual(len(rows), 6)
        values = [v for t, v in self.expected("s0", 0, 600)]
        self.assertEqual(rows[0], (0, round(sum(values) / len(values), 3), min(values), max(values), 60))
        self.store.compress(3 * 3600)
        self.assertEqual(self.store.downsample("s0", 0, 3600, 600), rows)
        self.assertEqual(self.store.drop_before(2 * 3600 + 1), 2)
        self.assertEqual(self.store.query("s0", 0, 3 * 3600), self.expected("s0", 7200, 3 * 3600))
        self.assertEqual(len(self.store.chunk_info()), 4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
