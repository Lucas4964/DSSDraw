import time

from dssdraw.engine.pool import EnginePool


def test_pool_hands_out_fresh_distinct_workers():
    pool = EnginePool(spares=1)
    got = []
    try:
        a = pool.acquire("model")
        got.append(a)
        t0 = time.perf_counter()
        time.sleep(1.5)                      # let the spare warm up
        b = pool.acquire("study")
        got.append(b)
        warm = time.perf_counter() - t0 - 1.5
        assert a.pid != b.pid
        assert a.role == "model" and b.role == "study"
        assert a.call("ping") == b.call("ping") == "pong"
        assert warm < 0.5                    # a warm spare is handed out immediately
    finally:
        for e in got:
            e.close()
        pool.close()
