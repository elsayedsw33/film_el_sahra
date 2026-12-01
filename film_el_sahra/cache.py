"""In-process TTL cache for parsed TMDB payloads.

The rules come from ``ARCHITECTURE.md`` section 5:

- one hour TTL for everything;
- hard cap of 500 entries, oldest inserted evicted first;
- the key is the request path, the sorted query parameters and the language,
  because TMDB localises ``title`` and ``overview`` per language;
- only parsed payloads are stored, never request objects or headers, so a
  cached entry can never carry the API token.

The methods are synchronous on purpose. Every critical section is a couple of
dict operations with no ``await`` inside it, which makes the cache safe to call
from async code while keeping it testable with plain pytest (no extra
dependency). The lock also makes it safe if a thread ever touches it.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from typing import Any

from film_el_sahra.config import CACHE_MAX_ENTRIES, CACHE_TTL_SECONDS


def build_key(
    path: str,
    params: Mapping[str, Any] | None = None,
    language: str | None = None,
) -> str:
    """Build a deterministic cache key from a path, its query and a language.

    Query parameters are sorted, so two requests that differ only in the order
    they were written share one entry. ``None`` values are dropped, because
    they are not sent to TMDB either.
    """

    key = path if path.startswith("/") else f"/{path}"
    if params:
        pairs = sorted(
            (str(name), str(value))
            for name, value in params.items()
            if value is not None
        )
        if pairs:
            key = f"{key}?{'&'.join(f'{name}={value}' for name, value in pairs)}"
    if language:
        separator = "&" if "?" in key else "?"
        key = f"{key}{separator}language={language}"
    return key


class TTLCache:
    """A small, bounded, thread-safe cache with a fixed time to live."""

    def __init__(
        self,
        ttl_seconds: float = CACHE_TTL_SECONDS,
        max_entries: int = CACHE_MAX_ENTRIES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be greater than 0.")
        if max_entries <= 0:
            raise ValueError("max_entries must be greater than 0.")

        self._ttl = float(ttl_seconds)
        self._max_entries = int(max_entries)
        self._clock = clock
        self._lock = threading.Lock()
        # Insertion order is the eviction order: the first key is the oldest.
        self._entries: OrderedDict[str, tuple[float, Any]] = OrderedDict()

    def get(self, key: str) -> Any:
        """Return the cached value, or ``None`` when it is missing or expired."""

        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            expires_at, value = entry
            if expires_at <= self._clock():
                del self._entries[key]
                return None
            return value

    def set(self, key: str, value: Any) -> None:
        """Store a value, refresh its position, and enforce the size cap."""

        if value is None:
            raise ValueError("TTLCache does not store None; use a sentinel value.")

        now = self._clock()
        with self._lock:
            # Re-inserting moves the key to the newest position.
            self._entries.pop(key, None)
            self._entries[key] = (now + self._ttl, value)
            self._drop_expired_locked(now)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def _drop_expired_locked(self, now: float) -> None:
        # A single TTL means insertion order is also expiry order, so the scan
        # can stop at the first entry that is still alive.
        while self._entries:
            oldest_key = next(iter(self._entries))
            if self._entries[oldest_key][0] > now:
                return
            del self._entries[oldest_key]
