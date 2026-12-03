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
6. if that is not enough, fetch pages 2-3, then broaden to the union of mood
   genres while keeping every selected filter active.

Nothing here talks to TMDB directly: the provider is injected, which is also
what lets the tests replace it with a fake.
"""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, TypeVar

from film_el_sahra.config import (
    CARDS_PER_RESPONSE,
    DEFAULT_LANGUAGE,
    ERA_RECENT_FROM_YEAR,
    MIN_VOTE_COUNT_MOVIE,
    MIN_VOTE_COUNT_TV,
    MOOD_MAX_PAGES,
    MOVIE_RUNTIME_MEDIUM_MAX_MINUTES,
    MOVIE_RUNTIME_SHORT_MAX_MINUTES,
    SIMILAR_KEYWORDS_MAX,
    SURPRISE_POOL_SIZE,
)
from film_el_sahra.genres import translate_genres
from film_el_sahra.moods import Mood, MoodCatalog
from film_el_sahra.providers.tmdb import (
    GenreMaps,
    MediaItem,
    MediaTypeName,
    ProviderError,
    SourceTitle,
    TMDBProvider,
)
from film_el_sahra.schemas import (
    Card,
    Era,
    Filters,
    LanguageCode,
    MediaType,
    RecommendRequest,
    SimilarRequest,
    TimeBucket,
)

logger = logging.getLogger(__name__)

MediaTypeList = tuple[MediaTypeName, ...]

# Same-vibe "why this matches" line. The source title is always shown; the
# shared genres are appended only when they are known.
SIMILAR_WHY_AR = "لأنك حبيت {title}"
SIMILAR_WHY_EN = "Because you liked {title}"

# The fallback broadens mood genres but never silently changes user filters.
LADDER_STEPS: tuple[dict[str, bool], ...] = (
    {"use_language": True, "use_era": True, "use_rating": True},
)

WHY_GENRES_MAX = 2

# Same-vibe fallback also broadens genres only; selected filters stay active.
SIMILAR_LADDER_STEPS: tuple[dict[str, bool], ...] = LADDER_STEPS


class RankedItem(Protocol):
    """Anything with a ``MediaItem``, so selection works for both modes."""

    item: MediaItem


Ranked = TypeVar("Ranked", bound=RankedItem)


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

    if filters.included_genres:
        params["with_genres"] = "|".join(
            str(genre_id) for genre_id in filters.included_genres
        )

    if filters.exclude_18_plus:
        params["certification_country"] = "US"
        params["certification.lte"] = "PG-13" if media_type == "movie" else "TV-14"

    if filters.actor_id is not None:
        params["with_cast"] = str(filters.actor_id)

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
    """OR mood genres, then AND them with the user's selected genre group."""

    params: dict[str, Any] = {"sort_by": sort_by}
    mood_genres = "|".join(str(genre_id) for genre_id in genre_ids)
    filters = filter_params(
        filters,
        media_type,
        use_language=use_language,
        use_era=use_era,
        use_rating=use_rating,
    )
    selected_genres = filters.pop("with_genres", None)
    params.update(filters)
    params["with_genres"] = (
        f"{mood_genres},{selected_genres}" if selected_genres else mood_genres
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
    """Prefer mood fit, then vote-confidence-adjusted rating and popularity."""

    item = candidate.item
    return (
        -len(candidate.matched_moods),
        -candidate.score,
        -_quality_rating(item),
        -item.popularity,
        item.tmdb_id,
    )


def _quality_rating(item: MediaItem) -> float:
    """Shrink small-sample ratings toward a neutral TMDB score of 6.5."""

    prior_votes = 1000
    return (
        item.vote_count * item.rating + prior_votes * 6.5
    ) / (item.vote_count + prior_votes)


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

    if filters.actor_id is not None and not filters.exclude_18_plus:
        credits = await provider.person_credits(filters.actor_id, language)
        eligible = [
            item
            for item in credits
            if item.media_type in types and _matches_filters(item, filters)
        ]
        return rank(eligible, selected, seen)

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


def _interleave(pool: Sequence[Ranked], limit: int) -> list[Ranked]:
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

    # Keep the ranking as the display order; the mix is already secured.
    position = {candidate.item.key: index for index, candidate in enumerate(pool)}
    chosen.sort(key=lambda candidate: position[candidate.item.key])
    return chosen


def select_cards(
    pool: Sequence[Ranked],
    *,
    media_type: MediaType = MediaType.BOTH,
    limit: int = CARDS_PER_RESPONSE,
    rng: random.Random | None = None,
) -> list[Ranked]:
    """Take the response cards from the ranked pool.

    A surprise pick is the same pool, sampled from the top titles, so it still
    respects the filters and the no-repeat list in either mode.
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


async def _card_payload(
    provider: TMDBProvider,
    ranked: Sequence[Ranked],
    why_for: Callable[[Ranked, MediaItem, GenreMaps], str],
    language: str,
) -> list[Card]:
    """Turn ranked entries into cards, with the English text fallback applied.

    Both modes share this: only the "why this matches" sentence differs.
    """

    if not ranked:
        return []

    items, presented, maps = await asyncio.gather(
        provider.with_english_text([entry.item for entry in ranked], language),
        provider.with_original_presentation([entry.item for entry in ranked]),
        _safe_genre_maps(provider, language),
    )
    by_key = {item.key: item for item in items}
    presentation_by_key = {item.key: item for item in presented}

    cards: list[Card] = []
    for entry in ranked:
        item = by_key.get(entry.item.key, entry.item)
        presentation = presentation_by_key.get(entry.item.key, item)
        cards.append(
            Card(
                id=item.tmdb_id,
                media_type=MediaType(item.media_type),
                title=presentation.title or item.original_title or item.title,
                year=item.year,
                rating=round(item.rating, 1),
                poster_url=presentation.poster_url,
                imdb_id=presentation.imdb_id,
                overview=item.overview,
                genres=_genre_names(item, maps),
                why=why_for(entry, item, maps),
            )
        )
    return cards


async def build_cards(
    provider: TMDBProvider,
    candidates: Sequence[Candidate],
    catalog: MoodCatalog,
    language: str = DEFAULT_LANGUAGE,
) -> list[Card]:
    """Turn ranked mood candidates into the card payload the UI renders."""

    return await _card_payload(
        provider,
        candidates,
        lambda candidate, _item, maps: _why_line(candidate, catalog, language, maps),
        language,
    )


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


# -- same-vibe mode ------------------------------------------------------
#
# Flow, from ``ARCHITECTURE.md`` section 3:
#
# 1. one details call for the source title, with keywords and recommendations
#    appended;
# 2. tier 1: TMDB's recommendations, kept only when they match the requested
#    type and the filters (recommendations accept no filters, so this pass is
#    filtered locally and ignores the runtime bucket, per decision 3);
# 3. tier 2: discover on the source genres (translated across media types) and
#    on its keywords, with the user's filters;
# 4. rank: tier, then shared genre count, then keyword hit, then rating;
# 5. relax the same way as mood mode if the pool is short.


@dataclass(frozen=True, slots=True)
class SimilarCandidate:
    """One same-vibe title, with the evidence used to rank it."""

    item: MediaItem
    tier: int = 2
    shared_genres: int = 0
    keyword_hit: bool = False


def _matches_filters(item: MediaItem, filters: Filters) -> bool:
    """Apply the filters locally to tier-1 results, which TMDB cannot filter.

    The runtime bucket is deliberately not checked: recommendations carry no
    runtime, and decision 3 says the time filter applies to tier 2 only.
    """

    if filters.included_genres and not (
        set(item.genre_ids) & set(filters.included_genres)
    ):
        return False

    if (
        filters.language is not LanguageCode.ANY
        and item.original_language != filters.language.value
    ):
        return False

    if filters.era is Era.OLD and (
        item.year is None or item.year >= ERA_RECENT_FROM_YEAR
    ):
        return False
    if filters.era is Era.RECENT and (
        item.year is None or item.year < ERA_RECENT_FROM_YEAR
    ):
        return False

    if filters.min_rating is not None:
        floor = (
            MIN_VOTE_COUNT_MOVIE
            if item.media_type == "movie"
            else MIN_VOTE_COUNT_TV
        )
        if item.vote_count < floor or item.rating < filters.min_rating:
            return False

    return True


def _shared_genre_count(item: MediaItem, source_genres: Sequence[int]) -> int:
    return len(set(item.genre_ids) & set(source_genres))


def _similar_queries(
    source: SourceTitle,
    types: MediaTypeList,
    filters: Filters,
) -> list[tuple[PlannedQuery, bool]]:
    """Tier-2 queries per type: source genres, then source keywords.

    The boolean marks the keyword query, so its results can be credited with a
    keyword match without any per-title detail calls.
    """

    keywords = source.keyword_ids[:SIMILAR_KEYWORDS_MAX]
    queries: list[tuple[PlannedQuery, bool]] = []

    for media_type in types:
        genres = translate_genres(
            source.genre_ids,
            from_type=source.item.media_type,
            to_type=media_type,
        )
        if genres:
            params = discover_params(
                media_type, genres, "popularity.desc", filters
            )
            queries.append((PlannedQuery(media_type, params), False))

        if keywords:
            params = {
                "with_keywords": "|".join(str(key) for key in keywords),
                "sort_by": "popularity.desc",
            }
            params.update(filter_params(filters, media_type))
            queries.append((PlannedQuery(media_type, params), True))

    return queries


def _similar_rank_key(candidate: SimilarCandidate) -> tuple[int, int, int, float, float, int]:
    """Tier and similarity first, then vote-confidence rating and popularity."""

    item = candidate.item
    return (
        candidate.tier,
        -candidate.shared_genres,
        0 if candidate.keyword_hit else 1,
        -_quality_rating(item),
        -item.popularity,
        item.tmdb_id,
    )


def rank_similar(
    candidates: Sequence[SimilarCandidate],
) -> list[SimilarCandidate]:
    return sorted(candidates, key=_similar_rank_key)


def _merge_into(
    pool: dict[str, SimilarCandidate],
    item: MediaItem,
    *,
    tier: int,
    keyword_hit: bool,
    source_genres: Sequence[int],
) -> None:
    fresh = SimilarCandidate(
        item=item,
        tier=tier,
        shared_genres=_shared_genre_count(item, source_genres),
        keyword_hit=keyword_hit,
    )
    current = pool.get(item.key)
    if current is None:
        pool[item.key] = fresh
        return

    pool[item.key] = SimilarCandidate(
        item=current.item,
        tier=min(current.tier, tier),
        shared_genres=max(current.shared_genres, fresh.shared_genres),
        keyword_hit=current.keyword_hit or keyword_hit,
    )


async def similar_candidates(
    provider: TMDBProvider,
    request: SimilarRequest,
    source: SourceTitle,
    language: str = DEFAULT_LANGUAGE,
    target: int = CARDS_PER_RESPONSE,
) -> list[SimilarCandidate]:
    """Return the ranked same-vibe pool. Never includes the source title."""

    types = requested_types(request.type)
    source_genres = source.genre_ids or source.item.genre_ids
    seen = frozenset(request.seen) | {source.item.key}
    actor_keys: set[str] | None = None
    if request.filters.actor_id is not None and not request.filters.exclude_18_plus:
        actor_credits = await provider.person_credits(request.filters.actor_id, language)
        actor_keys = {item.key for item in actor_credits}
    pool: dict[str, SimilarCandidate] = {}

    def keep(item: MediaItem, *, tier: int, keyword_hit: bool = False) -> None:
        if (
            item.key in seen
            or item.media_type not in types
            or (actor_keys is not None and item.key not in actor_keys)
        ):
            return
        _merge_into(
            pool,
            item,
            tier=tier,
            keyword_hit=keyword_hit,
            source_genres=source_genres,
        )

    # Recommendations lack certification data, so skip them when hiding mature titles.
    if not request.filters.exclude_18_plus:
        for item in source.recommendations:
            if _matches_filters(item, request.filters):
                keep(item, tier=1)

    # Tier 2: discover on the source genres and keywords. For "both" it runs
    # even when tier 1 is already full, because recommendations for a movie
    # only ever return movies and the two-of-each rule needs the other pool.
    needs_more = len(pool) < target
    if request.type is MediaType.BOTH:
        movies = sum(1 for c in pool.values() if c.item.media_type == "movie")
        shows = sum(1 for c in pool.values() if c.item.media_type == "tv")
        needs_more = needs_more or movies < 2 or shows < 2

    if needs_more:
        queries = _similar_queries(source, types, request.filters)
        batches = await asyncio.gather(
            *(
                provider.discover(query.media_type, query.params, language)
                for query, _ in queries
            )
        )
        for (_, keyword_hit), items in zip(queries, batches):
            for item in items:
                keep(item, tier=2, keyword_hit=keyword_hit)

# Broaden to genre-only discover queries while keeping every selected filter.
    if len(pool) < target:
        genres_by_type = {
            media_type: translate_genres(
                source_genres,
                from_type=source.item.media_type,
                to_type=media_type,
            )
            for media_type in types
        }
        for step in SIMILAR_LADDER_STEPS:
            queries = [
                PlannedQuery(
                    media_type,
                    discover_params(
                        media_type,
                        genres_by_type[media_type],
                        "popularity.desc",
                        request.filters,
                        **step,
                    ),
                )
                for media_type in types
                if genres_by_type[media_type]
            ]
            batches = await asyncio.gather(
                *(
                    provider.discover(query.media_type, query.params, language)
                    for query in queries
                )
            )
            for items in batches:
                for item in items:
                    keep(item, tier=2)
            if len(pool) >= target:
                break

    return rank_similar(list(pool.values()))


def _similar_why(
    source: SourceTitle,
    item: MediaItem,
    maps: GenreMaps,
    language: str,
) -> str:
    """``Because you liked X: shared genres``, with a graceful fallback."""

    template = SIMILAR_WHY_AR if language == "ar" else SIMILAR_WHY_EN
    source_title = source.item.title or source.item.original_title
    names = maps.for_type(item.media_type)

    shared = [
        genre_id
        for genre_id in item.genre_ids
        if genre_id in source.genre_ids and genre_id in names
    ]
    if not shared:
        translated = translate_genres(
            source.genre_ids,
            from_type=source.item.media_type,
            to_type=item.media_type,
        )
        shared = [genre_id for genre_id in translated if genre_id in names]
    if not shared:
        shared = [genre_id for genre_id in item.genre_ids if genre_id in names]

    base = template.format(title=source_title)
    if not shared:
        return base

    separator = "، " if language == "ar" else ", "
    return f"{base}: {separator.join(names[genre_id] for genre_id in shared[:WHY_GENRES_MAX])}"


async def similar(
    provider: TMDBProvider,
    request: SimilarRequest,
    language: str = DEFAULT_LANGUAGE,
    *,
    rng: random.Random | None = None,
) -> list[Card]:
    """The same-vibe entry point used by ``POST /similar``."""

    source = await provider.details(
        request.source_type.value, request.source_id, language
    )
    pool = await similar_candidates(provider, request, source, language)
    chosen = select_cards(pool, media_type=request.type, rng=rng)
    return await _card_payload(
        provider,
        chosen,
        lambda _candidate, item, maps: _similar_why(
            source, item, maps, language
        ),
        language,
    )
