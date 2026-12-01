"""Mood mode: one discover query per mood and type, merged and ranked locally.

The flow, from ``ARCHITECTURE.md`` section 2:

1. one discover call per selected mood per requested type, with the mood's
   genres OR-joined, the user's filters and the mood's own ``sort_by``;
2. an optional keyword query per mood (only when ``moods.json`` defines
   keywords), merged the same way;
3. merge by ``media_type:id``, derive ``matched_moods`` from ``genre_ids``;
4. rank by number of moods matched, then the sum of their weights, then rating;
5. drop anything in ``seen`` and interleave ``Both`` so at least two of each
   type appear;
6. if that is not enough, fetch pages 2-3, then walk the fallback ladder:
   union of mood genres, then drop language and era, then drop the rating floor.

Nothing here talks to TMDB directly: the provider is injected, which is also
what lets the tests replace it with a fake.
"""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from film_el_sahra.config import (
    CARDS_PER_RESPONSE,
    DEFAULT_LANGUAGE,
    ERA_RECENT_FROM_YEAR,
    MIN_VOTE_COUNT_MOVIE,
    MIN_VOTE_COUNT_TV,
    MOOD_MAX_PAGES,
    MOVIE_RUNTIME_MEDIUM_MAX_MINUTES,
    MOVIE_RUNTIME_SHORT_MAX_MINUTES,
    SURPRISE_POOL_SIZE,
)
from film_el_sahra.moods import Mood, MoodCatalog
from film_el_sahra.providers.tmdb import (
    GenreMaps,
    MediaItem,
    MediaTypeName,
    ProviderError,
    TMDBProvider,
)
from film_el_sahra.schemas import (
    Card,
    Era,
    Filters,
    LanguageCode,
    MediaType,
    RecommendRequest,
    TimeBucket,
)

logger = logging.getLogger(__name__)

MediaTypeList = tuple[MediaTypeName, ...]

# The fallback ladder, applied in order. Each step keeps the union of the mood
# genres and the excluded genres, and relaxes one more thing.
LADDER_STEPS: tuple[dict[str, bool], ...] = (
    {"use_language": True, "use_era": True, "use_rating": True},
    {"use_language": False, "use_era": False, "use_rating": True},
    {"use_language": False, "use_era": False, "use_rating": False},
)

WHY_GENRES_MAX = 2


@dataclass(frozen=True, slots=True)
class PlannedQuery:
    """One discover call the service is about to make."""

    media_type: MediaTypeName
    params: dict[str, Any]
    page: int = 1


@dataclass(frozen=True, slots=True)
class Candidate:
    """One ranked title, with the evidence used to rank it."""

    item: MediaItem
    matched_moods: tuple[str, ...] = ()
    overlap: Mapping[str, tuple[int, ...]] = field(default_factory=dict)
    score: float = 0.0
    why_mood: str = ""
    why_genres: tuple[int, ...] = ()


# -- filters -------------------------------------------------------------


def runtime_params(bucket: TimeBucket) -> dict[str, int]:
    """Movie runtime buckets: short <= 100, medium 101-140, long > 140."""

    if bucket is TimeBucket.SHORT:
        return {"with_runtime.lte": MOVIE_RUNTIME_SHORT_MAX_MINUTES}
    if bucket is TimeBucket.MEDIUM:
        return {
            "with_runtime.gte": MOVIE_RUNTIME_SHORT_MAX_MINUTES + 1,
            "with_runtime.lte": MOVIE_RUNTIME_MEDIUM_MAX_MINUTES,
        }
    return {"with_runtime.gte": MOVIE_RUNTIME_MEDIUM_MAX_MINUTES + 1}


def filter_params(
    filters: Filters,
    media_type: MediaTypeName,
    *,
    use_language: bool = True,
    use_era: bool = True,
    use_rating: bool = True,
) -> dict[str, Any]:
    """Translate the user's filters into TMDB query parameters.

    The era filter needs a different parameter per type: movies use
    ``primary_release_date``, TV uses ``first_air_date``. Runtime is movies
    only, per decision 2.
    """

    params: dict[str, Any] = {}

    if filters.excluded_genres:
        params["without_genres"] = ",".join(
            str(genre_id) for genre_id in filters.excluded_genres
        )

    if use_rating:
        # The vote-count floor keeps "8+" from returning one-vote titles, and
        # it is dropped only in the last resort of the ladder.
        params["vote_count.gte"] = (
            MIN_VOTE_COUNT_MOVIE if media_type == "movie" else MIN_VOTE_COUNT_TV
        )
        if filters.min_rating is not None:
            params["vote_average.gte"] = filters.min_rating

    if use_language and filters.language is not LanguageCode.ANY:
        params["with_original_language"] = filters.language.value

    if use_era and filters.era is Era.OLD:
        _era_param(params, media_type, "lte", f"{ERA_RECENT_FROM_YEAR - 1}-12-31")
    elif use_era and filters.era is Era.RECENT:
        _era_param(params, media_type, "gte", f"{ERA_RECENT_FROM_YEAR}-01-01")

    if filters.time is not None and media_type == "movie":
        params.update(runtime_params(filters.time))

    return params


def _era_param(
    params: dict[str, Any], media_type: MediaTypeName, op: str, value: str
) -> None:
    field = "primary_release_date" if media_type == "movie" else "first_air_date"
    params[f"{field}.{op}"] = value


def mood_genres(mood: Mood, media_type: MediaTypeName) -> tuple[int, ...]:
    return mood.movie_genre_ids if media_type == "movie" else mood.tv_genre_ids


def mood_sort(mood: Mood, media_type: MediaTypeName) -> str:
    return mood.sort_by_movie if media_type == "movie" else mood.sort_by_tv


def discover_params(
    media_type: MediaTypeName,
    genre_ids: Sequence[int],
    sort_by: str,
    filters: Filters,
    *,
    use_language: bool = True,
    use_era: bool = True,
    use_rating: bool = True,
) -> dict[str, Any]:
    """Build one mood query. Genres are OR-joined, never AND-joined."""

    params: dict[str, Any] = {
        "with_genres": "|".join(str(genre_id) for genre_id in genre_ids),
        "sort_by": sort_by,
    }
    params.update(
        filter_params(
            filters,
            media_type,
            use_language=use_language,
            use_era=use_era,
            use_rating=use_rating,
        )
    )
    return params


def requested_types(media_type: MediaType) -> MediaTypeList:
    if media_type is MediaType.MOVIE:
        return ("movie",)
    if media_type is MediaType.TV:
        return ("tv",)
    return ("movie", "tv")


# -- fetching ------------------------------------------------------------


async def _run_queries(
    provider: TMDBProvider,
    queries: Sequence[PlannedQuery],
    language: str,
) -> list[MediaItem]:
    """Run every plan concurrently and flatten the results."""

    if not queries:
        return []

    batches = await asyncio.gather(
        *(
            provider.discover(
                media_type=query.media_type,
                params=query.params,
                language=language,
                page=query.page,
            )
            for query in queries
        )
    )
    return [item for batch in batches for item in batch]


# -- ranking -------------------------------------------------------------


def _overlap(item: MediaItem, mood: Mood) -> tuple[int, ...]:
    moods_genres = set(mood_genres(mood, item.media_type))
    return tuple(genre_id for genre_id in item.genre_ids if genre_id in moods_genres)


def _candidate(item: MediaItem, selected: Sequence[Mood]) -> Candidate:
    matched: list[str] = []
    overlap: dict[str, tuple[int, ...]] = {}
    score = 0.0

    for mood in selected:
        shared = _overlap(item, mood)
        if shared:
            matched.append(mood.id)
            overlap[mood.id] = shared
            score += mood.weight

    if matched:
        # Best explained mood: most shared genres, then the heavier weight,
        # then the order the user picked them in.
        why_mood = max(
            (mood for mood in selected if mood.id in overlap),
            key=lambda mood: (len(overlap[mood.id]), mood.weight),
        )
        return Candidate(
            item=item,
            matched_moods=tuple(matched),
            overlap=overlap,
            score=score,
            why_mood=why_mood.id,
            why_genres=overlap[why_mood.id],
        )

    # Reached only through the fallback ladder: explain it with the mood's own
    # genres, which is what the query was built from.
    fallback_mood = selected[0]
    return Candidate(
        item=item,
        why_mood=fallback_mood.id,
        why_genres=mood_genres(fallback_mood, item.media_type),
    )


def _rank_key(candidate: Candidate) -> tuple[int, float, float, int, int]:
    """Most moods matched, then weight, then rating, then a stable tie-break."""

    item = candidate.item
    return (
        -len(candidate.matched_moods),
        -candidate.score,
        -item.rating,
        -item.vote_count,
        item.tmdb_id,
    )


def rank(
    items: Sequence[MediaItem],
    selected: Sequence[Mood],
    seen: frozenset[str],
) -> list[Candidate]:
    """Merge duplicates, drop seen titles and sort by mood fit."""

    unique: dict[str, MediaItem] = {}
    for item in items:
        if item.key in seen or item.key in unique:
            continue
        unique[item.key] = item

    candidates = [_candidate(item, selected) for item in unique.values()]
    candidates.sort(key=_rank_key)
    return candidates


def union_genres(
    selected: Sequence[Mood], types: MediaTypeList
) -> dict[MediaTypeName, tuple[int, ...]]:
    """Every mood's genres for one type, in catalog order and without repeats."""

    union: dict[MediaTypeName, tuple[int, ...]] = {}
    for media_type in types:
        ids: list[int] = []
        for mood in selected:
            for genre_id in mood_genres(mood, media_type):
                if genre_id not in ids:
                    ids.append(genre_id)
        union[media_type] = tuple(ids)
    return union


# -- the pipeline --------------------------------------------------------


async def mood_candidates(
    provider: TMDBProvider,
    catalog: MoodCatalog,
    request: RecommendRequest,
    language: str = DEFAULT_LANGUAGE,
    target: int = CARDS_PER_RESPONSE,
) -> list[Candidate]:
    """Return the ranked pool for one mood request, never more calls than needed."""

    selected = [catalog.moods[mood_id] for mood_id in request.moods]
    types = requested_types(request.type)
    filters = request.filters
    seen = frozenset(request.seen)

    mood_queries = [
        PlannedQuery(
            media_type=media_type,
            params=discover_params(
                media_type,
                mood_genres(mood, media_type),
                mood_sort(mood, media_type),
                filters,
            ),
        )
        for mood in selected
        for media_type in types
    ]
    keyword_queries = _keyword_queries(selected, types, filters)

    items = await _run_queries(provider, [*mood_queries, *keyword_queries], language)
    pool = rank(items, selected, seen)

    if len(pool) < target:
        # Pages 2-3 of the same mood queries.
        extra_pages = [
            PlannedQuery(query.media_type, query.params, page)
            for query in mood_queries
            for page in range(2, MOOD_MAX_PAGES + 1)
        ]
        items = [*items, *await _run_queries(provider, extra_pages, language)]
        pool = rank(items, selected, seen)

    if len(pool) < target:
        pool = await _relax(
            provider, selected, types, filters, seen, items, pool, target, language
        )

    return pool


def _keyword_queries(
    selected: Sequence[Mood],
    types: MediaTypeList,
    filters: Filters,
) -> list[PlannedQuery]:
    """Keyword IDs are an extra OR query per mood, never a hard filter."""

    queries: list[PlannedQuery] = []
    for mood in selected:
        if not mood.keyword_ids:
            continue
        for media_type in types:
            params: dict[str, Any] = {
                "with_keywords": "|".join(str(key) for key in mood.keyword_ids),
                "sort_by": mood_sort(mood, media_type),
            }
            params.update(filter_params(filters, media_type))
            queries.append(PlannedQuery(media_type, params))
    return queries


async def _relax(
    provider: TMDBProvider,
    selected: Sequence[Mood],
    types: MediaTypeList,
    filters: Filters,
    seen: frozenset[str],
    items: list[MediaItem],
    pool: list[Candidate],
    target: int,
    language: str,
) -> list[Candidate]:
    """Walk the fallback ladder, one step at a time, stopping once satisfied."""

    union = union_genres(selected, types)
    for step in LADDER_STEPS:
        queries = [
            PlannedQuery(
                media_type,
                discover_params(
                    media_type,
                    union[media_type],
                    "popularity.desc",
                    filters,
                    **step,
                ),
            )
            for media_type in types
            if union[media_type]
        ]
        items = [*items, *await _run_queries(provider, queries, language)]
        pool = rank(items, selected, seen)
        if len(pool) >= target:
            break
    return pool


# -- selection -----------------------------------------------------------


def _interleave(pool: Sequence[Candidate], limit: int) -> list[Candidate]:
    """Guarantee at least two of each type when both pools can supply them."""

    movies = [c for c in pool if c.item.media_type == "movie"]
    shows = [c for c in pool if c.item.media_type == "tv"]
    if limit < 4 or len(movies) < 2 or len(shows) < 2:
        return list(pool[:limit])

    chosen = [*movies[:2], *shows[:2]]
    chosen_keys = {candidate.item.key for candidate in chosen}
    for candidate in pool:
        if len(chosen) >= limit:
            break
        if candidate.item.key not in chosen_keys:
            chosen.append(candidate)
            chosen_keys.add(candidate.item.key)

    # Keep the mood ranking as the display order; the mix is already secured.
    position = {candidate.item.key: index for index, candidate in enumerate(pool)}
    chosen.sort(key=lambda candidate: position[candidate.item.key])
    return chosen


def select_cards(
    pool: Sequence[Candidate],
    *,
    media_type: MediaType = MediaType.BOTH,
    limit: int = CARDS_PER_RESPONSE,
    rng: random.Random | None = None,
) -> list[Candidate]:
    """Take the response cards from the ranked pool.

    A surprise pick is the same pool, sampled from the top titles, so it still
    respects the moods, the filters and the no-repeat list.
    """

    if not pool:
        return []
    if rng is not None:
        return [rng.choice(list(pool[:SURPRISE_POOL_SIZE]))]
    if media_type is MediaType.BOTH:
        return _interleave(pool, limit)
    return list(pool[:limit])


# -- cards ---------------------------------------------------------------


async def _safe_genre_maps(
    provider: TMDBProvider, language: str
) -> GenreMaps:
    """Genre names are decoration: never lose the cards over them."""

    try:
        return await provider.genre_maps(language)
    except ProviderError:
        logger.warning("Genre names unavailable for %s; cards omit genres", language)
        return GenreMaps(movie={}, tv={})


def _genre_names(item: MediaItem, maps: GenreMaps) -> list[str]:
    names = maps.for_type(item.media_type)
    return [names[genre_id] for genre_id in item.genre_ids if genre_id in names]


def _why_line(
    candidate: Candidate,
    catalog: MoodCatalog,
    language: str,
    maps: GenreMaps,
) -> str:
    mood = catalog.moods.get(candidate.why_mood)
    if mood is None:
        return ""

    template = mood.why_ar if language == "ar" else mood.why_en
    names = maps.for_type(candidate.item.media_type)
    shared = [names[genre_id] for genre_id in candidate.why_genres if genre_id in names]
    if not shared:
        shared = [
            names[genre_id]
            for genre_id in mood_genres(mood, candidate.item.media_type)
            if genre_id in names
        ]
    if not shared:
        # The genre list is unavailable: name the mood itself instead.
        shared = [mood.name_ar if language == "ar" else mood.name_en]

    separator = "، " if language == "ar" else ", "
    return template.format(genres=separator.join(shared[:WHY_GENRES_MAX]))


async def build_cards(
    provider: TMDBProvider,
    candidates: Sequence[Candidate],
    catalog: MoodCatalog,
    language: str = DEFAULT_LANGUAGE,
) -> list[Card]:
    """Turn ranked candidates into the card payload the UI renders."""

    if not candidates:
        return []

    items, maps = await asyncio.gather(
        provider.with_english_text([c.item for c in candidates], language),
        _safe_genre_maps(provider, language),
    )
    by_key = {item.key: item for item in items}

    cards: list[Card] = []
    for candidate in candidates:
        item = by_key.get(candidate.item.key, candidate.item)
        cards.append(
            Card(
                id=item.tmdb_id,
                media_type=MediaType(item.media_type),
                title=item.title or item.original_title,
                year=item.year,
                rating=round(item.rating, 1),
                poster_url=item.poster_url,
                overview=item.overview,
                genres=_genre_names(item, maps),
                why=_why_line(candidate, catalog, language, maps),
            )
        )
    return cards


async def recommend(
    provider: TMDBProvider,
    catalog: MoodCatalog,
    request: RecommendRequest,
    language: str = DEFAULT_LANGUAGE,
    *,
    rng: random.Random | None = None,
) -> list[Card]:
    """The single mood-mode entry point used by ``/recommend`` and ``/surprise``."""

    pool = await mood_candidates(provider, catalog, request, language)
    chosen = select_cards(pool, media_type=request.type, rng=rng)
    return await build_cards(provider, chosen, catalog, language)
