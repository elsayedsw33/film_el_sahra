"""Tests for the in-process TTL cache and its key builder."""

from __future__ import annotations

import pytest

from film_el_sahra.cache import TTLCache, build_key
from film_el_sahra.config import CACHE_MAX_ENTRIES


class FakeClock:
    """A monotonic clock that only moves when a test says so."""

    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_missing_key_returns_none() -> None:
    assert TTLCache().get("/3/discover/movie?page=1") is None


def test_stored_value_comes_back() -> None:
    cache = TTLCache()
    payload = {"page": 1, "results": []}

    cache.set("key", payload)

    assert cache.get("key") == payload
    assert len(cache) == 1


def test_entry_expires_after_one_hour() -> None:
    clock = FakeClock()
    cache = TTLCache(clock=clock)
    cache.set("key", {"page": 1})

    clock.advance(3599)
    assert cache.get("key") == {"page": 1}

    clock.advance(2)
    assert cache.get("key") is None


def test_expired_entry_is_dropped_on_read() -> None:
    clock = FakeClock()
    cache = TTLCache(clock=clock)
    cache.set("key", {"page": 1})

    clock.advance(3601)
    cache.get("key")

    assert len(cache) == 0


def test_oldest_entry_is_evicted_at_capacity() -> None:
    cache = TTLCache(max_entries=3)
    for name in ("a", "b", "c"):
        cache.set(name, {"name": name})

    cache.set("d", {"name": "d"})

    assert cache.get("a") is None
    assert cache.get("b") is not None
    assert cache.get("c") is not None
    assert cache.get("d") is not None
    assert len(cache) == 3


def test_cache_never_grows_past_500_entries() -> None:
    cache = TTLCache(clock=FakeClock())

    for index in range(CACHE_MAX_ENTRIES + 1):
        cache.set(f"key-{index}", {"index": index})

    assert len(cache) == CACHE_MAX_ENTRIES
    assert cache.get("key-0") is None
    assert cache.get(f"key-{CACHE_MAX_ENTRIES}") is not None


def test_rewriting_a_key_makes_it_the_newest() -> None:
    cache = TTLCache(max_entries=2)
    cache.set("a", {"value": 1})
    cache.set("b", {"value": 2})

    cache.set("a", {"value": 3})
    cache.set("c", {"value": 4})

    assert cache.get("a") == {"value": 3}
    assert cache.get("b") is None
    assert cache.get("c") is not None


def test_clear_empties_the_cache() -> None:
    cache = TTLCache()
    cache.set("key", {"page": 1})

    cache.clear()

    assert len(cache) == 0
    assert cache.get("key") is None


def test_storing_none_is_rejected() -> None:
    with pytest.raises(ValueError):
        TTLCache().set("key", None)


@pytest.mark.parametrize("bad", [0, -1])
def test_invalid_limits_are_rejected(bad: int) -> None:
    with pytest.raises(ValueError):
        TTLCache(max_entries=bad)
    with pytest.raises(ValueError):
        TTLCache(ttl_seconds=bad)


def test_key_contains_path_and_sorted_query() -> None:
    key = build_key("/3/discover/movie", {"page": 2, "include_adult": "false"})

    assert key == "/3/discover/movie?include_adult=false&page=2"


def test_key_ignores_query_parameter_order() -> None:
    first = build_key("/3/discover/movie", {"a": "1", "b": "2"})
    second = build_key("/3/discover/movie", {"b": "2", "a": "1"})

    assert first == second


def test_key_drops_none_values() -> None:
    assert build_key("/3/discover/movie", {"a": "1", "b": None}) == (
        "/3/discover/movie?a=1"
    )


def test_language_is_part_of_the_key() -> None:
    arabic = build_key("/3/discover/movie", {"page": 1}, "ar")
    english = build_key("/3/discover/movie", {"page": 1}, "en")

    assert arabic != english
    assert arabic.endswith("language=ar")
    assert english.endswith("language=en")


def test_key_with_only_a_language_has_a_single_separator() -> None:
    assert build_key("/genre/movie/list", None, "ar") == (
        "/genre/movie/list?language=ar"
    )


def test_different_paths_never_share_a_key() -> None:
    assert build_key("/discover/movie", {"page": 1}) != build_key(
        "/discover/tv", {"page": 1}
    )
