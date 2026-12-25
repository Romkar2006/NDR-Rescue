import time

from app.tms.ratelimit import RateLimiter


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def time(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


def test_no_more_than_30_calls_in_any_rolling_60s_window():
    clock = FakeClock()
    limiter = RateLimiter(30, time_fn=clock.time, sleep_fn=clock.sleep)
    stamps = []
    for _ in range(60):
        limiter.wait()
        stamps.append(clock.t)

    assert len(stamps) == 60
    for start in stamps:
        in_window = [t for t in stamps if start <= t < start + 60.0]
        assert len(in_window) <= 30, (start, len(in_window))
    # 60 calls at 30 per minute take at least one minute of paced time.
    assert stamps[-1] >= 60.0


def test_429_sets_global_cooldown_for_key():
    clock = FakeClock()
    limiter = RateLimiter(30, time_fn=clock.time, sleep_fn=clock.sleep)
    limiter.wait()  # 1 call in the window
    limiter.on_429(5)
    start = clock.t
    slept = limiter.wait()
    assert clock.t >= start + 5.0
    assert slept >= 5.0


def test_pacing_with_real_sleep_is_short():
    limiter = RateLimiter(600, burst=1)  # 0.1s per call after the burst
    t0 = time.monotonic()
    limiter.wait()
    limiter.wait()
    limiter.wait()
    elapsed = time.monotonic() - t0
    assert elapsed >= 0.2
    assert elapsed < 2.0


def test_shared_limiter_per_key():
    from app.tms.ratelimit import get_limiter, reset_limiters

    reset_limiters()
    a = get_limiter("key-a", 30)
    b = get_limiter("key-a", 30)
    c = get_limiter("key-b", 30)
    assert a is b
    assert a is not c
    reset_limiters()
