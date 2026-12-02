"""Tests for the mood engine: queries, ranking, the ladder and cards."""

from __future__ import annotations

import asyncio
import random
from dataclasses import replace
from typing import Any

import pytest

from film_el_sahra.moods import MoodCatalog, get_moods
from film_el_sahra.providers.tmdb import ProviderError
from film_el_sahra.schemas import RecommendRequest
from film_el_sahra.services import recommender
from tests.fakes import FakeProvider, make_item


def body(**overrides: Any) -> RecommendRequest:
    payload: dict[str, Any] = {"type": "movie", "moods": ["happy"]}
    payload.update(overrides)
    return RecommendRequest.model_validate(payload)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def catalog() -> MoodCatalog:
    return get_moods()


def cards_for(
    provider: FakeProvider,
    request: RecommendRequest,
    *,
    language: str = "ar",
    rng: random.Random | None = None,
) -> list[Any]:
    return run(
        recommender.recommend(
            provider, catalog(), request, language=language, rng=rng
        )
    )


def page_one(provider: FakeProvider) -> list[Any]:
    return [call for call in provider.discover_calls if call.page == 1]


# -- one, two and three moods -------------------------------------------


def test_one_mood_returns_five_cards() -> None:
    items = [make_item(index, rating=9 - index * 0.1) for index in range(1, 9)]
    provider = FakeProvider(lambda media_type, params, page: items)

    cards = cards_for(provider, body())

    assert len(cards) == 5
    assert [card.id for card in cards] == [1, 2, 3, 4, 5]


def test_two_moods_run_one_query_each() -> None:
    items = [make_item(index) for index in range(1, 8)]
    provider = FakeProvider(lambda media_type, params, page: items if page == 1 else [])

    run(recommender.mood_candidates(provider, catalog(), body(moods=["happy", "sad"])))

    assert len(page_one(provider)) == 2
    assert provider.media_types == {"movie"}


def test_three_moods_run_one_query_each() -> None:
    items = [make_item(index) for index in range(1, 8)]
    provider = FakeProvider(lambda media_type, params, page: items if page == 1 else [])

    run(
        recommender.mood_candidates(
            provider, catalog(), body(moods=["happy", "sad", "bored"])
        )
    )

    assert len(page_one(provider)) == 3


def test_title_matching_all_moods_ranks_first() -> None:
    all_three = make_item(1, genre_ids=(35, 18, 12), rating=7.0)
    sad_only = make_item(2, genre_ids=(18, 10749), rating=9.5)
    happy_only = make_item(3, genre_ids=(35,), rating=8.0)
    provider = FakeProvider(lambda media_type, params, page: [all_three, sad_only, happy_only])

    cards = cards_for(provider, body(moods=["happy", "sad", "bored"]))

    assert [card.id for card in cards] == [1, 2, 3]


def test_partial_match_fills_the_rest_instead_of_returning_empty() -> None:
    matches_two = make_item(1, genre_ids=(35, 18))
    matches_one = make_item(2, genre_ids=(35,))
    provider = FakeProvider(lambda media_type, params, page: [matches_two, matches_one])

    cards = cards_for(provider, body(moods=["happy", "sad", "bored"]))

    assert [card.id for card in cards] == [1, 2]
    assert all(card.why for card in cards)


# -- types ---------------------------------------------------------------


def test_movies_only_query_the_movie_endpoint() -> None:
    provider = FakeProvider(lambda media_type, params, page: [make_item(1)])

    run(recommender.mood_candidates(provider, catalog(), body(type="movie")))

    assert provider.media_types == {"movie"}
    assert provider.discover_calls[0].params["vote_count.gte"] == 200


def test_tv_only_query_the_tv_endpoint() -> None:
    provider = FakeProvider(
        lambda media_type, params, page: [make_item(1, media_type="tv")]
    )

    run(recommender.mood_candidates(provider, catalog(), body(type="tv")))

    assert provider.media_types == {"tv"}
    assert provider.discover_calls[0].params["vote_count.gte"] == 100


def test_both_returns_at_least_two_of_each_type() -> None:
    movies = [make_item(index, rating=9 - index * 0.1) for index in range(1, 7)]
    shows = [make_item(100 + index, media_type="tv", rating=5 - index * 0.1) for index in range(1, 5)]

    def discover(media_type: str, params: dict[str, Any], page: int) -> list[Any]:
        return movies if media_type == "movie" else shows

    cards = cards_for(FakeProvider(discover), body(type="both"))

    assert len(cards) == 5
    types = [card.media_type.value for card in cards]
    assert types.count("movie") >= 2
    assert types.count("tv") >= 2


def test_both_keeps_rank_order_when_one_type_is_too_small() -> None:
    movies = [make_item(index, rating=8 - index) for index in range(1, 4)]
    shows = [make_item(50, media_type="tv", rating=8.5)]

    def discover(media_type: str, params: dict[str, Any], page: int) -> list[Any]:
        return movies if media_type == "movie" else shows

    cards = cards_for(FakeProvider(discover), body(type="both"))

    # One show cannot satisfy the two-of-each rule, so pure rank order stands.
    assert [card.id for card in cards] == [50, 1, 2, 3]


# -- no repeats ----------------------------------------------------------


def test_seen_titles_are_dropped() -> None:
    items = [make_item(index) for index in range(1, 7)]
    provider = FakeProvider(lambda media_type, params, page: items)

    cards = cards_for(provider, body(seen=["movie:1", "movie:2"]))

    assert [card.id for card in cards] == [3, 4, 5, 6]


def test_movie_and_tv_with_the_same_id_stay_distinct() -> None:
    movie = make_item(1399, media_type="movie", title="Movie 1399")
    show = make_item(1399, media_type="tv", title="Show 1399")

    def discover(media_type: str, params: dict[str, Any], page: int) -> list[Any]:
        return [movie] if media_type == "movie" else [show]

    cards = cards_for(FakeProvider(discover), body(type="both", seen=["movie:1399"]))

    assert len(cards) == 1
    assert cards[0].media_type.value == "tv"
    assert cards[0].title == "Show 1399"


def test_duplicate_ids_across_mood_queries_are_merged() -> None:
    item = make_item(7)
    provider = FakeProvider(lambda media_type, params, page: [item])

    cards = cards_for(provider, body(moods=["happy", "sad", "bored"]))

    assert [card.id for card in cards] == [7]


# -- filters -------------------------------------------------------------


def test_every_filter_becomes_a_tmdb_parameter() -> None:
    provider = FakeProvider(lambda media_type, params, page: [make_item(1)])

    run(
        recommender.mood_candidates(
            provider,
            catalog(),
            body(
                filters={
                    "min_rating": 8,
                    "era": "old",
                    "language": "ko",
                    "excluded_genres": [27, 10765],
                    "time": "medium",
                }
            ),
        )
    )

    params = provider.discover_calls[0].params
    assert params["vote_average.gte"] == 8
    assert params["vote_count.gte"] == 200
    assert params["with_original_language"] == "ko"
    assert params["without_genres"] == "27,10765"
    assert params["primary_release_date.lte"] == "1999-12-31"
    assert params["with_runtime.gte"] == 101
    assert params["with_runtime.lte"] == 140


def test_18_plus_discover_parameters_use_mature_us_ratings() -> None:
    filters = body(filters={"age_18_plus": True}).filters

    movie_params = recommender.filter_params(filters, "movie")
    tv_params = recommender.filter_params(filters, "tv")

    assert movie_params["certification_country"] == "US"
    assert movie_params["certification.gte"] == "R"
    assert tv_params["certification_country"] == "US"
    assert tv_params["certification.gte"] == "TV-MA"


def test_actor_filter_becomes_tmdb_cast_parameter() -> None:
    filters = body(filters={"actor_id": 287, "actor_name": "Brad Pitt"}).filters

    assert recommender.filter_params(filters, "movie")["with_cast"] == "287"


def test_18_plus_filter_uses_mature_certification_for_each_media_type() -> None:
    provider = FakeProvider(lambda media_type, params, page: [make_item(1, media_type=media_type)])

    run(
        recommender.mood_candidates(
            provider,
            catalog(),
            body(type="both", filters={"age_18_plus": True}),
        )
    )

    movie_call = next(call for call in provider.discover_calls if call.media_type == "movie")
    tv_call = next(call for call in provider.discover_calls if call.media_type == "tv")
    assert movie_call.params["certification_country"] == "US"
    assert movie_call.params["certification.gte"] == "R"
    assert tv_call.params["certification_country"] == "US"
    assert tv_call.params["certification.gte"] == "TV-MA"


def test_tv_uses_first_air_date_and_never_runtime() -> None:
    provider = FakeProvider(lambda media_type, params, page: [make_item(1, media_type="tv")])

    run(
        recommender.mood_candidates(
            provider,
            catalog(),
            body(type="both", filters={"era": "recent", "time": "short"}),
        )
    )

    movie_call = next(c for c in provider.discover_calls if c.media_type == "movie")
    tv_call = next(c for c in provider.discover_calls if c.media_type == "tv")

    assert movie_call.params["primary_release_date.gte"] == "2000-01-01"
    assert movie_call.params["with_runtime.lte"] == 100
    assert tv_call.params["first_air_date.gte"] == "2000-01-01"
    assert "with_runtime.gte" not in tv_call.params
    assert "with_runtime.lte" not in tv_call.params


@pytest.mark.parametrize(
    ("bucket", "gte", "lte"),
    [("short", None, 100), ("medium", 101, 140), ("long", 141, None)],
)
def test_runtime_buckets(bucket: str, gte: int | None, lte: int | None) -> None:
    provider = FakeProvider(lambda media_type, params, page: [make_item(1)])

    run(
        recommender.mood_candidates(
            provider, catalog(), body(filters={"time": bucket})
        )
    )

    params = provider.discover_calls[0].params
    assert params.get("with_runtime.gte") == gte
    assert params.get("with_runtime.lte") == lte


def test_sort_order_comes_from_the_mood() -> None:
    real = catalog()
    happy = real.moods["happy"]
    custom = MoodCatalog(
        moods={**real.moods, "happy": replace(happy, sort_by_movie="vote_average.desc")}
    )
    provider = FakeProvider(lambda media_type, params, page: [make_item(1)])

    run(recommender.mood_candidates(provider, custom, body()))

    assert provider.discover_calls[0].params["sort_by"] == "vote_average.desc"


def test_genres_are_or_joined() -> None:
    provider = FakeProvider(lambda media_type, params, page: [make_item(1)])

    run(recommender.mood_candidates(provider, catalog(), body()))

    # happy movies: comedy | family | adventure | animation
    assert provider.discover_calls[0].params["with_genres"] == "35|10751|12|16"


# -- pagination and the fallback ladder ---------------------------------


def test_pages_two_and_three_are_fetched_when_page_one_is_short() -> None:
    def discover(media_type: str, params: dict[str, Any], page: int) -> list[Any]:
        return [make_item(page * 10 + offset) for offset in (1, 2)]

    provider = FakeProvider(discover)

    cards = cards_for(provider, body())

    assert provider.pages == [1, 2, 3]
    assert len(cards) == 5


def test_no_pagination_when_page_one_is_enough() -> None:
    items = [make_item(index) for index in range(1, 9)]
    provider = FakeProvider(lambda media_type, params, page: items)

    cards_for(provider, body())

    assert provider.pages == [1]


def test_ladder_drops_language_and_era_before_the_rating_floor() -> None:
    def discover(media_type: str, params: dict[str, Any], page: int) -> list[Any]:
        if "with_original_language" in params or any(
            key.startswith("primary_release_date") for key in params
        ):
            return []
        return [make_item(index) for index in range(1, 7)]

    provider = FakeProvider(discover)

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
    # The rating floor survives this step; it is dropped only afterwards.
    assert relaxing_call.params["vote_average.gte"] == 8


def test_ladder_drops_the_rating_floor_last() -> None:
    item = make_item(1)

    def discover(media_type: str, params: dict[str, Any], page: int) -> list[Any]:
        if "vote_average.gte" in params or "vote_count.gte" in params:
            return []
        return [item]

    provider = FakeProvider(discover)

    cards = cards_for(
        provider,
        body(filters={"language": "ko", "era": "old", "min_rating": 8}),
    )

    assert [card.id for card in cards] == [1]
    last = provider.discover_calls[-1]
    assert "vote_average.gte" not in last.params
    assert "vote_count.gte" not in last.params
    assert "with_original_language" not in last.params
    assert "without_genres" not in last.params


def test_ladder_keeps_the_excluded_genres() -> None:
    item = make_item(1)

    def discover(media_type: str, params: dict[str, Any], page: int) -> list[Any]:
        return [item] if params.get("sort_by") == "popularity.desc" else []

    provider = FakeProvider(discover)

    cards = cards_for(provider, body(filters={"excluded_genres": [27]}))

    assert cards
    assert all(call.params.get("without_genres") == "27" for call in provider.discover_calls)


def test_empty_pool_returns_no_cards() -> None:
    provider = FakeProvider(lambda media_type, params, page: [])

    cards = cards_for(provider, body())

    assert cards == []


def test_ladder_uses_the_union_of_mood_genres() -> None:
    # happy (35,10751,12,16) then sad (18,10749), de-duplicated in order.
    union = "35|10751|12|16|18|10749"

    def discover(media_type: str, params: dict[str, Any], page: int) -> list[Any]:
        if params.get("with_genres") != union:
            return []
        return [make_item(index) for index in range(1, 7)]

    provider = FakeProvider(discover)

    cards = cards_for(provider, body(moods=["happy", "sad"]))

    assert len(cards) == 5
    ladder_calls = [
        call
        for call in provider.discover_calls
        if call.params.get("with_genres") == union
    ]
    assert ladder_calls
    assert ladder_calls[0].params["sort_by"] == "popularity.desc"


# -- keyword queries -----------------------------------------------------


def test_keyword_query_is_added_when_a_mood_defines_keywords() -> None:
    real = catalog()
    happy = replace(real.moods["happy"], keyword_ids=(1234, 5678))
    custom = MoodCatalog(moods={**real.moods, "happy": happy})
    provider = FakeProvider(lambda media_type, params, page: [])

    run(recommender.mood_candidates(provider, custom, body()))

    keyword_calls = [
        call for call in provider.discover_calls if "with_keywords" in call.params
    ]
    assert keyword_calls
    assert keyword_calls[0].params["with_keywords"] == "1234|5678"
    assert "with_genres" not in keyword_calls[0].params


def test_no_keyword_query_when_the_mood_has_none() -> None:
    provider = FakeProvider(lambda media_type, params, page: [])

    run(recommender.mood_candidates(provider, catalog(), body(moods=["happy", "sad"])))

    assert not any("with_keywords" in call.params for call in provider.discover_calls)


# -- card payload --------------------------------------------------------


def test_card_payload_has_every_field() -> None:
    item = make_item(
        42,
        title="فيلم",
        year=2019,
        rating=8.06,
        genre_ids=(35, 10751),
        overview="ملخص عربي",
        poster_path="/poster.jpg",
    )
    provider = FakeProvider(lambda media_type, params, page: [item])

    card = cards_for(provider, body())[0]

    assert card.id == 42
    assert card.media_type.value == "movie"
    assert card.title == "فيلم"
    assert card.year == 2019
    assert card.rating == 8.1
    assert card.poster_url == "https://image.tmdb.org/t/p/w500/poster.jpg"
    assert card.overview == "ملخص عربي"
    assert card.genres == ["كوميدي", "عائلي"]


def test_card_without_a_poster_has_a_null_url() -> None:
    provider = FakeProvider(lambda media_type, params, page: [make_item(1, poster_path=None)])

    assert cards_for(provider, body())[0].poster_url is None


def test_why_line_uses_the_mood_template_and_shared_genres() -> None:
    item = make_item(1, genre_ids=(35, 10751))
    provider = FakeProvider(lambda media_type, params, page: [item])

    card = cards_for(provider, body())[0]

    assert card.why == "لأنك عايز تحس إنك مبسوط: كوميدي، عائلي"


def test_why_line_in_english() -> None:
    item = make_item(1, genre_ids=(35,))
    provider = FakeProvider(lambda media_type, params, page: [item])

    card = cards_for(provider, body(), language="en")[0]

    assert card.why == "Because you want to feel good: Comedy"


def test_why_line_falls_back_to_the_mood_name_without_a_genre_list() -> None:
    item = make_item(1, genre_ids=(35,))
    provider = FakeProvider(
        lambda media_type, params, page: [item],
        genre_maps=ProviderError("genre list is down"),
    )

    card = cards_for(provider, body())[0]

    assert card.genres == []
    assert "مبسوط" in card.why


def test_english_text_fallback_is_applied_to_the_card() -> None:
    item = make_item(1, title="", overview="")
    provider = FakeProvider(
        lambda media_type, params, page: [item],
        fallback=lambda items: [
            replace(each, title="English title", overview="English overview")
            for each in items
        ],
    )

    card = cards_for(provider, body())[0]

    assert card.title == "English title"
    assert card.overview == "English overview"


def test_card_falls_back_to_the_original_title() -> None:
    item = make_item(1, title="", original_title="Original title")
    provider = FakeProvider(lambda media_type, params, page: [item])

    assert cards_for(provider, body())[0].title == "Original title"


# -- surprise ------------------------------------------------------------


def test_surprise_returns_exactly_one_card() -> None:
    items = [make_item(index) for index in range(1, 9)]
    provider = FakeProvider(lambda media_type, params, page: items)

    cards = cards_for(provider, body(), rng=random.Random(0))

    assert len(cards) == 1


def test_surprise_picks_from_the_ranked_pool() -> None:
    items = [make_item(index) for index in range(1, 9)]
    provider = FakeProvider(lambda media_type, params, page: items)

    cards = cards_for(provider, body(), rng=random.Random(3))

    assert cards[0].id in {item.tmdb_id for item in items}


def test_surprise_respects_the_seen_list() -> None:
    items = [make_item(index) for index in range(1, 4)]
    provider = FakeProvider(lambda media_type, params, page: items)

    card = cards_for(
        provider, body(seen=["movie:1", "movie:2"]), rng=random.Random(1)
    )[0]

    assert card.id == 3


def test_surprise_builds_the_same_pool_as_recommend() -> None:
    items = [make_item(index) for index in range(1, 9)]

    def first_call_target() -> int:
        provider = FakeProvider(lambda media_type, params, page: items)
        run(recommender.mood_candidates(provider, catalog(), body()))
        return len(provider.discover_calls)

    provider = FakeProvider(lambda media_type, params, page: items)
    cards_for(provider, body(), rng=random.Random(0))

    assert len(provider.discover_calls) == first_call_target()
