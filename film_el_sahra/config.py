"""Application settings and fixed M1 constants.

The TMDB token is the only *required* setting. It is held in a ``SecretStr``
so it can never show up in ``repr()``, ``str()`` or a traceback. Everything
else on this page is a plain constant so that a missing token is the only
thing that can stop the app from starting.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_VAR = "TMDB_READ_ACCESS_TOKEN"

# Release era: "old" is before 2000, "recent" is 2000 and later.
ERA_RECENT_FROM_YEAR = 2000

# Movie runtime buckets in minutes: short <= 100, medium 101-140, long > 140.
# TV has no time filter, so there are no TV buckets.
MOVIE_RUNTIME_SHORT_MAX_MINUTES = 100
MOVIE_RUNTIME_MEDIUM_MAX_MINUTES = 140

# Original-language allow-list, one ISO 639-1 code per request.
ALLOWED_LANGUAGES: tuple[str, ...] = ("ar", "en", "ko", "tr", "hi", "es", "fr", "ja")

# Vote-count floors that keep the rating filter honest.
MIN_VOTE_COUNT_MOVIE = 200
MIN_VOTE_COUNT_TV = 100

# In-memory cache limits.
CACHE_TTL_SECONDS = 60 * 60
CACHE_MAX_ENTRIES = 500

# No-repeat list: max entries, each "movie:<id>" or "tv:<id>".
SEEN_IDS_MAX = 300
SEEN_ID_PATTERN = r"^(movie|tv):[1-9][0-9]{0,9}$"

# Languages the UI can display. TMDB returns localized title/overview per
# language, so the language is part of every cache key.
DEFAULT_LANGUAGE = "ar"

# TMDB transport. The token is only ever sent as a Bearer header, never in a URL.
TMDB_API_BASE_URL = "https://api.themoviedb.org/3"
TMDB_POSTER_BASE_URL = "https://image.tmdb.org/t/p/w500"
TMDB_CONNECT_TIMEOUT_SECONDS = 5.0
TMDB_READ_TIMEOUT_SECONDS = 8.0
TMDB_RETRY_STATUSES: frozenset[int] = frozenset({429, 503})
TMDB_RETRY_BACKOFF_SECONDS = 0.5

# English text is fetched for at most this many cards whose Arabic title or
# overview is missing. Cards past the cap keep the original language.
ENGLISH_FALLBACK_MAX_CALLS = 5

# Recommendation output.
CARDS_PER_RESPONSE = 5
# Surprise me samples from the best N ranked titles, so the pick still fits.
SURPRISE_POOL_SIZE = 10
# Pages fetched per mood query when page 1 cannot fill the response.
MOOD_MAX_PAGES = 3

# Autocomplete suggestions returned by /search.
SEARCH_SUGGESTIONS_MAX = 8

# A source title can carry dozens of keywords; OR-joining all of them makes
# the discover query too broad to be useful, so only the first few are used.
SIMILAR_KEYWORDS_MAX = 10

# Rate limiting per client IP (ARCHITECTURE.md section 4 & 7).
RATE_LIMIT_SEARCH_PER_MIN = 60
RATE_LIMIT_POST_PER_MIN = 30
RATE_LIMIT_WINDOW_SECONDS = 60.0
RATE_LIMIT_MAX_KEYS = 10_000

# Maximum JSON request body accepted by any POST endpoint.
REQUEST_BODY_MAX_BYTES = 16 * 1024


class ConfigError(RuntimeError):
    """Raised when the app is misconfigured. Never contains the token."""


class Settings(BaseSettings):
    """Environment settings loaded from the process environment and `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    tmdb_read_access_token: SecretStr = Field(
        ...,
        description=(
            "TMDB 'API Read Access Token' (the long v4 token), sent as a "
            "Bearer header."
        ),
    )
    enable_docs: bool = Field(
        default=False,
        description="Expose /docs, /redoc and /openapi.json for local development only.",
    )

    @field_validator("tmdb_read_access_token")
    @classmethod
    def _token_must_not_be_blank(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("must not be blank")
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the settings, failing with a friendly, token-free message.

    The original ``ValidationError`` is suppressed on purpose: it can echo the
    submitted value, and the token must never reach a log or an error page.
    """

    try:
        return Settings()
    except ValidationError as exc:
        kinds = {error["type"] for error in exc.errors()}
        if "missing" in kinds:
            raise ConfigError(
                f"Missing required setting: {ENV_VAR}. Copy .env.example to "
                ".env and paste your TMDB 'API Read Access Token' (the long "
                "v4 token, not the short v3 API key)."
            ) from None
        raise ConfigError(
            f"Invalid setting: {ENV_VAR}. It must be a non-empty TMDB 'API "
            "Read Access Token' (the long v4 token, not the v3 API key)."
        ) from None
