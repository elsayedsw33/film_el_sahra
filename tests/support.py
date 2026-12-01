"""Test support: payload builders and a recording transport.

Nothing here touches the network. Payloads mirror the shapes documented for
``discover/movie``, ``discover/tv``, ``genre/*/list`` and the movie/TV details
endpoints, so the provider can be tested without TMDB.
"""

from __future__ import annotations

from typing import Any

import httpx

FAKE_TOKEN = "test-fake-token-not-a-real-secret-0123456789"


def movie_result(
    tmdb_id: int = 550,
    *,
    title: str = "Fight Club",
    original_title: str | None = None,
    overview: str = "An insomniac office worker looks for a way out.",
    release_date: str | None = "1999-10-15",
    vote_average: float = 8.4,
    vote_count: int = 26000,
    genre_ids: list[int] | None = None,
    poster_path: str | None = "/poster-movie.jpg",
    original_language: str = "en",
    popularity: float = 60.5,
    adult: bool = False,
) -> dict[str, Any]:
    return {
        "adult": adult,
        "backdrop_path": "/backdrop-movie.jpg",
        "genre_ids": [18, 53] if genre_ids is None else genre_ids,
        "id": tmdb_id,
        "original_language": original_language,
        "original_title": title if original_title is None else original_title,
        "overview": overview,
        "popularity": popularity,
        "poster_path": poster_path,
        "release_date": release_date,
        "title": title,
        "video": False,
        "vote_average": vote_average,
        "vote_count": vote_count,
    }


def tv_result(
    tmdb_id: int = 1399,
    *,
    name: str = "Game of Thrones",
    original_name: str | None = None,
    overview: str = "Seven noble families fight for control of Westeros.",
    first_air_date: str | None = "2011-04-17",
    vote_average: float = 8.4,
    vote_count: int = 21000,
    genre_ids: list[int] | None = None,
    poster_path: str | None = "/poster-tv.jpg",
    original_language: str = "en",
    popularity: float = 340.0,
    adult: bool = False,
) -> dict[str, Any]:
    return {
        "adult": adult,
        "backdrop_path": "/backdrop-tv.jpg",
        "first_air_date": first_air_date,
        "genre_ids": [18, 10765] if genre_ids is None else genre_ids,
        "id": tmdb_id,
        "name": name,
        "origin_country": ["US"],
        "original_language": original_language,
        "original_name": name if original_name is None else original_name,
        "overview": overview,
        "popularity": popularity,
        "poster_path": poster_path,
        "vote_average": vote_average,
        "vote_count": vote_count,
    }


def discover_page(
    *results: dict[str, Any],
    page: int = 1,
    total_pages: int = 1,
) -> dict[str, Any]:
    return {
        "page": page,
        "results": list(results),
        "total_pages": total_pages,
        "total_results": len(results),
    }


def genre_payload(*pairs: tuple[int, str]) -> dict[str, Any]:
    return {"genres": [{"id": genre_id, "name": name} for genre_id, name in pairs]}


def person_result(tmdb_id: int = 287, *, name: str = "Brad Pitt") -> dict[str, Any]:
    """A ``search/multi`` person entry, which the provider must drop."""

    return {
        "adult": False,
        "id": tmdb_id,
        "media_type": "person",
        "name": name,
        "popularity": 90.0,
        "profile_path": "/profile.jpg",
    }


def details_payload(
    result: dict[str, Any],
    *,
    genres: list[int] | None = None,
    keywords: list[int] | None = None,
    recommendations: list[dict[str, Any]] | None = None,
    keyword_shape: str = "keywords",
) -> dict[str, Any]:
    """A movie/TV details payload with the appended blocks.

    Movie keyword payloads nest under ``keywords.keywords``; TV uses
    ``keywords.results``. ``keyword_shape`` picks which one is built.
    """

    payload = dict(result)
    payload["genres"] = [
        {"id": genre_id, "name": f"Genre {genre_id}"}
        for genre_id in (genres or [])
    ]

    keyword_list = [
        {"id": keyword_id, "name": f"Keyword {keyword_id}"}
        for keyword_id in (keywords or [])
    ]
    if keyword_shape == "keywords":
        payload["keywords"] = {"keywords": keyword_list}
    else:
        payload["keywords"] = {"results": keyword_list}

    recs = list(recommendations or [])
    payload["recommendations"] = {
        "page": 1,
        "results": recs,
        "total_pages": 1,
        "total_results": len(recs),
    }
    return payload


def json_response(payload: Any, status_code: int = 200) -> httpx.Response:
    return httpx.Response(status_code=status_code, json=payload)


def recording_handler(
    responses: list[httpx.Response | BaseException],
) -> tuple[Any, list[httpx.Request]]:
    """A MockTransport handler that replays responses and records requests."""

    remaining = list(responses)
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if not remaining:
            raise AssertionError(f"unexpected TMDB request: {request.url.path}")
        outcome = remaining.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    return handler, requests
