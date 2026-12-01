"""The token must never reach a URL, a log line, a response or a repr.

This is the security test for the M2 seam: the provider is the only place the
token exists, and it exists only inside the ``Authorization`` header.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from film_el_sahra.providers.tmdb import build_client
from tests.support import (
    FAKE_TOKEN,
    details_payload,
    discover_page,
    genre_payload,
    json_response,
    movie_result,
    recording_handler,
)

MOVIE_PARAMS = {"with_genres": "35"}


def test_token_is_sent_as_a_bearer_header_and_never_in_the_url(
    run_with_provider: Any,
) -> None:
    handler, requests = recording_handler(
        [json_response(discover_page(movie_result()))]
    )

    run_with_provider(
        handler,
        lambda provider: provider.discover("movie", MOVIE_PARAMS, "ar"),
    )

    request = requests[0]
    assert request.headers["Authorization"] == f"Bearer {FAKE_TOKEN}"
    assert FAKE_TOKEN not in str(request.url)
    assert FAKE_TOKEN not in request.url.query.decode()


def test_token_is_absent_from_urls_on_failure_paths(run_with_provider: Any) -> None:
    handler, requests = recording_handler(
        [json_response({}, status_code=500), json_response({}, status_code=401)]
    )

    async def scenario(provider: Any) -> None:
        for _ in range(2):
            try:
                await provider.discover("movie", MOVIE_PARAMS, "ar")
            except Exception:  # noqa: BLE001 - the error type is not the point
                pass

    run_with_provider(handler, scenario)

    assert len(requests) == 2
    for request in requests:
        assert FAKE_TOKEN not in str(request.url)


def test_token_never_appears_in_the_logs(run_with_provider: Any, caplog: Any) -> None:
    handler, _ = recording_handler(
        [json_response({}, status_code=401), json_response({}, status_code=500)]
    )

    async def scenario(provider: Any) -> None:
        for _ in range(2):
            try:
                await provider.discover("movie", MOVIE_PARAMS, "ar")
            except Exception:  # noqa: BLE001
                pass

    with caplog.at_level(logging.DEBUG):
        run_with_provider(handler, scenario)

    assert caplog.text
    assert FAKE_TOKEN not in caplog.text
    # The failure is still visible to an operator, without the credentials.
    assert "rejected" in caplog.text


def test_token_never_appears_in_a_provider_repr(run_with_provider: Any) -> None:
    handler, _ = recording_handler([])

    async def scenario(provider: Any) -> str:
        return repr(provider) + str(provider)

    rendered = run_with_provider(handler, scenario)

    assert FAKE_TOKEN not in rendered


def test_token_never_appears_in_a_client_repr(fake_token: str) -> None:
    async def scenario() -> str:
        transport = httpx.MockTransport(lambda request: json_response({}))
        async with build_client(fake_token, transport=transport) as client:
            return repr(client) + str(client)

    rendered = asyncio.run(scenario())

    assert fake_token not in rendered


def test_successful_payload_does_not_echo_the_token(run_with_provider: Any) -> None:
    handler, _ = recording_handler([json_response(discover_page(movie_result()))])

    items = run_with_provider(
        handler, lambda provider: provider.discover("movie", MOVIE_PARAMS, "ar")
    )

    assert FAKE_TOKEN not in repr(items)
    assert FAKE_TOKEN not in str(items[0].poster_url)


def test_genre_calls_keep_the_token_out_of_the_url(run_with_provider: Any) -> None:
    handler, requests = recording_handler(
        [
            json_response(genre_payload((35, "Comedy"))),
            json_response(genre_payload((35, "Comedy"))),
        ]
    )

    run_with_provider(handler, lambda provider: provider.genre_maps("ar"))

    assert len(requests) == 2
    for request in requests:
        assert FAKE_TOKEN not in str(request.url)


def test_search_and_details_keep_the_token_out_of_the_url(
    run_with_provider: Any,
) -> None:
    handler, requests = recording_handler(
        [
            json_response(discover_page({**movie_result(), "media_type": "movie"})),
            json_response(details_payload(movie_result(550), keywords=[1])),
        ]
    )

    async def scenario(provider: Any) -> None:
        await provider.search("fight")
        await provider.details("movie", 550, "ar")

    run_with_provider(handler, scenario)

    assert len(requests) == 2
    for request in requests:
        assert FAKE_TOKEN not in str(request.url)
        assert request.headers["Authorization"] == f"Bearer {FAKE_TOKEN}"
