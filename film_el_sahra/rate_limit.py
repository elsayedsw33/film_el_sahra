"""In-memory sliding-window rate limiter and proxy-safe client IP helper.

Rules from ``ARCHITECTURE.md`` section 7 and ``PRD.md`` section 7:
- ``GET /search`` and ``GET /search/actors``: 60 requests per minute per client IP.
- ``POST`` endpoints (``/recommend``, ``/surprise``, ``/similar``): 30 requests
  per minute combined per client IP.
- ``CF-Connecting-IP`` first, then the first public ``X-Forwarded-For`` entry,
  then ``request.client.host``, with every candidate parsed via
  ``ipaddress.ip_address()``.
- Bounded key table (oldest evicted first) so spoofed/cycling IPs cannot grow
  memory without bound.
"""

from __future__ import annotations

import ipaddress
import math
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Request

from film_el_sahra.config import (
    RATE_LIMIT_MAX_KEYS,
    RATE_LIMIT_POST_PER_MIN,
    RATE_LIMIT_SEARCH_PER_MIN,
    RATE_LIMIT_WINDOW_SECONDS,
)


@dataclass(frozen=True, slots=True)
class RateLimitResult:
    """Outcome of checking one request against a sliding window."""

    allowed: bool
    retry_after: int = 0


def _parse_ip(raw: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    if not raw:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    try:
        return ipaddress.ip_address(cleaned)
    except ValueError:
        return None


def client_ip(request: Request) -> str:
    """Resolve the client IP safely behind Cloudflare + Render's proxy.

    Order:
    1. ``CF-Connecting-IP`` if it parses as an IP address.
    2. First entry across ``X-Forwarded-For`` headers that parses as a global
       (public) IP address.
    3. ``request.client.host`` if it parses as an IP address.
    4. ``"unknown"`` shared fallback bucket.
    """

    cf_ip = _parse_ip(request.headers.get("cf-connecting-ip"))
    if cf_ip is not None:
        return str(cf_ip)

    xff_values = request.headers.getlist("x-forwarded-for")
    if xff_values:
        joined = ",".join(xff_values)
        for part in joined.split(","):
            candidate = _parse_ip(part)
            if candidate is not None and candidate.is_global:
                return str(candidate)

    if request.client is not None:
        peer_ip = _parse_ip(request.client.host)
        if peer_ip is not None:
            return str(peer_ip)

    return "unknown"


def rate_limit_bucket(method: str, path: str) -> tuple[str, int] | None:
    """Return ``(bucket_name, max_requests_per_window)`` or ``None`` if exempt."""

    if method == "GET" and path in {"/search", "/search/actors"}:
        return ("search", RATE_LIMIT_SEARCH_PER_MIN)
    if method == "POST" and path in {"/recommend", "/surprise", "/similar"}:
        return ("post", RATE_LIMIT_POST_PER_MIN)
    return None


class SlidingWindowRateLimiter:
    """Thread-safe, bounded in-memory sliding-window rate limiter."""

    def __init__(
        self,
        window_seconds: float = RATE_LIMIT_WINDOW_SECONDS,
        max_keys: int = RATE_LIMIT_MAX_KEYS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if window_seconds <= 0:
            raise ValueError("window_seconds must be greater than 0.")
        if max_keys <= 0:
            raise ValueError("max_keys must be greater than 0.")
        self._window = float(window_seconds)
        self._max_keys = int(max_keys)
        self._clock = clock
        self._lock = threading.Lock()
        self._hits: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()

    def check(self, ip: str, bucket: str, limit: int) -> RateLimitResult:
        """Record a request if under ``limit``, or return ``retry_after`` seconds."""

        now = self._clock()
        cutoff = now - self._window
        key = (bucket, ip)

        with self._lock:
            timestamps = self._hits.get(key)
            if timestamps is None:
                timestamps = deque()
                self._hits[key] = timestamps
                while len(self._hits) > self._max_keys:
                    self._hits.popitem(last=False)
            else:
                self._hits.move_to_end(key)

            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

            if len(timestamps) >= limit:
                oldest = timestamps[0]
                remaining = max(1, math.ceil((oldest + self._window) - now))
                return RateLimitResult(allowed=False, retry_after=remaining)

            timestamps.append(now)
            return RateLimitResult(allowed=True)

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()
