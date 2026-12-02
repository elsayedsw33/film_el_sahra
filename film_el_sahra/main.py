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
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from film_el_sahra.cache import TTLCache
from film_el_sahra.config import REQUEST_BODY_MAX_BYTES, get_settings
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
from film_el_sahra.rate_limit import (
    SlidingWindowRateLimiter,
    client_ip,
    rate_limit_bucket,
)
from film_el_sahra.schemas import (
    ActorSuggestion,
    ActorSuggestionsResponse,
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
REQUEST_BODY_TOO_LARGE_DETAIL = "Request body is too large. Maximum size is 16 KB."


class RequestBodyTooLarge(Exception):
    """Raised while receiving a POST body that exceeds the configured limit."""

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
    if not isinstance(
        getattr(app.state, "rate_limiter", None), SlidingWindowRateLimiter
    ):
        app.state.rate_limiter = SlidingWindowRateLimiter()

    client = build_client(settings.tmdb_read_access_token.get_secret_value())
    provider = TMDBProvider(client=client, cache=app.state.cache)
    app.state.provider = provider

    try:
        yield
    finally:
        await provider.aclose()


STATIC_DIR = Path(__file__).resolve().parent / "static"

CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self' https://image.tmdb.org https://www.themoviedb.org data:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'"
)

_ENABLE_DOCS = get_settings().enable_docs

app = FastAPI(
    title="Film El-Sahra",
    version="0.3.0",
    lifespan=lifespan,
    docs_url="/docs" if _ENABLE_DOCS else None,
    redoc_url="/redoc" if _ENABLE_DOCS else None,
    openapi_url="/openapi.json" if _ENABLE_DOCS else None,
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def get_rate_limiter(request: Request) -> SlidingWindowRateLimiter:
    """Return the shared rate limiter, creating one lazily if needed."""

    limiter = getattr(request.app.state, "rate_limiter", None)
    if not isinstance(limiter, SlidingWindowRateLimiter):
        limiter = SlidingWindowRateLimiter()
        request.app.state.rate_limiter = limiter
    return limiter


def _apply_security_headers(response: Response, path: str) -> None:
    response.headers["Content-Security-Policy"] = CSP_POLICY
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    if path.startswith("/static/"):
        response.headers.setdefault("Cache-Control", "public, max-age=3600")
    elif path == "/":
        response.headers["Cache-Control"] = "no-cache"
    else:
        response.headers["Cache-Control"] = "no-store"


@app.middleware("http")
async def security_and_rate_limit_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Enforce per-IP rate limits before validation, and add security headers."""

    path = request.url.path
    bucket_info = rate_limit_bucket(request.method, path)
    if bucket_info is not None:
        bucket, limit = bucket_info
        result = get_rate_limiter(request).check(client_ip(request), bucket, limit)
        if not result.allowed:
            response = JSONResponse(
                status_code=429,
                content={"detail": "Too many tries, please wait a moment."},
                headers={"Retry-After": str(result.retry_after)},
            )
            _apply_security_headers(response, path)
            return response

    if request.method == "POST":
        receive = request.receive
        received_bytes = 0

        async def receive_with_body_limit() -> Any:
            nonlocal received_bytes
            message = await receive()
            if message["type"] == "http.request":
                received_bytes += len(message.get("body", b""))
                if received_bytes > REQUEST_BODY_MAX_BYTES:
                    raise RequestBodyTooLarge
            return message

        request._receive = receive_with_body_limit

    try:
        response = await call_next(request)
    except RequestBodyTooLarge:
        response = JSONResponse(
            status_code=413,
            content={"detail": REQUEST_BODY_TOO_LARGE_DETAIL},
        )
    _apply_security_headers(response, path)
    return response


def get_provider(request: Request) -> TMDBProvider:
    """Dependency returning the shared provider; tests override this."""

    provider = getattr(request.app.state, "provider", None)
    if not isinstance(provider, TMDBProvider):
        raise ProviderError("The TMDB provider is not initialised.")
    return provider


def search_query(request: Request) -> SearchQuery:
    """Validate ``GET /search``: ``q`` and optional ``lang`` only.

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
        for name in sorted(set(params) - {"q", "lang"})
    ]

    raw_query: dict[str, Any] = {"q": params.get("q", "")}
    if "lang" in params:
        raw_query["lang"] = params.get("lang")

    query: SearchQuery | None = None
    try:
        query = SearchQuery.model_validate(raw_query)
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


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    """Serve the single-page web app."""

    return FileResponse(STATIC_DIR / "index.html")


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
        provider,
        http_request.app.state.moods,
        body,
        language=body.ui_language,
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
        language=body.ui_language,
        rng=random.SystemRandom(),
    )
    return CardsResponse(cards=cards)


@app.get("/search")
async def search(
    query: Annotated[SearchQuery, Depends(search_query)],
    provider: Annotated[TMDBProvider, Depends(get_provider)],
) -> SuggestionsResponse:
    """Autocomplete suggestions for same-vibe mode, at most 8."""

    items = await provider.search(query.q, language=query.lang)
    items = await provider.with_original_presentation(items)
    return SuggestionsResponse(
        suggestions=[
            Suggestion(
                id=item.tmdb_id,
                media_type=MediaType(item.media_type),
                title=item.original_title or item.title,
                year=item.year,
                poster_url=item.poster_url,
            )
            for item in items
        ]
    )


@app.get("/search/actors")
async def search_actors(
    query: Annotated[SearchQuery, Depends(search_query)],
    provider: Annotated[TMDBProvider, Depends(get_provider)],
) -> ActorSuggestionsResponse:
    """Autocomplete acting talent for actor-led recommendations."""

    people = await provider.search_people(query.q, language=query.lang)
    return ActorSuggestionsResponse(
        actors=[
            ActorSuggestion(
                id=person.tmdb_id,
                name=person.name,
                profile_url=person.profile_url,
            )
            for person in people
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
        language=body.ui_language,
        rng=random.SystemRandom() if body.surprise else None,
    )
    return CardsResponse(cards=cards)
