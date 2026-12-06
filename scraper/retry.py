"""Async retry with exponential backoff + jitter. Pure asyncio, no third-party deps."""
from __future__ import annotations

import asyncio
import logging
import random
from typing import Awaitable, Callable, TypeVar

log = logging.getLogger(__name__)
T = TypeVar("T")


class RetryableError(Exception):
    """Transient failure (timeout, 429, 5xx, bot-challenge page). Safe to retry."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class NotFoundError(Exception):
    """Permanent failure (404 / unknown item). Never retried."""


def compute_delay(attempt: int, base: float, cap: float, retry_after: float | None,
                  rand: Callable[[], float]) -> float:
    """'Equal jitter' backoff: half of the exponential step is fixed, half is random.
    A server-provided Retry-After is honoured (capped)."""
    step = min(cap, base * (2 ** attempt))
    delay = step / 2 + rand() * step / 2
    if retry_after is not None:
        delay = max(delay, min(retry_after, cap))
    return delay


async def retry_async(
    fn: Callable[[], Awaitable[T]],
    *,
    retries: int = 4,
    base_delay: float = 0.5,
    max_delay: float = 30.0,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    rand: Callable[[], float] = random.random,
) -> T:
    """Call `fn` until it succeeds; only RetryableError is retried (max `retries` retries)."""
    attempt = 0
    while True:
        try:
            return await fn()
        except RetryableError as exc:
            if attempt >= retries:
                raise
            delay = compute_delay(attempt, base_delay, max_delay, exc.retry_after, rand)
            log.warning("retryable error (%s); attempt %d/%d, sleeping %.2fs", exc, attempt + 1, retries, delay)
            await sleep(delay)
            attempt += 1
