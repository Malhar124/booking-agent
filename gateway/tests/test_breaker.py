from gateway.core.circuit_breaker import CircuitBreaker


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def test_scripted_failure_sequence_walks_every_state():
    clock = Clock()
    b = CircuitBreaker(failures=3, window_s=30, cooldown_s=15, clock=clock)
    for _ in range(2):
        assert b.allow()
        b.record_failure()
    assert b.state == "closed"
    b.record_failure()
    assert b.state == "open" and not b.allow()
    clock.t = 14.9
    assert not b.allow()
    clock.t = 15.0
    assert b.allow() and b.state == "half_open"
    assert not b.allow()  # one probe at a time
    b.record_failure()
    assert b.state == "open"
    clock.t = 30.0
    assert b.allow()
    b.record_success()
    assert b.state == "closed" and b.allow()
    assert b.changes == 5


def test_failures_outside_the_window_do_not_open_the_breaker():
    clock = Clock()
    b = CircuitBreaker(failures=3, window_s=30, cooldown_s=15, clock=clock)
    for t in (0.0, 20.0, 40.0):
        clock.t = t
        b.record_failure()
    assert b.state == "closed"


def test_a_probe_that_never_reports_is_replaced_after_the_cooldown():
    clock = Clock()
    b = CircuitBreaker(failures=1, window_s=30, cooldown_s=15, clock=clock)
    b.record_failure()
    clock.t = 15.0
    assert b.allow()
    clock.t = 30.0
    assert b.allow()
