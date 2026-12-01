"""Tests for the cross-media genre translation used by same-vibe mode."""

from __future__ import annotations

import pytest

from film_el_sahra.genres import (
    MOVIE_TO_TV,
    TV_TO_MOVIE,
    translate_genres,
)
from film_el_sahra.moods import MOVIE_GENRE_IDS, TV_GENRE_IDS


def test_same_type_keeps_the_ids_in_order_and_deduplicates() -> None:
    assert translate_genres((35, 18, 35), from_type="movie", to_type="movie") == (
        35,
        18,
    )


@pytest.mark.parametrize(
    ("genre_id", "expected"),
    [
        (12, (10759,)),  # Adventure
        (28, (10759,)),  # Action
        (14, (10765,)),  # Fantasy
        (878, (10765,)),  # Science Fiction
        (27, (9648,)),  # Horror -> Mystery
        (53, (9648,)),  # Thriller -> Mystery
        (35, (35,)),  # Comedy is shared
        (10749, (10766,)),  # Romance -> Soap
    ],
)
def test_movie_genres_translate_to_tv(genre_id: int, expected: tuple[int, ...]) -> None:
    assert (
        translate_genres((genre_id,), from_type="movie", to_type="tv") == expected
    )


@pytest.mark.parametrize(
    ("genre_id", "expected"),
    [
        (10759, (12, 28)),  # Action & Adventure
        (10765, (14, 878)),  # Sci-Fi & Fantasy
        (10766, (10749,)),  # Soap -> Romance
        (10768, (36, 10752)),  # War & Politics
        (10762, (10751,)),  # Kids -> Family
        (35, (35,)),
    ],
)
def test_tv_genres_translate_to_movie(genre_id: int, expected: tuple[int, ...]) -> None:
    assert (
        translate_genres((genre_id,), from_type="tv", to_type="movie") == expected
    )


def test_translation_deduplicates_and_keeps_input_order() -> None:
    # Action and Adventure both become 10759.
    assert translate_genres((28, 18, 12), from_type="movie", to_type="tv") == (
        10759,
        18,
    )


def test_unknown_genre_is_dropped() -> None:
    assert translate_genres((999_999, 35), from_type="movie", to_type="tv") == (35,)


def test_every_movie_genre_can_reach_tv() -> None:
    assert set(MOVIE_TO_TV) == set(MOVIE_GENRE_IDS)


def test_every_tv_genre_can_reach_movies() -> None:
    assert set(TV_TO_MOVIE) == set(TV_GENRE_IDS)


def test_every_movie_target_is_a_real_tv_genre() -> None:
    targets = {genre for ids in MOVIE_TO_TV.values() for genre in ids}
    assert targets <= set(TV_GENRE_IDS)


def test_every_tv_target_is_a_real_movie_genre() -> None:
    targets = {genre for ids in TV_TO_MOVIE.values() for genre in ids}
    assert targets <= set(MOVIE_GENRE_IDS)
