"""The only module that talks to TMDB and the only place the token is used.

Everything the rest of the app knows about TMDB comes from here:

- ``build_client`` turns the v4 read access token into one shared
  ``httpx.AsyncClient`` that sends it as ``Authorization: Bearer``. The token is
  never put in a URL, a parameter, a log line or an exception message.
- ``TMDBProvider`` owns discovery, genre lists and the English text fallback,
  and maps every failure to one of the five provider errors below.
- Every request carries ``include_adult=false``, and any result that still
  reports ``adult=true`` is dropped before it reaches the service layer.

Endpoint reference (checked 2026-12-01):
    https://developer.themoviedb.org/reference/discover-movie
    https://developer.themoviedb.org/reference/discover-tv
    https://developer.themoviedb.org/reference/genre-movie-list
    https://developer.themoviedb.org/reference/genre-tv-list
    https://developer.themoviedb.org/reference/movie-details
    https://developer.themoviedb.org/reference/tv-series-details
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal

import httpx

from film_el_sahra.cache import TTLCache, build_key
from film_el_sahra.config import (
    DEFAULT_LANGUAGE,
    ENGLISH_FALLBACK_MAX_CALLS,
    SEARCH_SUGGESTIONS_MAX,
    TMDB_API_BASE_URL,
    TMDB_CONNECT_TIMEOUT_SECONDS,
    TMDB_POSTER_BASE_URL,
    TMDB_READ_TIMEOUT_SECONDS,
    TMDB_RETRY_BACKOFF_SECONDS,
    TMDB_RETRY_STATUSES,
)

logger = logging.getLogger(__name__)

MediaTypeName = Literal["movie", "tv"]


class ProviderError(Exception):
    """TMDB failed; the route maps this to a friendly 5xx."""


class ProviderAuthError(ProviderError):
    """TMDB rejected the credentials (401/403). Maps to 502."""


class ProviderNotFound(ProviderError):
    """TMDB does not know the requested title (404). Maps to 404."""


class ProviderRateLimited(ProviderError):
    """TMDB asked us to slow down (429). Maps to 503."""


class ProviderTimeout(ProviderError):
    """A timeout or connection failure. Maps to 504."""


@dataclass(frozen=True, slots=True)
class MediaItem:
    """One normalised title, whether it came from discover or details."""

    tmdb_id: int
    media_type: MediaTypeName
    title: str
    original_title: str
    year: int | None
    rating: float
    vote_count: int
    popularity: float
    poster_path: str | None
    overview: str
    original_language: str
    genre_ids: tuple[int, ...]
    imdb_id: str | None = None

    @property
    def key(self) -> str:
        """No-repeat key. Movie and TV ids are separate sequences."""

        return f"{self.media_type}:{self.tmdb_id}"

    @property
    def poster_url(self) -> str | None:
        if not self.poster_path:
            return None
        return f"{TMDB_POSTER_BASE_URL}{self.poster_path}"


@dataclass(frozen=True, slots=True)
class GenreMaps:
    """Genre ID to localised name, one map per media type."""

    movie: Mapping[int, str]
    tv: Mapping[int, str]

    def for_type(self, media_type: MediaTypeName) -> Mapping[int, str]:
        return self.movie if media_type == "movie" else self.tv


@dataclass(frozen=True, slots=True)
class SourceTitle:
    """The title the user liked, with everything same-vibe mode needs.

    One details call with ``append_to_response=keywords,recommendations``
    returns the source's own genres and keywords plus TMDB's recommendations,
    so tier 1 costs a single request.
    """

    item: MediaItem
    genre_ids: tuple[int, ...]
    keyword_ids: tuple[int, ...]
    recommendations: tuple[MediaItem, ...]


@dataclass(frozen=True, slots=True)
class PersonSuggestion:
    tmdb_id: int
    name: str
    known_for: str
    profile_url: str | None


def build_client(
    token: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> httpx.AsyncClient:
    """Create the one shared TMDB client, with the token in a header only."""

    if not token or not token.strip():
        raise ValueError("TMDB token must not be blank.")

    timeout = httpx.Timeout(
        connect=TMDB_CONNECT_TIMEOUT_SECONDS,
        read=TMDB_READ_TIMEOUT_SECONDS,
        write=TMDB_READ_TIMEOUT_SECONDS,
        pool=TMDB_CONNECT_TIMEOUT_SECONDS,
    )
    return httpx.AsyncClient(
        base_url=TMDB_API_BASE_URL,
        timeout=timeout,
        transport=transport,
        # Never follow a redirect with the Authorization header attached.
        follow_redirects=False,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        },
    )


class TMDBProvider:
    """Thin, typed wrapper around the TMDB endpoints the app needs.

    The provider holds no token of its own: the token lives inside the shared
    client's default headers, so a stray ``repr(provider)`` cannot leak it.
    """

    def __init__(
        self,
        client: httpx.AsyncClient,
        cache: TTLCache,
        *,
        retry_backoff: float = TMDB_RETRY_BACKOFF_SECONDS,
    ) -> None:
        self._client = client
        self._cache = cache
        self._retry_backoff = retry_backoff

    async def aclose(self) -> None:
        """Close the shared client on application shutdown."""

        await self._client.aclose()

    # -- public reads ----------------------------------------------------

    async def discover(
        self,
        media_type: MediaTypeName,
        params: Mapping[str, Any],
        language: str = DEFAULT_LANGUAGE,
        page: int = 1,
    ) -> list[MediaItem]:
        """Run one discover query. ``params`` comes from the allow-listed service."""

        if media_type not in ("movie", "tv"):
            raise ValueError(f"Unsupported media type: {media_type!r}.")
        if page < 1:
            raise ValueError("page must be 1 or greater.")

        query: dict[str, Any] = dict(params)
        query["include_adult"] = "false"
        query["page"] = page
        payload = await self._get(f"/discover/{media_type}", query, language)
        return self._items(payload, media_type)

    async def genre_maps(self, language: str = DEFAULT_LANGUAGE) -> GenreMaps:
        """Return ID to name maps for movies and TV, cached per language."""

        movie_payload, tv_payload = await asyncio.gather(
            self._get("/genre/movie/list", {}, language),
            self._get("/genre/tv/list", {}, language),
        )
        return GenreMaps(
            movie=_genre_map(movie_payload),
            tv=_genre_map(tv_payload),
        )

    async def search(
        self,
        query: str,
        language: str = DEFAULT_LANGUAGE,
        limit: int = SEARCH_SUGGESTIONS_MAX,
    ) -> list[MediaItem]:
        """Autocomplete over movies and TV. People and companies are dropped."""

        cleaned = query.strip()
        if len(cleaned) < 2:
            raise ValueError("The search query must be at least 2 characters.")
        if limit < 1:
            raise ValueError("limit must be 1 or greater.")

        payload = await self._get(
            "/search/multi",
            {"query": cleaned, "include_adult": "false"},
            language,
        )
        results = payload.get("results")
        if not isinstance(results, list):
            logger.warning("TMDB search payload had no results list")
            raise ProviderError("TMDB returned an unexpected payload.")

        items: list[MediaItem] = []
        for raw in results:
            if not isinstance(raw, Mapping):
                continue
            media_type = raw.get("media_type")
            if media_type not in ("movie", "tv"):
                # "person" and anything new TMDB adds later.
                continue
            item = _to_item(raw, media_type)
            if item is None:
                continue
            items.append(item)
            if len(items) >= limit:
                break
        return items

    async def search_people(
        self,
        query: str,
        language: str = DEFAULT_LANGUAGE,
        limit: int = SEARCH_SUGGESTIONS_MAX,
    ) -> list[PersonSuggestion]:
        """Search TMDB people and return acting department suggestions only."""

        cleaned = query.strip()
        if len(cleaned) < 2:
            raise ValueError("The actor search query must be at least 2 characters.")
        payload = await self._get(
            "/search/person",
            {"query": cleaned, "include_adult": "false"},
            language,
        )
        results = payload.get("results")
        if not isinstance(results, list):
            logger.warning("TMDB people search payload had no results list")
            raise ProviderError("TMDB returned an unexpected payload.")

        people: list[PersonSuggestion] = []
        for raw in results:
            if not isinstance(raw, Mapping):
                continue
            if raw.get("known_for_department") != "Acting":
                continue
            person_id = _as_int(raw.get("id"))
            name = _as_str(raw.get("name"))
            if person_id <= 0 or not name:
                continue
            profile_path = _poster_path(raw.get("profile_path"))
            people.append(
                PersonSuggestion(
                    tmdb_id=person_id,
                    name=name,
                    known_for="Acting",
                    profile_url=(
                        f"{TMDB_POSTER_BASE_URL}{profile_path}"
                        if profile_path
                        else None
                    ),
                )
            )
            if len(people) >= limit:
                break
        return people

    async def person_credits(
        self,
        person_id: int,
        language: str = DEFAULT_LANGUAGE,
    ) -> list[MediaItem]:
        """Return safe movie and TV cast credits for one selected person."""

        if person_id <= 0:
            raise ValueError("person_id must be a positive integer.")
        payload = await self._get(
            f"/person/{person_id}/combined_credits",
            {"include_adult": "false"},
            language,
        )
        results = payload.get("cast")
        if not isinstance(results, list):
            logger.warning("TMDB person credits payload had no cast list")
            raise ProviderError("TMDB returned an unexpected payload.")
        items: list[MediaItem] = []
        for raw in results:
            if not isinstance(raw, Mapping):
                continue
            media_type = raw.get("media_type")
            if media_type not in ("movie", "tv"):
                continue
            item = _to_item(raw, media_type)
            if item is not None:
                items.append(item)
        return items

    async def details(
        self,
        media_type: MediaTypeName,
        tmdb_id: int,
        language: str = DEFAULT_LANGUAGE,
    ) -> SourceTitle:
        """The title the user picked, its genres/keywords and its recommendations.

        The response shapes differ between the two endpoints: movie keywords
        live under ``keywords.keywords`` and TV keywords under
        ``keywords.results``; both are normalised here.
        """

        if media_type not in ("movie", "tv"):
            raise ValueError(f"Unsupported media type: {media_type!r}.")
        if tmdb_id <= 0:
            raise ValueError("tmdb_id must be a positive integer.")

        payload = await self._get(
            f"/{media_type}/{tmdb_id}",
            {"append_to_response": "keywords,recommendations"},
            language,
        )
        item = _to_item(payload, media_type)
        if item is None:
            raise ProviderNotFound("TMDB returned an unusable title.")

        return SourceTitle(
            item=item,
            genre_ids=_detail_genre_ids(payload.get("genres")),
            keyword_ids=_keyword_ids(payload.get("keywords")),
            recommendations=self._recommendations(payload, media_type),
        )

    def _recommendations(
        self, payload: Mapping[str, Any], media_type: MediaTypeName
    ) -> tuple[MediaItem, ...]:
        """Recommendation results, or nothing when TMDB omits the block."""

        block = payload.get("recommendations")
        if not isinstance(block, Mapping):
            logger.info("TMDB details carried no recommendations block")
            return ()
        results = block.get("results")
        if not isinstance(results, list):
            return ()
        items: list[MediaItem] = []
        for raw in results:
            item = _to_item(raw, media_type)
            if item is not None:
                items.append(item)
        return tuple(items)

    async def with_english_text(
        self,
        items: Sequence[MediaItem],
        language: str = DEFAULT_LANGUAGE,
        *,
        limit: int = ENGLISH_FALLBACK_MAX_CALLS,
    ) -> list[MediaItem]:
        """Fill missing titles and overviews from the English details.

        TMDB returns an empty string, not null, when a translation is missing,
        so an empty value is treated as absent. At most ``limit`` titles are
        looked up, and a failure only leaves that card in its original
        language; it never fails the whole recommendation.
        """

        if language == "en" or not items:
            return list(items)

        missing = [
            item for item in items if not item.title or not item.overview
        ][:limit]
        if not missing:
            return list(items)

        outcomes = await asyncio.gather(
            *(
                self._english_text(item.media_type, item.tmdb_id)
                for item in missing
            ),
            return_exceptions=True,
        )

        replacements: dict[str, MediaItem] = {}
        for item, outcome in zip(missing, outcomes):
            if isinstance(outcome, BaseException):
                logger.info("English fallback unavailable for %s", item.key)
                continue
            title, overview = outcome
            replacements[item.key] = replace(
                item,
                title=item.title or title,
                original_title=item.original_title or title,
                overview=item.overview or overview,
            )

        return [replacements.get(item.key, item) for item in items]

    async def with_original_presentation(
        self,
        items: Sequence[MediaItem],
        *,
        limit: int = SEARCH_SUGGESTIONS_MAX,
    ) -> list[MediaItem]:
        """Use each title's original-language name and prefer its poster.

        The images endpoint is queried with the title's own original language,
        independent of the interface language. Failures preserve the TMDB
        poster already present on the item.
        """

        if not items:
            return []
        selected = list(items[:limit])
        outcomes = await asyncio.gather(
            *(self._original_metadata(item) for item in selected),
            return_exceptions=True,
        )
        replacements: dict[str, MediaItem] = {}
        for item, outcome in zip(selected, outcomes):
            poster_path, imdb_id = (
                outcome
                if isinstance(outcome, tuple)
                else (item.poster_path, item.imdb_id)
            )
            replacements[item.key] = replace(
                item,
                title=item.original_title or item.title,
                poster_path=poster_path,
                imdb_id=imdb_id or item.imdb_id,
            )
        return [replacements.get(item.key, item) for item in items]

    # -- transport -------------------------------------------------------

    async def _get(
        self,
        path: str,
        params: Mapping[str, Any],
        language: str,
    ) -> dict[str, Any]:
        """Read through the cache. Only parsed payloads are stored."""

        query = {name: value for name, value in params.items() if value is not None}
        key = build_key(path, query, language)
        cached = self._cache.get(key)
        if cached is not None:
            return cached

        query["language"] = language
        payload = await self._fetch(path, query)
        self._cache.set(key, payload)
        return payload

    async def _fetch(
        self,
        path: str,
        query: Mapping[str, Any],
    ) -> dict[str, Any]:
        """One request, one retry for 429/503, then the error mapping."""

        for attempt in range(2):
            try:
                response = await self._client.get(path, params=dict(query))
            except httpx.TimeoutException:
                logger.warning("TMDB timeout on %s", path)
                raise ProviderTimeout("TMDB timed out.") from None
            except httpx.HTTPError:
                logger.warning("TMDB connection failure on %s", path)
                raise ProviderTimeout("TMDB connection failed.") from None

            if response.status_code in TMDB_RETRY_STATUSES and attempt == 0:
                logger.info(
                    "TMDB %s returned %s, retrying once",
                    path,
                    response.status_code,
                )
                await asyncio.sleep(self._retry_backoff)
                continue

            return self._decode(path, response)

        # The loop always returns; this keeps the type checker honest.
        raise ProviderError("TMDB request failed.")

    def _decode(
        self,
        path: str,
        response: httpx.Response,
    ) -> dict[str, Any]:
        status = response.status_code

        if status in (401, 403):
            logger.warning("TMDB rejected the credentials on %s", path)
            raise ProviderAuthError("TMDB rejected the credentials.")
        if status == 404:
            logger.info("TMDB has no such title on %s", path)
            raise ProviderNotFound("TMDB has no such title.")
        if status == 429:
            logger.warning("TMDB rate limited %s", path)
            raise ProviderRateLimited("TMDB asked us to slow down.")
        if status >= 400:
            logger.warning("TMDB error on %s (status %s)", path, status)
            raise ProviderError("TMDB request failed.")

        try:
            payload = response.json()
        except ValueError:
            logger.warning("TMDB returned unreadable JSON on %s", path)
            raise ProviderError("TMDB returned an unreadable response.") from None

        if not isinstance(payload, dict):
            logger.warning("TMDB returned an unexpected payload on %s", path)
            raise ProviderError("TMDB returned an unexpected payload.")
        return payload

    # -- normalisation ---------------------------------------------------

    def _items(
        self,
        payload: Mapping[str, Any],
        media_type: MediaTypeName,
    ) -> list[MediaItem]:
        results = payload.get("results")
        if not isinstance(results, list):
            logger.warning("TMDB payload had no results list")
            raise ProviderError("TMDB returned an unexpected payload.")

        items: list[MediaItem] = []
        for raw in results:
            item = _to_item(raw, media_type)
            if item is not None:
                items.append(item)
        return items

    async def _english_text(
        self,
        media_type: MediaTypeName,
        tmdb_id: int,
    ) -> tuple[str, str]:
        """Title and overview from the English details endpoint."""

        if media_type not in ("movie", "tv"):
            raise ValueError(f"Unsupported media type: {media_type!r}.")
        if tmdb_id <= 0:
            raise ValueError("tmdb_id must be a positive integer.")

        payload = await self._get(f"/{media_type}/{tmdb_id}", {}, "en")
        title = _as_str(payload.get("title") or payload.get("name"))
        return title, _as_str(payload.get("overview"))

    async def _original_metadata(
        self, item: MediaItem
    ) -> tuple[str | None, str | None]:
        """Fetch a preferred poster and validated IMDb ID in one request."""

        language = item.original_language
        valid_language = bool(re.fullmatch(r"[a-z]{2}", language))
        query: dict[str, Any] = {
            "append_to_response": "images,external_ids",
        }
        if valid_language:
            query["include_image_language"] = f"{language},null"
        payload = await self._get(
            f"/{item.media_type}/{item.tmdb_id}",
            query,
            language if valid_language else DEFAULT_LANGUAGE,
        )
        external_ids = payload.get("external_ids")
        imdb_id = (
            _valid_imdb_id(external_ids.get("imdb_id"))
            if isinstance(external_ids, Mapping)
            else None
        )
        images = payload.get("images")
        posters = images.get("posters") if isinstance(images, Mapping) else None
        if not isinstance(posters, list):
            return item.poster_path, imdb_id
        valid = [poster for poster in posters if isinstance(poster, Mapping)]
        preferred = next(
            (
                path
                for poster in valid
                if valid_language and poster.get("iso_639_1") == language
                and (path := _poster_path(poster.get("file_path")))
            ),
            None,
        )
        if preferred:
            return preferred, imdb_id
        neutral = next(
            (
                path
                for poster in valid
                if poster.get("iso_639_1") is None
                and (path := _poster_path(poster.get("file_path")))
            ),
            None,
        )
        return neutral or item.poster_path, imdb_id


# -- payload helpers -----------------------------------------------------


def _as_str(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _valid_imdb_id(value: Any) -> str | None:
    """Accept a title ID only; never allow external data to become a URL."""

    return value if isinstance(value, str) and re.fullmatch(r"tt[0-9]{7,12}", value) else None


def _as_int(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    return 0


def _as_float(value: Any) -> float:
    if isinstance(value, bool):
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    return 0.0


def _year(value: Any) -> int | None:
    """TMDB dates are ``YYYY-MM-DD`` strings and may be empty."""

    if not isinstance(value, str) or len(value) < 4:
        return None
    head = value[:4]
    return int(head) if head.isdigit() else None


def _poster_path(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    if re.fullmatch(r"/[A-Za-z0-9_-]+\.(?:jpg|png|webp)", value):
        return value
    return None


def _genre_ids(value: Any) -> tuple[int, ...]:
    if not isinstance(value, list):
        return ()
    ids: list[int] = []
    for entry in value:
        genre_id = _as_int(entry)
        if genre_id > 0 and genre_id not in ids:
            ids.append(genre_id)
    return tuple(ids)


def _detail_genre_ids(value: Any) -> tuple[int, ...]:
    """``genres`` in a details payload is ``[{"id": .., "name": ..}, ...]``."""

    if not isinstance(value, list):
        return ()
    ids: list[int] = []
    for raw in value:
        if not isinstance(raw, Mapping):
            continue
        genre_id = _as_int(raw.get("id"))
        if genre_id > 0 and genre_id not in ids:
            ids.append(genre_id)
    return tuple(ids)


def _keyword_ids(value: Any) -> tuple[int, ...]:
    """Movie keyword payloads use ``keywords``; TV uses ``results``."""

    if not isinstance(value, Mapping):
        return ()
    entries = value.get("keywords")
    if not isinstance(entries, list):
        entries = value.get("results")
    if not isinstance(entries, list):
        return ()

    ids: list[int] = []
    for raw in entries:
        if not isinstance(raw, Mapping):
            continue
        keyword_id = _as_int(raw.get("id"))
        if keyword_id > 0 and keyword_id not in ids:
            ids.append(keyword_id)
    return tuple(ids)


def _to_item(raw: Any, media_type: MediaTypeName) -> MediaItem | None:
    """Normalise one TMDB result, or return ``None`` when it is unusable."""

    if not isinstance(raw, Mapping):
        return None
    if raw.get("adult") is True:
        return None

    tmdb_id = _as_int(raw.get("id"))
    if tmdb_id <= 0:
        return None

    if media_type == "movie":
        title = _as_str(raw.get("title"))
        original_title = _as_str(raw.get("original_title"))
        date = raw.get("release_date")
    else:
        title = _as_str(raw.get("name"))
        original_title = _as_str(raw.get("original_name"))
        date = raw.get("first_air_date")

    return MediaItem(
        tmdb_id=tmdb_id,
        media_type=media_type,
        title=title,
        original_title=original_title,
        year=_year(date),
        rating=_as_float(raw.get("vote_average")),
        vote_count=_as_int(raw.get("vote_count")),
        popularity=_as_float(raw.get("popularity")),
        poster_path=_poster_path(raw.get("poster_path")),
        overview=_as_str(raw.get("overview")),
        original_language=_as_str(raw.get("original_language")),
        genre_ids=_genre_ids(raw.get("genre_ids")),
    )


def _genre_map(payload: Mapping[str, Any]) -> dict[int, str]:
    """``{"genres": [{"id": .., "name": ..}]}`` to ``{id: name}``."""

    genres = payload.get("genres")
    if not isinstance(genres, list):
        logger.warning("TMDB genre payload had no genres list")
        raise ProviderError("TMDB returned an unexpected payload.")

    mapping: dict[int, str] = {}
    for raw in genres:
        if not isinstance(raw, Mapping):
            continue
        genre_id = _as_int(raw.get("id"))
        name = _as_str(raw.get("name"))
        if genre_id > 0 and name:
            mapping[genre_id] = name
    return mapping
