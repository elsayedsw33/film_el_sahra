"""Tests for same-vibe mode: tiers, ranking, filters, ladder and cards."""

from __future__ import annotations

import asyncio
import random
from dataclasses import replace
from typing import Any

import pytest

from film_el_sahra.config import SIMILAR_KEYWORDS_MAX
from film_el_sahra.providers.tmdb import ProviderError
from film_el_sahra.schemas import SimilarRequest
from film_el_sahra.services import recommender
from tests.fakes import FakeProvider, make_item, make_source


def body(**overrides: Any) -> SimilarRequest:
    payload: dict[str, Any] = {
        "source_id": 550,
        "source_type": "movie",
        "type": "movie",
    }
    payload.update(overrides)
    return SimilarRequest.model_validate(payload)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def provider_for(
    source: Any,
    discover: Any = None,
    *,
    genre_maps: Any = None,
) -> FakeProvider:
    return FakeProvider(discover, details=source, genre_maps=genre_maps)


def cards_for(
    provider: FakeProvider,
    request: SimilarRequest,
    *,
    language: str = "ar",
    rng: random.Random | None = None,
) -> list[Any]:
    return run(recommender.similar(provider, request, language=language, rng=rng))


# -- tiers ---------------------------------------------------------------

def test_tier_one_recommendations_come_before_better_rated_finds() -> None:
    source = make_source(
        recommendations=[make_item(1, genre_ids=(18,), rating=6.0)]
    )
    provider = provider_for(
        source,
        lambda media_type, params, page: [make_item(2, genre_ids=(18,), rating=9.5)],
    )

    cards = cards_for(provider, body())

    assert [card.id for card in cards] == [1, 2]
    assert provider.details_calls[0].tmdb_id == 550
    assert provider.details_calls[0].media_type == "movie"


def test_18_plus_skips_unrated_recommendations_and_uses_certified_discover() -> None:
    source = make_source(
        genre_ids=(18,),
        recommendations=[make_item(1, genre_ids=(18,))],
    )
    provider = provider_for(
        source,
        lambda media_type, params, page: [make_item(2, genre_ids=(18,))],
    )

    cards = cards_for(provider, body(filters={"age_18_plus": True}))

    assert [card.id for card in cards] == [2]
    assert all(call.params["certification_country"] == "US" for call in provider.discover_calls)
    assert all(call.params["certification.gte"] == "R" for call in provider.discover_calls)


def test_recommendations_ignored_when_the_result_type_is_the_other_one() -> None:
    source = make_source(
        genre_ids=(18,),
        recommendations=[make_item(1, media_type="movie", genre_ids=(18,))],
    )

    def discover(media_type: str, params: dict[str, Any], page: int) -> list[Any]:
        return [make_item(10, media_type="tv", genre_ids=(18,))]

    cards = cards_for(provider_for(source, discover), body(type="tv"))

    assert [card.id for card in cards] == [10]
    assert cards[0].media_type.value == "tv"


def test_tier_two_uses_translated_genres_for_tv() -> None:
    source = make_source(
        genre_ids=(28, 878),
        recommendations=[make_item(1, media_type="movie", genre_ids=(28,))],
    )

    def discover(media_type: str, params: dict[str, Any], page: int) -> list[Any]:
        return [make_item(10, media_type="tv", genre_ids=(10759,))]

    provider = provider_for(source, discover)

    cards = cards_for(provider, body(type="tv"))

    assert [card.id for card in cards] == [10]
    genre_query = next(
        call for call in provider.discover_calls if "with_genres" in call.params
    )
    assert genre_query.media_type == "tv"
    # 28 (Action) and 878 (Sci-Fi) become 10759 and 10765 on TV.
    assert genre_query.params["with_genres"] == "10759|10765"


def test_keyword_query_uses_the_source_keywords() -> None:
    source = make_source(genre_ids=(18,), keyword_ids=(1234, 5678))
    provider = provider_for(source, lambda media_type, params, page: [])

    run(recommender.similar_candidates(provider, body(), source))

    keyword_call = next(
        call for call in provider.discover_calls if "with_keywords" in call.params
    )
    assert keyword_call.params["with_keywords"] == "1234|5678"
    assert "with_genres" not in keyword_call.params


def test_keyword_count_is_capped() -> None:
    keywords = tuple(range(1, SIMILAR_KEYWORDS_MAX + 5))
    source = make_source(genre_ids=(18,), keyword_ids=keywords)
    provider = provider_for(source, lambda media_type, params, page: [])

    run(recommender.similar_candidates(provider, body(), source))

    keyword_call = next(
        call for call in provider.discover_calls if "with_keywords" in call.params
    )
    assert keyword_call.params["with_keywords"] == "|".join(
        str(key) for key in keywords[:SIMILAR_KEYWORDS_MAX]
    )


# -- ranking -------------------------------------------------------------


def test_more_shared_genres_beat_a_higher_rating() -> None:
    source = make_source(genre_ids=(18, 35))
    both = make_item(1, genre_ids=(18, 35), rating=6.0)
    one = make_item(2, genre_ids=(18,), rating=9.5)
    provider = provider_for(source, lambda media_type, params, page: [one, both])

    cards = cards_for(provider, body())

    assert [card.id for card in cards] == [1, 2]


def test_a_keyword_hit_breaks_a_tie() -> None:
    source = make_source(genre_ids=(18,), keyword_ids=(1234,))
    by_genre = make_item(1, genre_ids=(18,), rating=8.0)
    by_keyword = make_item(2, genre_ids=(18,), rating=8.0)

    def discover(media_type: str, params: dict[str, Any], page: int) -> list[Any]:
        return [by_keyword] if "with_keywords" in params else [by_genre]

    cards = cards_for(provider_for(source, discover), body())

    assert [card.id for card in cards] == [2, 1]


def test_duplicate_results_are_merged_and_keep_the_best_evidence() -> None:
    item = make_item(1, genre_ids=(18,))
    source = make_source(genre_ids=(18,), recommendations=[item])
    provider = provider_for(source, lambda media_type, params, page: [item])

    cards = cards_for(provider, body())

    assert [card.id for card in cards] == [1]


# -- no repeats ----------------------------------------------------------


def test_the_source_title_is_never_returned() -> None:
    source = make_source(recommendations=[make_item(550, genre_ids=(18,))])
    provider = provider_for(
        source, lambda media_type, params, page: [make_item(550, genre_ids=(18,))]
    )

    assert cards_for(provider, body()) == []


def test_seen_titles_are_dropped() -> None:
    source = make_source()
    provider = provider_for(
        source,
        lambda media_type, params, page: [
            make_item(index, genre_ids=(18,)) for index in range(1, 7)
        ],
    )

    cards = cards_for(provider, body(seen=["movie:1", "movie:2"]))

    assert [card.id for card in cards] == [3, 4, 5, 6]


def test_movie_and_tv_with_the_same_number_stay_distinct() -> None:
    source = make_source(tmdb_id=1399, genre_ids=(18,))

    def discover(media_type: str, params: dict[str, Any], page: int) -> list[Any]:
        return [make_item(1399, media_type="tv", genre_ids=(18,))]

    cards = cards_for(provider_for(source, discover), body(type="both"))

    assert [(card.media_type.value, card.id) for card in cards] == [("tv", 1399)]


# -- filters on tier 1 ---------------------------------------------------


def test_tier_one_respects_the_rating_floor_and_vote_count() -> None:
    source = make_source(
        recommendations=[
            make_item(1, genre_ids=(18,), rating=9.0, vote_count=10),
            make_item(2, genre_ids=(18,), rating=7.0, vote_count=5000),
            make_item(3, genre_ids=(18,), rating=8.5, vote_count=5000),
        ]
    )
    provider = provider_for(source, lambda media_type, params, page: [])

    cards = cards_for(provider, body(filters={"min_rating": 8}))

    assert [card.id for card in cards] == [3]


def test_tier_one_respects_language_era_and_excluded_genres() -> None:
    source = make_source(
        recommendations=[
            make_item(1, genre_ids=(18,), original_language="ko"),
            make_item(2, genre_ids=(18,), year=1990),
            make_item(3, genre_ids=(27, 18)),
            make_item(4, genre_ids=(18,), year=2010, original_language="en"),
        ]
    )
    provider = provider_for(source, lambda media_type, params, page: [])

    cards = cards_for(
        provider,
        body(
            filters={
                "language": "en",
                "era": "recent",
                "excluded_genres": [27],
            }
        ),
    )

    assert [card.id for card in cards] == [4]


def test_tier_one_ignores_the_time_filter() -> None:
    source = make_source(recommendations=[make_item(1, genre_ids=(18,))])
    provider = provider_for(source, lambda media_type, params, page: [])

    cards = cards_for(provider, body(filters={"time": "short"}))

    # Runs carry no runtime; decision 3 says the time filter is tier 2 only.
    assert [card.id for card in cards] == [1]


# -- both types ----------------------------------------------------------


def test_both_returns_two_of_each_type() -> None:
    source = make_source(genre_ids=(18,))
    movies = [
        make_item(index, genre_ids=(18,), rating=9 - index * 0.1)
        for index in range(1, 7)
    ]
    shows = [
        make_item(100 + index, media_type="tv", genre_ids=(18,), rating=5 - index * 0.1)
        for index in range(1, 5)
    ]

    def discover(media_type: str, params: dict[str, Any], page: int) -> list[Any]:
        return movies if media_type == "movie" else shows

    cards = cards_for(provider_for(source, discover), body(type="both"))

    types = [card.media_type.value for card in cards]
    assert len(types) == 5
    assert types.count("movie") >= 2
    assert types.count("tv") >= 2


# -- surprise ------------------------------------------------------------


def test_surprise_returns_one_card_from_the_pool() -> None:
    source = make_source(genre_ids=(18,))
    provider = provider_for(
        source,
        lambda media_type, params, page: [
            make_item(index, genre_ids=(18,), rating=9 - index * 0.1)
            for index in range(1, 7)
        ],
    )

    cards = cards_for(provider, body(), rng=random.Random(2))

    assert len(cards) == 1
    assert cards[0].id in set(range(1, 7))


def test_surprise_never_returns_the_source_or_a_seen_title() -> None:
    source = make_source(genre_ids=(18,), recommendations=[make_item(550, genre_ids=(18,))])
    provider = provider_for(
        source,
        lambda media_type, params, page: [make_item(2, genre_ids=(18,))],
    )

    cards = cards_for(
        provider, body(seen=["movie:2"]), rng=random.Random(0)
    )

    assert cards == []


# -- ladder --------------------------------------------------------------


def test_ladder_drops_language_and_era_before_the_rating_floor() -> None:
    source = make_source(genre_ids=(18,))

    def discover(media_type: str, params: dict[str, Any], page: int) -> list[Any]:
        if "with_original_language" in params or any(
            key.startswith("primary_release_date") for key in params
        ):
            return []
        return [make_item(index, genre_ids=(18,)) for index in range(1, 7)]

    provider = provider_for(source, discover)

    cards = cards_for(
        provider,
        body(filters={"language": "ko", "era": "old", "min_rating": 8}),
    )

    assert len(cards) == 5
    relaxing_call = provider.discover_calls[-1]
    assert "with_original_language" not in relaxing_call.params
    assert not any(
        key.startswith("primary_release_date") for key in relaxing_call.params
    )
    assert relaxing_call.params["vote_average.gte"] == 8


def test_ladder_drops_the_rating_floor_last_and_keeps_excluded_genres() -> None:
    source = make_source(genre_ids=(18,))

    def discover(media_type: str, params: dict[str, Any], page: int) -> list[Any]:
        if "vote_average.gte" in params or "vote_count.gte" in params:
            return []
        return [make_item(index, genre_ids=(18,)) for index in range(1, 7)]

    provider = provider_for(source, discover)

    cards = cards_for(
        provider,
        body(filters={"min_rating": 8, "excluded_genres": [27]}),
    )

    assert len(cards) == 5
    last = provider.discover_calls[-1]
    assert "vote_average.gte" not in last.params
    assert "vote_count.gte" not in last.params
    assert last.params["without_genres"] == "27"


def test_empty_pool_returns_no_cards() -> None:
    source = make_source(genre_ids=(18,))
    provider = provider_for(source, lambda media_type, params, page: [])

    assert cards_for(provider, body()) == []


# -- cards ---------------------------------------------------------------


def test_why_line_names_the_source_and_the_shared_genres() -> None:
    source = make_source(title="Fight Club", genre_ids=(18, 53))
    provider = provider_for(
        source,
        lambda media_type, params, page: [make_item(1, genre_ids=(18,))],
    )

    card = cards_for(provider, body())[0]

    assert card.why == "لأنك حبيت Fight Club: دراما"
    assert card.genres == ["دراما"]


def test_why_line_in_english() -> None:
    source = make_source(title="Fight Club", genre_ids=(18,))
    provider = provider_for(
        source,
        lambda media_type, params, page: [make_item(1, genre_ids=(18,))],
    )

    card = cards_for(provider, body(), language="en")[0]

    assert card.why == "Because you liked Fight Club: Drama"


def test_why_line_falls_back_to_the_source_title_alone() -> None:
    source = make_source(title="Fight Club", genre_ids=(18,))
    provider = provider_for(
        source,
        lambda media_type, params, page: [make_item(1, genre_ids=(18,))],
        genre_maps=ProviderError("genre list is down"),
    )

    card = cards_for(provider, body())[0]

    assert card.genres == []
    assert card.why == "لأنك حبيت Fight Club"


def test_same_vibe_cards_keep_the_english_text_fallback() -> None:
    source = make_source(genre_ids=(18,))
    provider = FakeProvider(
        lambda media_type, params, page: [make_item(1, title="", overview="")],
        details=source,
        fallback=lambda items: [
            replace(each, title="English title", overview="English overview")
            for each in items
        ],
    )

    card = cards_for(provider, body())[0]

    assert card.title == "English title"
    assert card.overview == "English overview"
