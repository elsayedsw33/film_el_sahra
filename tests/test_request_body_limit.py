"""Request body size is enforced before POST route validation."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi.testclient import TestClient

from film_el_sahra.config import REQUEST_BODY_MAX_BYTES
from film_el_sahra.main import app, get_provider
from film_el_sahra.schemas import FILTERABLE_GENRE_IDS
from tests.fakes import FakeProvider, make_item


@contextmanager
def api_for(provider: Any) -> Iterator[TestClient]:
    app.dependency_overrides[get_provider] = lambda: provider
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()


def _provider() -> FakeProvider:
    items = [make_item(index) for index in range(1, 9)]
    return FakeProvider(lambda media_type, params, page: items if page == 1 else [])


def _valid_body() -> bytes:
    return json.dumps({"type": "movie", "moods": ["happy"]}).encode("utf-8")


def test_exact_body_limit_is_accepted() -> None:
    body = _valid_body()
    content = body + b" " * (REQUEST_BODY_MAX_BYTES - len(body))

    with api_for(_provider()) as client:
        response = client.post(
            "/recommend", content=content, headers={"Content-Type": "application/json"}
        )

    assert len(content) == REQUEST_BODY_MAX_BYTES
    assert response.status_code == 200


def test_one_byte_over_body_limit_returns_friendly_413() -> None:
    body = _valid_body()
    content = body + b" " * (REQUEST_BODY_MAX_BYTES + 1 - len(body))

    with api_for(_provider()) as client:
        response = client.post(
            "/recommend", content=content, headers={"Content-Type": "application/json"}
        )

    assert response.status_code == 413
    assert response.json() == {
        "detail": "Request body is too large. Maximum size is 16 KB."
    }


def test_chunked_body_over_limit_returns_413() -> None:
    body = _valid_body()
    chunks = (body, b" " * (REQUEST_BODY_MAX_BYTES + 1 - len(body)))

    with api_for(_provider()) as client:
        response = client.post(
            "/recommend", content=iter(chunks), headers={"Content-Type": "application/json"}
        )

    assert response.status_code == 413


def test_largest_valid_recommend_request_fits_under_limit() -> None:
    body = {
        "type": "both",
        "moods": ["happy", "sad", "curious"],
        "filters": {
            "min_rating": 8,
            "era": "recent",
            "language": "ko",
            "included_genres": sorted(FILTERABLE_GENRE_IDS),
            "time": "long",
        },
        "seen": [f"movie:{1_000_000_000 + index}" for index in range(300)],
        "ui_language": "en",
    }
    content = json.dumps(body).encode("utf-8")

    assert len(content) < REQUEST_BODY_MAX_BYTES
    with api_for(_provider()) as client:
        response = client.post(
            "/recommend", content=content, headers={"Content-Type": "application/json"}
        )

    assert response.status_code == 200
