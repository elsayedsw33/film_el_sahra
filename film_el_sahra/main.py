"""FastAPI app for Film El-Sahra.

Routes validate once at the boundary (``schemas.py``), then call a service that
talks to TMDB through ``providers/tmdb.py``. Provider failures are turned into
friendly status codes here, following the table in ``ARCHITECTURE.md`` section
6: no stack traces, no raw TMDB bodies and no exception messages reach the
client, and nothing here logs the token.
"""

from __future__ import annotations

import logging
import random
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from film_el_sahra.cache import TTLCache
from film_el_sahra.config import get_settings
from film_el_sahra.moods import get_moods
from film_el_sahra.providers.tmdb import (
    ProviderAuthError,
    ProviderError,
    ProviderNotFound,
    ProviderRateLimited,
    ProviderTimeout,
    TMDBProvider,
    build_client,
)
from film_el_sahra.schemas import (
    CardsResponse,
    MediaType,
    RecommendRequest,
    SearchQuery,
    SimilarRequest,
    Suggestion,
    SuggestionsResponse,
)
from film_el_sahra.services import recommender

logger = logging.getLogger(__name__)

# ARCHITECTURE.md section 6. Ordered from most specific to the base class; the
# lookup walks the exception's MRO, so a new subclass only needs a line here.
PROVIDER_ERROR_RESPONSES: dict[type[ProviderError], tuple[int, str]] = {
    ProviderAuthError: (502, "Service unavailable. Please try again later."),
    ProviderNotFound: (
        404,
        "No matching titles. Check the spelling or try the other language.",
    ),
    ProviderRateLimited: (
        503,
        "Too many requests right now. Please try again in a moment.",
    ),
    ProviderTimeout: (
        504,
        "The recommendation service is taking too long. Please try again.",
    ),
    ProviderError: (502, "Service unavailable. Please try again later."),
}


def provider_error_response(exc: ProviderError) -> JSONResponse:
    """Map a provider failure to a friendly response, never its message."""

    for error_class in type(exc).__mro__:
        if error_class in PROVIDER_ERROR_RESPONSES:
            status_code, detail = PROVIDER_ERROR_RESPONSES[error_class]
            return JSONResponse(status_code=status_code, content={"detail": detail})

    status_code, detail = PROVIDER_ERROR_RESPONSES[ProviderError]
    return JSONResponse(status_code=status_code, content={"detail": detail})


def invalid_input_response(exc: RequestValidationError) -> JSONResponse:
    """422 with field names only, dropping the echoed input and context."""

    detail = [
        {
            "loc": [
                part for part in error.get("loc", ()) if isinstance(part, (str, int))
            ],
            "msg": str(error.get("msg", "Invalid value.")),
            "type": str(error.get("type", "value_error")),
        }
        for error in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": detail})


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Load configuration and build the one shared TMDB client."""

    settings = get_settings()
    app.state.settings = settings
    app.state.moods = get_moods()
    app.state.cache = TTLCache()

    client = build_client(settings.tmdb_read_access_token.get_secret_value())
    provider = TMDBProvider(client=client, cache=app.state.cache)
    app.state.provider = provider

    try:
        yield
    finally:
        await provider.aclose()


app = FastAPI(title="Film El-Sahra", version="0.2.0", lifespan=lifespan)


def get_provider(request: Request) -> TMDBProvider:
    """Dependency returning the shared provider; tests override this."""

    provider = getattr(request.app.state, "provider", None)
    if not isinstance(provider, TMDBProvider):
        raise ProviderError("The TMDB provider is not initialised.")
    return provider


def search_query(request: Request) -> SearchQuery:
    """Validate ``GET /search``: ``q`` is the only query parameter allowed.

    FastAPI would silently ignore extra query parameters, so they are rejected
    here, and a Pydantic failure is re-raised as ``RequestValidationError`` so
    the one 422 handler formats every validation error the same way.
    """

    params = request.query_params
    errors: list[dict[str, Any]] = [
        {
            "loc": ("query", name),
            "msg": "Extra inputs are not permitted",
            "type": "extra_forbidden",
        }
        for name in sorted(set(params) - {"q"})
    ]

    query: SearchQuery | None = None
    try:
        query = SearchQuery.model_validate({"q": params.get("q", "")})
    except ValidationError as exc:
        errors.extend(
            {
                **error,
                "loc": ("query", *error.get("loc", ())),
            }
            for error in exc.errors()
        )

    if errors or query is None:
        raise RequestValidationError(errors)
    return query


@app.exception_handler(RequestValidationError)
async def _handle_invalid_input(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    return invalid_input_response(exc)


@app.exception_handler(ProviderError)
async def _handle_provider_error(request: Request, exc: ProviderError) -> JSONResponse:
    # Path only: the query string is user text and does not belong in a log.
    logger.warning(
        "TMDB failure %s on %s",
        type(exc).__name__,
        request.url.path,
    )
    return provider_error_response(exc)


@app.get("/health")
async def health() -> dict[str, str]:
    """Liveness check for monitoring. Never calls TMDB or reads the token."""

    return {"status": "ok"}


@app.post("/recommend")
async def recommend(
    body: RecommendRequest,
    http_request: Request,
    provider: Annotated[TMDBProvider, Depends(get_provider)],
) -> CardsResponse:
    """Five cards for the chosen moods and filters."""

    cards = await recommender.recommend(
        provider, http_request.app.state.moods, body
    )
    return CardsResponse(cards=cards)


@app.post("/surprise")
async def surprise(
    body: RecommendRequest,
    http_request: Request,
    provider: Annotated[TMDBProvider, Depends(get_provider)],
) -> CardsResponse:
    """One random card from the same ranked pool as ``/recommend``."""

    cards = await recommender.recommend(
        provider,
        http_request.app.state.moods,
        body,
        rng=random.SystemRandom(),
    )
    return CardsResponse(cards=cards)


@app.get("/search")
async def search(
    query: Annotated[SearchQuery, Depends(search_query)],
    provider: Annotated[TMDBProvider, Depends(get_provider)],
) -> SuggestionsResponse:
    """Autocomplete suggestions for same-vibe mode, at most 8."""

    items = await provider.search(query.q)
    return SuggestionsResponse(
        suggestions=[
            Suggestion(
                id=item.tmdb_id,
                media_type=MediaType(item.media_type),
                title=item.title or item.original_title,
                year=item.year,
                poster_url=item.poster_url,
            )
            for item in items
        ]
    )


@app.post("/similar")
async def similar(
    body: SimilarRequest,
    provider: Annotated[TMDBProvider, Depends(get_provider)],
) -> CardsResponse:
    """Five same-vibe cards, or one when ``surprise`` is set."""

    cards = await recommender.similar(
        provider,
        body,
        rng=random.SystemRandom() if body.surprise else None,
    )
    return CardsResponse(cards=cards)
