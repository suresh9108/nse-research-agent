from nse_research_agent.rate_limit import RateLimitScheduler


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, delay: float) -> None:
        self.sleeps.append(delay)
        self.now += delay


def test_scheduler_spaces_requests() -> None:
    fake = FakeClock()
    limiter = RateLimitScheduler(
        min_interval_seconds=0.15,
        max_per_second=8,
        max_per_minute=400,
        max_per_30_minutes=1800,
        clock=fake.clock,
        sleeper=fake.sleep,
    )
    limiter.wait_turn()
    limiter.wait_turn()
    limiter.wait_turn()
    assert fake.sleeps
    assert all(delay >= 0.149 for delay in fake.sleeps)
    assert fake.now >= 0.30


def test_scheduler_honors_per_second_cap() -> None:
    fake = FakeClock()
    limiter = RateLimitScheduler(
        min_interval_seconds=0.0,
        max_per_second=2,
        max_per_minute=400,
        max_per_30_minutes=1800,
        clock=fake.clock,
        sleeper=fake.sleep,
    )
    limiter.wait_turn()
    limiter.wait_turn()
    limiter.wait_turn()
    assert fake.sleeps
    assert fake.now >= 1.0
