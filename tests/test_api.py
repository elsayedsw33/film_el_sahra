"""Route tests for the two mood endpoints, with the provider dependency replaced.

The routes are exercised through ``TestClient`` so the request body, the
dependency wiring and the error handlers are all covered. The provider is a
fake, so nothing here touches the network.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from fastapi.testclient import TestClient

from film_el_sahra.main import PROVIDER_ERROR_RESPONSES, app, get_provider
from film_el_sahra.providers.tmdb import (
    ProviderAuthError,
    ProviderError,
    ProviderNotFound,
    ProviderRateLimited,
    ProviderTimeout,
)
from tests.fakes import FakeProvider, make_item, make_source

CARD_FIELDS = {
    "id",
    "media_type",
    "title",
    "year",
    "rating",
    "poster_url",
    "imdb_id",
    "overview",
    "genres",
    "why",
}

BODY = {"type": "movie", "moods": ["happy"]}


@contextmanager
def api_for(provider: Any) -> Iterator[TestClient]:
    """Serve the app with ``provider`` injected for the duration of the block."""

    app.dependency_overrides[get_provider] = lambda: provider
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()


def responding_provider(items: list[Any]) -> FakeProvider:
    """Return ``items`` on page 1 and nothing afterwards."""

    return FakeProvider(
        lambda media_type, params, page: items if page == 1 else []
    )


def failing_provider(error: Exception) -> FakeProvider:
    def discover(media_type: str, params: dict[str, Any], page: int) -> list[Any]:
        raise error

    return FakeProvider(discover)


# -- /recommend ----------------------------------------------------------


def test_recommend_returns_five_cards_with_the_documented_fields() -> None:
    items = [make_item(index, rating=9 - index * 0.1) for index in range(1, 9)]

    with api_for(responding_provider(items)) as client:
        response = client.post("/recommend", json=BODY)

    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {"cards"}
    assert len(payload["cards"]) == 5
    for card in payload["cards"]:
        assert set(card) == CARD_FIELDS
    assert [card["id"] for card in payload["cards"]] == [1, 2, 3, 4, 5]


def test_recommend_sends_the_mood_and_filter_fields_downstream() -> None:
    provider = responding_provider([make_item(index) for index in range(1, 9)])

    with api_for(provider) as client:
        response = client.post(
            "/recommend",
            json={
                "type": "movie",
                "moods": ["happy", "sad"],
                "filters": {"min_rating": 7, "era": "recent", "language": "ko"},
                "seen": ["movie:2"],
            },
        )

    assert response.status_code == 200
    first = provider.discover_calls[0]
    assert first.params["vote_average.gte"] == 7
    assert first.params["primary_release_date.gte"] == "2000-01-01"
    assert first.params["with_original_language"] == "ko"
    assert [card["id"] for card in response.json()["cards"]] == [1, 3, 4, 5, 6]


def test_recommend_returns_two_of_each_type_for_both() -> None:
    movies = [make_item(index, rating=9 - index * 0.1) for index in range(1, 7)]
    shows = [
        make_item(100 + index, media_type="tv", rating=5 - index * 0.1)
        for index in range(1, 5)
    ]

    def discover(media_type: str, params: dict[str, Any], page: int) -> list[Any]:
        if page != 1:
            return []
        return movies if media_type == "movie" else shows

    with api_for(FakeProvider(discover)) as client:
        response = client.post("/recommend", json={**BODY, "type": "both"})

    assert response.status_code == 200
    types = [card["media_type"] for card in response.json()["cards"]]
    assert len(types) == 5
    assert types.count("movie") >= 2
    assert types.count("tv") >= 2


def test_recommend_why_line_is_arabic_by_default() -> None:
    items = [make_item(index, genre_ids=(35,)) for index in range(1, 3)]

    with api_for(responding_provider(items)) as client:
        response = client.post("/recommend", json=BODY)

    assert response.status_code == 200
    assert response.json()["cards"][0]["why"] == (
        "لأنك عايز تحس إنك مبسوط: كوميدي"
    )


def test_recommend_returns_an_empty_list_when_everything_is_seen() -> None:
    items = [make_item(1), make_item(2)]

    with api_for(responding_provider(items)) as client:
        response = client.post(
            "/recommend", json={**BODY, "seen": ["movie:1", "movie:2"]}
        )

    assert response.status_code == 200
    assert response.json() == {"cards": []}


# -- /surprise -----------------------------------------------------------


def test_surprise_returns_exactly_one_card() -> None:
    items = [make_item(index) for index in range(1, 9)]

    with api_for(responding_provider(items)) as client:
        response = client.post("/surprise", json=BODY)

    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {"cards"}
    assert len(payload["cards"]) == 1
    assert payload["cards"][0]["id"] in {item.tmdb_id for item in items}


def test_surprise_never_returns_a_seen_title() -> None:
    items = [make_item(index) for index in range(1, 4)]

    with api_for(responding_provider(items)) as client:
        response = client.post(
            "/surprise", json={**BODY, "seen": ["movie:1", "movie:2"]}
        )

    assert response.status_code == 200
    assert [card["id"] for card in response.json()["cards"]] == [3]


# -- validation ----------------------------------------------------------


def test_unknown_field_is_rejected_with_422() -> None:
    with api_for(responding_provider([make_item(1)])) as client:
        response = client.post("/recommend", json={**BODY, "sort": "vote_average.desc"})

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "sort" in detail[0]["loc"]
    assert all("input" not in error for error in detail)


def test_four_moods_are_rejected_with_422() -> None:
    with api_for(responding_provider([make_item(1)])) as client:
        response = client.post(
            "/recommend",
            json={
                "type": "movie",
                "moods": ["happy", "sad", "bored", "curious"],
            },
        )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert any("moods" in error["loc"] for error in detail)
    assert all("input" not in error for error in detail)


def test_time_filter_is_rejected_for_tv_with_422() -> None:
    with api_for(responding_provider([make_item(1, media_type="tv")])) as client:
        response = client.post(
            "/recommend",
            json={"type": "tv", "moods": ["happy"], "filters": {"time": "short"}},
        )

    assert response.status_code == 422
    assert "only available" in response.json()["detail"][0]["msg"]


# -- provider failures ---------------------------------------------------

ERRORS = [
    (ProviderAuthError("credentials rejected"), 502),
    (ProviderNotFound("no such title"), 404),
    (ProviderRateLimited("slow down"), 503),
    (ProviderTimeout("too slow"), 504),
    (ProviderError("boom"), 502),
]


@pytest.mark.parametrize(("error", "status_code"), ERRORS)
def test_provider_failure_becomes_a_friendly_response(
    error: Exception, status_code: int
) -> None:
    with api_for(failing_provider(error)) as client:
        response = client.post("/recommend", json=BODY)

    assert response.status_code == status_code
    assert response.json() == {"detail": PROVIDER_ERROR_RESPONSES[type(error)][1]}


@pytest.mark.parametrize(("error", "status_code"), ERRORS)
def test_provider_failure_body_leaks_nothing(
    error: Exception, status_code: int
) -> None:
    with api_for(failing_provider(error)) as client:
        response = client.post("/recommend", json=BODY)

    body = response.text
    assert str(error) not in body
    assert type(error).__name__ not in body
    assert "TMDB" not in body
    assert "Traceback" not in body
    assert "test-fake-token" not in body


def test_provider_failure_still_answers_surprise() -> None:
    with api_for(failing_provider(ProviderRateLimited("slow down"))) as client:
        response = client.post("/surprise", json=BODY)

    assert response.status_code == 503
    assert "try again" in response.json()["detail"].lower()


# -- /search -------------------------------------------------------------


def test_search_returns_suggestions_with_the_documented_fields() -> None:
    items = [
        make_item(1, title="Dark", year=2017),
        make_item(2, media_type="tv", title="Dark", year=2017),
    ]
    provider = FakeProvider(search=lambda query, language: items)

    with api_for(provider) as client:
        response = client.get("/search", params={"q": "  dark  "})

    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {"suggestions"}
    assert [row["id"] for row in payload["suggestions"]] == [1, 2]
    assert set(payload["suggestions"][0]) == {
        "id",
        "media_type",
        "title",
        "year",
        "poster_url",
    }
    # The query is trimmed before it reaches the provider.
    assert provider.search_calls == [("dark", "ar")]


@pytest.mark.parametrize("query", ["a", "", "   ", "a" * 101])
def test_search_rejects_a_bad_query_with_422(query: str) -> None:
    with api_for(responding_provider([make_item(1)])) as client:
        response = client.get("/search", params={"q": query})

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "q" in detail[0]["loc"]
    assert all("input" not in error for error in detail)


def test_search_rejects_unknown_query_parameters() -> None:
    with api_for(responding_provider([make_item(1)])) as client:
        response = client.get("/search", params={"q": "dark", "page": "2"})

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail[0]["loc"] == ["query", "page"]
    assert detail[0]["type"] == "extra_forbidden"


def test_search_provider_failure_is_friendly() -> None:
    def search(query: str, language: str) -> list[Any]:
        raise ProviderAuthError("credentials rejected")

    with api_for(FakeProvider(search=search)) as client:
        response = client.get("/search", params={"q": "dark"})

    assert response.status_code == 502
    assert "credentials rejected" not in response.text
    assert "TMDB" not in response.text


# -- /similar ------------------------------------------------------------

SIMILAR_BODY = {"source_id": 550, "source_type": "movie", "type": "movie"}


def similar_provider() -> FakeProvider:
    source = make_source(
        recommendations=[
            make_item(index, genre_ids=(18,), rating=9 - index * 0.1)
            for index in range(1, 9)
        ]
    )
    return FakeProvider(
        lambda media_type, params, page: [], details=source
    )


def test_similar_returns_five_cards() -> None:
    with api_for(similar_provider()) as client:
        response = client.post("/similar", json=SIMILAR_BODY)

    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {"cards"}
    assert len(payload["cards"]) == 5
    for card in payload["cards"]:
        assert set(card) == CARD_FIELDS


def test_similar_surprise_returns_exactly_one_card() -> None:
    with api_for(similar_provider()) as client:
        response = client.post("/similar", json={**SIMILAR_BODY, "surprise": True})

    assert response.status_code == 200
    assert len(response.json()["cards"]) == 1


def test_similar_never_returns_the_source_title() -> None:
    source = make_source(
        recommendations=[make_item(550, genre_ids=(18,), title="Fight Club")]
    )

    with api_for(FakeProvider(lambda media_type, params, page: [], details=source)) as client:
        response = client.post("/similar", json={**SIMILAR_BODY, "surprise": True})

    assert response.status_code == 200
    assert response.json() == {"cards": []}


def test_similar_rejects_a_both_source_type() -> None:
    with api_for(similar_provider()) as client:
        response = client.post(
            "/similar", json={**SIMILAR_BODY, "source_type": "both"}
        )

    assert response.status_code == 422
    assert any(
        "source_type" in error["loc"] for error in response.json()["detail"]
    )


def test_similar_maps_an_unknown_source_to_404() -> None:
    def details(media_type: str, tmdb_id: int, language: str) -> Any:
        raise ProviderNotFound("no such title")

    with api_for(FakeProvider(details=details)) as client:
        response = client.post(
            "/similar", json={**SIMILAR_BODY, "source_id": 999_999_999}
        )

    assert response.status_code == 404
    assert "No matching titles" in response.json()["detail"]
