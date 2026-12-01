"""Tests for the TMDB provider: normalisation, caching, retries, errors.

Every test runs against ``httpx.MockTransport``. No test opens a socket.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from film_el_sahra.providers.tmdb import (
    GenreMaps,
    ProviderAuthError,
    ProviderError,
    ProviderNotFound,
    ProviderRateLimited,
    ProviderTimeout,
    build_client,
)
from tests.support import (
    FAKE_TOKEN,
    details_payload,
    discover_page,
    genre_payload,
    json_response,
    movie_result,
    person_result,
    recording_handler,
    tv_result,
)

MOVIE_PARAMS = {"with_genres": "35|10751", "sort_by": "popularity.desc"}


# -- normalisation -------------------------------------------------------


def test_discover_returns_normalised_movie_items(run_with_provider: Any) -> None:
    handler, requests = recording_handler(
        [json_response(discover_page(movie_result()))]
    )

    items = run_with_provider(
        handler,
        lambda provider: provider.discover("movie", MOVIE_PARAMS, "ar"),
    )

    assert len(items) == 1
    item = items[0]
    assert item.tmdb_id == 550
    assert item.media_type == "movie"
    assert item.title == "Fight Club"
    assert item.year == 1999
    assert item.rating == 8.4
    assert item.vote_count == 26000
    assert item.genre_ids == (18, 53)
    assert item.key == "movie:550"
    assert item.poster_url == "https://image.tmdb.org/t/p/w500/poster-movie.jpg"


def test_discover_sends_the_required_parameters(run_with_provider: Any) -> None:
    handler, requests = recording_handler(
        [json_response(discover_page(movie_result()))]
    )

    run_with_provider(
        handler,
        lambda provider: provider.discover("movie", MOVIE_PARAMS, "ar", page=2),
    )

    url = requests[0].url
    assert url.path == "/3/discover/movie"
    assert url.params["include_adult"] == "false"
    assert url.params["with_genres"] == "35|10751"
    assert url.params["sort_by"] == "popularity.desc"
    assert url.params["language"] == "ar"
    assert url.params["page"] == "2"
    assert requests[0].headers["Authorization"] == f"Bearer {FAKE_TOKEN}"
    assert FAKE_TOKEN not in str(url)


def test_discover_reads_tv_fields(run_with_provider: Any) -> None:
    handler, requests = recording_handler(
        [json_response(discover_page(tv_result()))]
    )

    items = run_with_provider(
        handler,
        lambda provider: provider.discover("tv", {"with_genres": "18"}, "ar"),
    )

    assert items[0].media_type == "tv"
    assert items[0].title == "Game of Thrones"
    assert items[0].year == 2011
    assert items[0].key == "tv:1399"
    assert requests[0].url.params["include_adult"] == "false"


def test_empty_results_return_an_empty_list(run_with_provider: Any) -> None:
    handler, _ = recording_handler([json_response(discover_page())])

    items = run_with_provider(
        handler, lambda provider: provider.discover("movie", MOVIE_PARAMS)
    )

    assert items == []


def test_adult_results_are_dropped(run_with_provider: Any) -> None:
    payload = discover_page(
        movie_result(1, title="Family film"),
        movie_result(2, title="Adult film", adult=True),
    )
    handler, _ = recording_handler([json_response(payload)])

    items = run_with_provider(
        handler, lambda provider: provider.discover("movie", MOVIE_PARAMS)
    )

    assert [item.tmdb_id for item in items] == [1]


def test_unusable_result_is_dropped(run_with_provider: Any) -> None:
    payload = discover_page(
        movie_result(0),
        {"id": "not-a-number"},
        "not-an-object",
        movie_result(7),
    )
    handler, _ = recording_handler([json_response(payload)])

    items = run_with_provider(
        handler, lambda provider: provider.discover("movie", MOVIE_PARAMS)
    )

    assert [item.tmdb_id for item in items] == [7]


def test_missing_poster_has_no_url(run_with_provider: Any) -> None:
    payload = discover_page(movie_result(poster_path=None))
    handler, _ = recording_handler([json_response(payload)])

    items = run_with_provider(
        handler, lambda provider: provider.discover("movie", MOVIE_PARAMS)
    )

    assert items[0].poster_path is None
    assert items[0].poster_url is None


@pytest.mark.parametrize(
    "poster_path", ["/abc123.jpg", "/abc_123.png", "/abc-123.webp"]
)
def test_valid_poster_path_formats_are_preserved(
    run_with_provider: Any, poster_path: str
) -> None:
    handler, _ = recording_handler(
        [json_response(discover_page(movie_result(poster_path=poster_path)))]
    )

    items = run_with_provider(
        handler, lambda provider: provider.discover("movie", MOVIE_PARAMS)
    )

    assert items[0].poster_path == poster_path


@pytest.mark.parametrize(
    "poster_path",
    [
        "abc123.jpg",
        "/../abc123.jpg",
        "https://evil.example/a.jpg",
        "/abc123.svg",
        "/a/b.jpg",
    ],
)
def test_invalid_poster_path_becomes_null(
    run_with_provider: Any, poster_path: str
) -> None:
    handler, _ = recording_handler(
        [json_response(discover_page(movie_result(poster_path=poster_path)))]
    )

    items = run_with_provider(
        handler, lambda provider: provider.discover("movie", MOVIE_PARAMS)
    )

    assert items[0].poster_path is None
    assert items[0].poster_url is None


def test_missing_dates_and_overview_become_empty_values(
    run_with_provider: Any,
) -> None:
    payload = discover_page(
        movie_result(release_date=None, overview="", vote_average=None)
    )
    handler, _ = recording_handler([json_response(payload)])

    items = run_with_provider(
        handler, lambda provider: provider.discover("movie", MOVIE_PARAMS)
    )

    assert items[0].year is None
    assert items[0].overview == ""
    assert items[0].rating == 0.0


def test_payload_without_a_results_list_raises(run_with_provider: Any) -> None:
    handler, _ = recording_handler([json_response({"results": "nope"})])

    with pytest.raises(ProviderError):
        run_with_provider(
            handler, lambda provider: provider.discover("movie", MOVIE_PARAMS)
        )


@pytest.mark.parametrize(
    ("media_type", "page"),
    [("anime", 1), ("movie", 0)],
)
def test_invalid_arguments_are_rejected_before_a_request(
    run_with_provider: Any, media_type: str, page: int
) -> None:
    handler, requests = recording_handler([])

    with pytest.raises(ValueError):
        run_with_provider(
            handler,
            lambda provider: provider.discover(media_type, {}, page=page),
        )

    assert requests == []


def test_blank_token_is_rejected() -> None:
    with pytest.raises(ValueError):
        build_client("   ")


# -- caching -------------------------------------------------------------


def test_second_identical_call_is_served_from_the_cache(
    run_with_provider: Any,
) -> None:
    handler, requests = recording_handler(
        [json_response(discover_page(movie_result()))]
    )

    async def scenario(provider: Any) -> int:
        await provider.discover("movie", MOVIE_PARAMS, "ar")
        await provider.discover("movie", MOVIE_PARAMS, "ar")
        return len(requests)

    assert run_with_provider(handler, scenario) == 1


def test_different_languages_are_cached_separately(run_with_provider: Any) -> None:
    handler, requests = recording_handler(
        [
            json_response(discover_page(movie_result(title="فيلم"))),
            json_response(discover_page(movie_result(title="Fight Club"))),
        ]
    )

    async def scenario(provider: Any) -> list[str]:
        arabic = await provider.discover("movie", MOVIE_PARAMS, "ar")
        english = await provider.discover("movie", MOVIE_PARAMS, "en")
        return [arabic[0].title, english[0].title]

    assert run_with_provider(handler, scenario) == ["فيلم", "Fight Club"]
    assert len(requests) == 2


def test_different_pages_are_cached_separately(run_with_provider: Any) -> None:
    handler, requests = recording_handler(
        [
            json_response(discover_page(movie_result(1))),
            json_response(discover_page(movie_result(2), page=2)),
        ]
    )

    async def scenario(provider: Any) -> list[int]:
        first = await provider.discover("movie", MOVIE_PARAMS, "ar", page=1)
        second = await provider.discover("movie", MOVIE_PARAMS, "ar", page=2)
        return [first[0].tmdb_id, second[0].tmdb_id]

    assert run_with_provider(handler, scenario) == [1, 2]
    assert len(requests) == 2


# -- error mapping -------------------------------------------------------


@pytest.mark.parametrize("status", [401, 403])
def test_credentials_failure_maps_to_provider_auth_error(
    run_with_provider: Any, status: int
) -> None:
    handler, _ = recording_handler([json_response({}, status_code=status)])

    with pytest.raises(ProviderAuthError):
        run_with_provider(
            handler, lambda provider: provider.discover("movie", MOVIE_PARAMS)
        )


def test_not_found_maps_to_provider_not_found(run_with_provider: Any) -> None:
    handler, _ = recording_handler([json_response({}, status_code=404)])

    with pytest.raises(ProviderNotFound):
        run_with_provider(
            handler, lambda provider: provider.discover("movie", MOVIE_PARAMS)
        )


def test_rate_limit_retries_once_then_reports_the_limit(
    run_with_provider: Any,
) -> None:
    handler, requests = recording_handler(
        [
            json_response({}, status_code=429),
            json_response({}, status_code=429),
        ]
    )

    with pytest.raises(ProviderRateLimited):
        run_with_provider(
            handler, lambda provider: provider.discover("movie", MOVIE_PARAMS)
        )

    assert len(requests) == 2


def test_unavailable_retries_once_then_succeeds(run_with_provider: Any) -> None:
    handler, requests = recording_handler(
        [
            json_response({}, status_code=503),
            json_response(discover_page(movie_result())),
        ]
    )

    items = run_with_provider(
        handler, lambda provider: provider.discover("movie", MOVIE_PARAMS)
    )

    assert len(items) == 1
    assert len(requests) == 2


def test_server_error_is_not_retried(run_with_provider: Any) -> None:
    handler, requests = recording_handler([json_response({}, status_code=500)])

    with pytest.raises(ProviderError) as excinfo:
        run_with_provider(
            handler, lambda provider: provider.discover("movie", MOVIE_PARAMS)
        )

    assert not isinstance(excinfo.value, ProviderRateLimited)
    assert len(requests) == 1


def test_client_error_is_not_retried(run_with_provider: Any) -> None:
    handler, requests = recording_handler([json_response({}, status_code=400)])

    with pytest.raises(ProviderError):
        run_with_provider(
            handler, lambda provider: provider.discover("movie", MOVIE_PARAMS)
        )

    assert len(requests) == 1


def test_timeout_maps_to_provider_timeout(run_with_provider: Any) -> None:
    handler, _ = recording_handler([httpx.ReadTimeout("too slow")])

    with pytest.raises(ProviderTimeout):
        run_with_provider(
            handler, lambda provider: provider.discover("movie", MOVIE_PARAMS)
        )


def test_connection_failure_maps_to_provider_timeout(
    run_with_provider: Any,
) -> None:
    handler, _ = recording_handler([httpx.ConnectError("no route")])

    with pytest.raises(ProviderTimeout):
        run_with_provider(
            handler, lambda provider: provider.discover("movie", MOVIE_PARAMS)
        )


def test_unreadable_json_maps_to_provider_error(run_with_provider: Any) -> None:
    handler, _ = recording_handler([httpx.Response(200, text="<html>nope</html>")])

    with pytest.raises(ProviderError):
        run_with_provider(
            handler, lambda provider: provider.discover("movie", MOVIE_PARAMS)
        )


# -- English fallback ----------------------------------------------------


def test_empty_arabic_text_is_filled_from_english(run_with_provider: Any) -> None:
    handler, requests = recording_handler(
        [
            json_response(
                discover_page(
                    movie_result(title="", original_title="", overview="")
                )
            ),
            json_response(
                {
                    "id": 550,
                    "title": "Fight Club",
                    "overview": "An insomniac office worker.",
                }
            ),
        ]
    )

    async def scenario(provider: Any) -> Any:
        items = await provider.discover("movie", MOVIE_PARAMS, "ar")
        return (await provider.with_english_text(items, "ar"))[0]

    item = run_with_provider(handler, scenario)

    assert item.title == "Fight Club"
    assert item.original_title == "Fight Club"
    assert item.overview == "An insomniac office worker."
    assert requests[1].url.path == "/3/movie/550"
    assert requests[1].url.params["language"] == "en"


def test_complete_translation_makes_no_extra_call(run_with_provider: Any) -> None:
    handler, requests = recording_handler(
        [json_response(discover_page(movie_result()))]
    )

    async def scenario(provider: Any) -> list[Any]:
        items = await provider.discover("movie", MOVIE_PARAMS, "ar")
        return await provider.with_english_text(items, "ar")

    assert len(run_with_provider(handler, scenario)) == 1
    assert len(requests) == 1


def test_fallback_is_capped(run_with_provider: Any) -> None:
    payload = discover_page(
        *(movie_result(index, overview="") for index in range(1, 7))
    )
    handler, requests = recording_handler(
        [
            json_response(payload),
            *(json_response({"id": index, "title": "T", "overview": "O"}) for index in range(1, 7)),
        ]
    )

    async def scenario(provider: Any) -> list[Any]:
        items = await provider.discover("movie", MOVIE_PARAMS, "ar")
        return await provider.with_english_text(items, "ar", limit=2)

    items = run_with_provider(handler, scenario)

    assert len(requests) == 3
    assert items[0].overview == "O"
    assert items[2].overview == ""


def test_fallback_failure_keeps_the_original_text(run_with_provider: Any) -> None:
    handler, _ = recording_handler(
        [
            json_response(discover_page(movie_result(title="", overview=""))),
            json_response({}, status_code=500),
        ]
    )

    async def scenario(provider: Any) -> Any:
        items = await provider.discover("movie", MOVIE_PARAMS, "ar")
        return (await provider.with_english_text(items, "ar"))[0]

    item = run_with_provider(handler, scenario)

    assert item.title == ""
    assert item.overview == ""


def test_english_language_skips_the_fallback(run_with_provider: Any) -> None:
    handler, requests = recording_handler(
        [json_response(discover_page(movie_result(overview="")))]
    )

    async def scenario(provider: Any) -> list[Any]:
        items = await provider.discover("movie", MOVIE_PARAMS, "en")
        return await provider.with_english_text(items, "en")

    run_with_provider(handler, scenario)

    assert len(requests) == 1


def test_fallback_lookup_is_cached(run_with_provider: Any) -> None:
    handler, requests = recording_handler(
        [
            json_response(discover_page(movie_result(overview=""))),
            json_response({"id": 550, "title": "Fight Club", "overview": "O"}),
        ]
    )

    async def scenario(provider: Any) -> None:
        items = await provider.discover("movie", MOVIE_PARAMS, "ar")
        await provider.with_english_text(items, "ar")
        await provider.with_english_text(items, "ar")

    run_with_provider(handler, scenario)

    assert len(requests) == 2


# -- search --------------------------------------------------------------

SEARCH_RESULTS = [
    {**movie_result(550), "media_type": "movie"},
    person_result(),
    {**tv_result(1399), "media_type": "tv"},
]


def test_search_returns_movies_and_shows_and_drops_people(
    run_with_provider: Any,
) -> None:
    handler, requests = recording_handler(
        [json_response(discover_page(*SEARCH_RESULTS))]
    )

    items = run_with_provider(
        handler, lambda provider: provider.search("fight")
    )

    assert [item.key for item in items] == ["movie:550", "tv:1399"]
    assert items[0].title == "Fight Club"
    assert items[1].title == "Game of Thrones"
    assert len(requests) == 1


def test_search_caps_the_suggestions(run_with_provider: Any) -> None:
    results = [
        {**movie_result(index), "media_type": "movie"}
        for index in range(1, 13)
    ]
    handler, _ = recording_handler([json_response(discover_page(*results))])

    items = run_with_provider(handler, lambda provider: provider.search("dark"))

    assert len(items) == 8
    assert [item.tmdb_id for item in items] == list(range(1, 9))


def test_search_sends_the_expected_parameters(run_with_provider: Any) -> None:
    handler, requests = recording_handler(
        [json_response(discover_page(*SEARCH_RESULTS))]
    )

    run_with_provider(handler, lambda provider: provider.search("  fight  "))

    url = requests[0].url
    assert url.path == "/3/search/multi"
    assert url.params["query"] == "fight"
    assert url.params["include_adult"] == "false"
    assert url.params["language"] == "ar"
    assert FAKE_TOKEN not in str(url)


def test_search_without_a_results_list_raises(run_with_provider: Any) -> None:
    handler, _ = recording_handler([json_response({"results": "nope"})])

    with pytest.raises(ProviderError):
        run_with_provider(handler, lambda provider: provider.search("fight"))


def test_search_is_cached(run_with_provider: Any) -> None:
    handler, requests = recording_handler(
        [json_response(discover_page(*SEARCH_RESULTS))]
    )

    async def scenario(provider: Any) -> int:
        first = await provider.search("fight")
        second = await provider.search("fight")
        return len(first) + len(second)

    assert run_with_provider(handler, scenario) == 4
    assert len(requests) == 1


def test_short_search_query_is_rejected_before_a_request(
    run_with_provider: Any,
) -> None:
    handler, requests = recording_handler([])

    with pytest.raises(ValueError):
        run_with_provider(handler, lambda provider: provider.search("a"))

    assert requests == []


# -- details (same-vibe source) -----------------------------------------


def test_details_parses_movie_keywords_and_recommendations(
    run_with_provider: Any,
) -> None:
    payload = details_payload(
        movie_result(550),
        genres=[18, 53],
        keywords=[825, 1463],
        recommendations=[movie_result(13), movie_result(680)],
    )
    handler, requests = recording_handler([json_response(payload)])

    source = run_with_provider(
        handler, lambda provider: provider.details("movie", 550, "ar")
    )

    assert source.item.tmdb_id == 550
    assert source.item.title == "Fight Club"
    assert source.item.year == 1999
    assert source.genre_ids == (18, 53)
    assert source.keyword_ids == (825, 1463)
    assert [item.tmdb_id for item in source.recommendations] == [13, 680]
    assert requests[0].url.path == "/3/movie/550"
    assert requests[0].url.params["append_to_response"] == "keywords,recommendations"
    assert requests[0].url.params["language"] == "ar"


def test_details_reads_tv_keywords_from_the_results_key(
    run_with_provider: Any,
) -> None:
    payload = details_payload(
        tv_result(1399),
        genres=[18, 10765],
        keywords=[1234],
        keyword_shape="results",
    )
    handler, requests = recording_handler([json_response(payload)])

    source = run_with_provider(
        handler, lambda provider: provider.details("tv", 1399, "ar")
    )

    assert source.genre_ids == (18, 10765)
    assert source.keyword_ids == (1234,)
    assert requests[0].url.path == "/3/tv/1399"


def test_details_without_a_recommendations_block_returns_none(
    run_with_provider: Any,
) -> None:
    payload = details_payload(movie_result(550), genres=[18])
    payload.pop("recommendations")
    handler, _ = recording_handler([json_response(payload)])

    source = run_with_provider(
        handler, lambda provider: provider.details("movie", 550)
    )

    assert source.recommendations == ()


def test_details_with_an_unusable_id_raise_not_found(
    run_with_provider: Any,
) -> None:
    handler, _ = recording_handler([json_response({"id": 0, "title": "Broken"})])

    with pytest.raises(ProviderNotFound):
        run_with_provider(handler, lambda provider: provider.details("movie", 1))


def test_details_are_cached(run_with_provider: Any) -> None:
    handler, requests = recording_handler(
        [json_response(details_payload(movie_result(550), genres=[18]))]
    )

    async def scenario(provider: Any) -> list[int]:
        first = await provider.details("movie", 550)
        second = await provider.details("movie", 550)
        return [first.item.tmdb_id, second.item.tmdb_id]

    assert run_with_provider(handler, scenario) == [550, 550]
    assert len(requests) == 1


def test_details_rejects_bad_arguments_before_a_request(
    run_with_provider: Any,
) -> None:
    handler, requests = recording_handler([])

    with pytest.raises(ValueError):
        run_with_provider(handler, lambda provider: provider.details("anime", 550))
    with pytest.raises(ValueError):
        run_with_provider(handler, lambda provider: provider.details("movie", 0))

    assert requests == []


# -- genre maps ----------------------------------------------------------

def test_genre_maps_cover_movies_and_tv(run_with_provider: Any) -> None:
    handler, requests = recording_handler(
        [
            json_response(genre_payload((35, "كوميدي"), (28, "أكشن"))),
            json_response(genre_payload((35, "كوميدي"), (10765, "خيال علمي"))),
        ]
    )

    maps = run_with_provider(
        handler, lambda provider: provider.genre_maps("ar")
    )

    assert isinstance(maps, GenreMaps)
    assert maps.movie[35] == "كوميدي"
    assert maps.movie[28] == "أكشن"
    assert maps.tv[10765] == "خيال علمي"
    assert maps.for_type("movie") is maps.movie
    assert maps.for_type("tv") is maps.tv
    assert {request.url.path for request in requests} == {
        "/3/genre/movie/list",
        "/3/genre/tv/list",
    }
    assert requests[0].url.params["language"] == "ar"


def test_genre_maps_are_cached_per_language(run_with_provider: Any) -> None:
    handler, requests = recording_handler(
        [
            json_response(genre_payload((35, "كوميدي"))),
            json_response(genre_payload((35, "كوميدي"))),
            json_response(genre_payload((35, "Comedy"))),
            json_response(genre_payload((35, "Comedy"))),
        ]
    )

    async def scenario(provider: Any) -> list[str]:
        arabic = await provider.genre_maps("ar")
        english = await provider.genre_maps("en")
        await provider.genre_maps("ar")
        return [arabic.movie[35], english.movie[35]]

    assert run_with_provider(handler, scenario) == ["كوميدي", "Comedy"]
    assert len(requests) == 4


def test_genre_payload_without_a_genres_list_raises(run_with_provider: Any) -> None:
    handler, _ = recording_handler(
        [json_response({"genres": "nope"}), json_response(genre_payload())]
    )

    with pytest.raises(ProviderError):
        run_with_provider(handler, lambda provider: provider.genre_maps("ar"))
