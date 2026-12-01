"""Tests for security headers, Cache-Control, static serving, and UI language."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi.testclient import TestClient

from film_el_sahra.main import CSP_POLICY, app, get_provider
from tests.fakes import FakeProvider, make_item


@contextmanager
def api_for(provider: Any) -> Iterator[TestClient]:
    app.dependency_overrides[get_provider] = lambda: provider
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()


def _fake_provider() -> FakeProvider:
    items = [make_item(i, genre_ids=(35,)) for i in range(1, 7)]
    return FakeProvider(
        lambda media_type, params, page: items if page == 1 else [],
        search=lambda query, language: items,
    )


def _assert_common_security_headers(headers: Any) -> None:
    assert headers["Content-Security-Policy"] == CSP_POLICY
    assert "unsafe-inline" not in headers["Content-Security-Policy"]
    assert "unsafe-eval" not in headers["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Referrer-Policy"] == "no-referrer"
    assert headers["X-Frame-Options"] == "DENY"


def test_security_headers_and_cache_control_on_api_routes() -> None:
    with api_for(_fake_provider()) as client:
        health_resp = client.get("/health")
        assert health_resp.status_code == 200
        _assert_common_security_headers(health_resp.headers)
        assert health_resp.headers["Cache-Control"] == "no-store"

        rec_resp = client.post(
            "/recommend", json={"type": "movie", "moods": ["happy"]}
        )
        assert rec_resp.status_code == 200
        _assert_common_security_headers(rec_resp.headers)
        assert rec_resp.headers["Cache-Control"] == "no-store"


def test_security_headers_and_cache_control_on_root_and_static() -> None:
    with api_for(_fake_provider()) as client:
        root_resp = client.get("/")
        assert root_resp.status_code == 200
        assert "text/html" in root_resp.headers["Content-Type"]
        _assert_common_security_headers(root_resp.headers)
        assert root_resp.headers["Cache-Control"] == "no-cache"

        static_resp = client.get("/static/index.html")
        assert static_resp.status_code == 200
        _assert_common_security_headers(static_resp.headers)
        assert static_resp.headers["Cache-Control"] == "public, max-age=3600"


def test_ui_language_is_forwarded_to_recommend_and_search() -> None:
    provider = _fake_provider()
    with api_for(provider) as client:
        rec_resp = client.post(
            "/recommend",
            json={"type": "movie", "moods": ["happy"], "ui_language": "en"},
        )
        assert rec_resp.status_code == 200
        assert rec_resp.json()["cards"][0]["why"].startswith("Because you want")

        search_resp = client.get("/search", params={"q": "dark", "lang": "en"})
        assert search_resp.status_code == 200
        assert provider.search_calls == [("dark", "en")]
