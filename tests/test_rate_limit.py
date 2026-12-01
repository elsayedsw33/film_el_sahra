"""Tests for the in-memory sliding-window rate limiter and client_ip helper."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi.testclient import TestClient
from starlette.requests import Request

from film_el_sahra.main import app, get_provider
from film_el_sahra.rate_limit import SlidingWindowRateLimiter, client_ip
from tests.fakes import FakeProvider, make_item


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _make_request(
    headers: list[tuple[bytes, bytes]] | None = None,
    client: tuple[str, int] | None = ("127.0.0.1", 12345),
) -> Request:
    scope: dict[str, Any] = {
        "type": "http",
        "method": "GET",
        "path": "/search",
        "headers": headers or [],
        "client": client,
    }
    return Request(scope)


@contextmanager
def api_for(
    provider: Any, limiter: SlidingWindowRateLimiter | None = None
) -> Iterator[TestClient]:
    app.dependency_overrides[get_provider] = lambda: provider
    try:
        with TestClient(app) as client:
            if limiter is not None:
                app.state.rate_limiter = limiter
            yield client
    finally:
        app.dependency_overrides.clear()


def _fake_provider() -> FakeProvider:
    items = [make_item(i) for i in range(1, 7)]
    return FakeProvider(
        lambda media_type, params, page: items if page == 1 else [],
        search=lambda query, language: items,
    )


# -- SlidingWindowRateLimiter unit tests -----------------------------------


def test_limiter_allows_up_to_limit_and_blocks_next() -> None:
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter(window_seconds=60.0, max_keys=100, clock=clock)

    for _ in range(5):
        assert limiter.check("1.2.3.4", "post", 5).allowed is True

    blocked = limiter.check("1.2.3.4", "post", 5)
    assert blocked.allowed is False
    assert blocked.retry_after == 60


def test_limiter_window_resets_after_expiry() -> None:
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter(window_seconds=60.0, max_keys=100, clock=clock)

    for _ in range(3):
        assert limiter.check("1.2.3.4", "post", 3).allowed is True
    assert limiter.check("1.2.3.4", "post", 3).allowed is False

    clock.advance(60.0)
    assert limiter.check("1.2.3.4", "post", 3).allowed is True


def test_limiter_isolates_different_ips() -> None:
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter(window_seconds=60.0, max_keys=100, clock=clock)

    for _ in range(2):
        assert limiter.check("1.1.1.1", "post", 2).allowed is True
    assert limiter.check("1.1.1.1", "post", 2).allowed is False
    assert limiter.check("2.2.2.2", "post", 2).allowed is True


def test_limiter_evicts_oldest_ip_when_capped() -> None:
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter(window_seconds=60.0, max_keys=2, clock=clock)

    assert limiter.check("1.1.1.1", "post", 1).allowed is True
    assert limiter.check("2.2.2.2", "post", 1).allowed is True
    # Adding a 3rd key evicts 1.1.1.1.
    assert limiter.check("3.3.3.3", "post", 1).allowed is True
    assert limiter.check("1.1.1.1", "post", 1).allowed is True


# -- client_ip unit tests --------------------------------------------------


def test_client_ip_prefers_cf_connecting_ip_over_spoofed_xff() -> None:
    req = _make_request(
        headers=[
            (b"cf-connecting-ip", b"198.51.100.42"),
            (b"x-forwarded-for", b"203.0.113.9, 172.71.195.88"),
        ]
    )
    assert client_ip(req) == "198.51.100.42"


def test_client_ip_ignores_malformed_cf_and_private_xff() -> None:
    req = _make_request(
        headers=[
            (b"cf-connecting-ip", b"not-an-ip"),
            (b"x-forwarded-for", b"10.0.0.5, 192.168.1.2, 81.97.145.24"),
        ]
    )
    assert client_ip(req) == "81.97.145.24"


def test_client_ip_falls_back_to_socket_peer_and_unknown() -> None:
    req = _make_request(headers=[(b"x-forwarded-for", b"garbage")], client=("127.0.0.1", 80))
    assert client_ip(req) == "127.0.0.1"

    req_unknown = _make_request(headers=[], client=None)
    assert client_ip(req_unknown) == "unknown"


# -- Route integration tests -----------------------------------------------


def test_search_rate_limit_allows_60_and_blocks_61st() -> None:
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter(window_seconds=60.0, max_keys=100, clock=clock)
    headers = {"CF-Connecting-IP": "198.51.100.10"}

    with api_for(_fake_provider(), limiter) as client:
        for _ in range(60):
            resp = client.get("/search", params={"q": "dark"}, headers=headers)
            assert resp.status_code == 200

        blocked = client.get("/search", params={"q": "dark"}, headers=headers)
        assert blocked.status_code == 429
        assert int(blocked.headers["Retry-After"]) == 60
        assert blocked.json() == {"detail": "Too many tries, please wait a moment."}


def test_post_endpoints_share_30_per_minute_limit_and_run_before_validation() -> None:
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter(window_seconds=60.0, max_keys=100, clock=clock)
    headers = {"CF-Connecting-IP": "198.51.100.20"}
    rec_body = {"type": "movie", "moods": ["happy"]}

    with api_for(_fake_provider(), limiter) as client:
        for i in range(30):
            path = "/recommend" if i % 2 == 0 else "/surprise"
            resp = client.post(path, json=rec_body, headers=headers)
            assert resp.status_code == 200

        # 31st POST with an INVALID body must still get 429 (not 422).
        blocked = client.post("/recommend", json={"bad": "field"}, headers=headers)
        assert blocked.status_code == 429
        assert "Retry-After" in blocked.headers
        body = blocked.json()
        assert set(body) == {"detail"}
        assert "Traceback" not in blocked.text
        assert "TMDB" not in blocked.text


def test_spoofed_xff_cannot_bypass_rate_limit_when_cf_header_present() -> None:
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter(window_seconds=60.0, max_keys=100, clock=clock)
    rec_body = {"type": "movie", "moods": ["happy"]}

    with api_for(_fake_provider(), limiter) as client:
        for i in range(30):
            resp = client.post(
                "/recommend",
                json=rec_body,
                headers={
                    "CF-Connecting-IP": "198.51.100.30",
                    "X-Forwarded-For": f"203.0.113.{i + 1}",
                },
            )
            assert resp.status_code == 200

        blocked = client.post(
            "/recommend",
            json=rec_body,
            headers={
                "CF-Connecting-IP": "198.51.100.30",
                "X-Forwarded-For": "203.0.113.200",
            },
        )
        assert blocked.status_code == 429


def test_health_and_static_are_never_rate_limited() -> None:
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter(window_seconds=60.0, max_keys=100, clock=clock)
    headers = {"CF-Connecting-IP": "198.51.100.40"}

    with api_for(_fake_provider(), limiter) as client:
        for _ in range(70):
            assert client.get("/health", headers=headers).status_code == 200
            assert client.get("/static/index.html", headers=headers).status_code == 200
