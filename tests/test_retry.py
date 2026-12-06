import asyncio

import pytest

from scraper.retry import NotFoundError, RetryableError, compute_delay, retry_async


def test_compute_delay_exponential_equal_jitter():
    assert [compute_delay(a, 0.5, 30, None, lambda: 0.0) for a in range(4)] == [0.25, 0.5, 1.0, 2.0]
    assert [compute_delay(a, 0.5, 30, None, lambda: 1.0) for a in range(4)] == [0.5, 1.0, 2.0, 4.0]
    assert compute_delay(10, 0.5, 30, None, lambda: 1.0) == 30  # capped
    assert compute_delay(0, 0.5, 30, 5.0, lambda: 0.0) == 5.0   # Retry-After honoured
    assert compute_delay(0, 0.5, 30, 999, lambda: 0.0) == 30    # ...but capped


def test_retries_then_succeeds_with_growing_delays():
    delays, calls = [], {"n": 0}

    async def sleep(d): delays.append(d)

    async def flaky():
        calls["n"] += 1
        if calls["n"] < 4:
            raise RetryableError("503")
        return "ok"

    assert asyncio.run(retry_async(flaky, retries=4, base_delay=1, sleep=sleep, rand=lambda: 0.0)) == "ok"
    assert calls["n"] == 4 and delays == [0.5, 1.0, 2.0]


def test_gives_up_after_max_retries():
    calls = {"n": 0}

    async def sleep(d): pass

    async def always():
        calls["n"] += 1
        raise RetryableError("boom")

    with pytest.raises(RetryableError):
        asyncio.run(retry_async(always, retries=2, sleep=sleep))
    assert calls["n"] == 3  # 1 try + 2 retries


def test_non_retryable_is_not_retried():
    calls = {"n": 0}

    async def missing():
        calls["n"] += 1
        raise NotFoundError("404")

    with pytest.raises(NotFoundError):
        asyncio.run(retry_async(missing))
    assert calls["n"] == 1
