"""Tests for the request schemas and their allow-lists."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from film_el_sahra.config import ALLOWED_LANGUAGES, SEEN_IDS_MAX
from film_el_sahra.schemas import (
    FILTERABLE_GENRE_IDS,
    LanguageCode,
    RecommendRequest,
    SearchQuery,
    SimilarRequest,
)


def _errors(model: type, payload: Any) -> list[dict[str, Any]]:
    with pytest.raises(ValidationError) as excinfo:
        model.model_validate(payload)  # type: ignore[attr-defined]
    return excinfo.value.errors()


def _body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"type": "movie", "moods": ["happy"]}
    body.update(overrides)
    return body


def _fields(model: Any, errors: list[dict[str, Any]]) -> set[str]:
    return {str(part) for error in errors for part in error["loc"]}


# -- valid input ---------------------------------------------------------


def test_minimal_mood_request_is_accepted() -> None:
    request = RecommendRequest.model_validate(_body())

    assert request.type.value == "movie"
    assert request.moods == ["happy"]
    assert request.filters.min_rating is None
    assert request.filters.exclude_18_plus is False
    assert request.filters.era.value == "any"
    assert request.filters.language.value == "any"
    assert request.filters.included_genres == []
    assert request.filters.time is None
    assert request.seen == []


@pytest.mark.parametrize("count", [1, 2, 3])
def test_one_to_three_moods_are_accepted(count: int) -> None:
    moods = ["happy", "sad", "romantic"][:count]

    request = RecommendRequest.model_validate(_body(moods=moods))

    assert request.moods == moods


@pytest.mark.parametrize(
    ("mood", "genre"), [("happy", 35), ("romantic", 10749), ("want_a_thrill", 53)]
)
def test_every_documented_mood_is_accepted(mood: str, genre: int) -> None:
    request = RecommendRequest.model_validate(_body(moods=[mood]))

    assert request.moods == [mood]
    assert genre in FILTERABLE_GENRE_IDS


@pytest.mark.parametrize("media_type", ["movie", "tv", "both"])
def test_every_type_is_accepted(media_type: str) -> None:
    assert RecommendRequest.model_validate(_body(type=media_type)).type.value == (
        media_type
    )


def test_full_filter_set_is_accepted() -> None:
    request = RecommendRequest.model_validate(
        _body(
            type="both",
            filters={
                "min_rating": 7,
                "era": "recent",
                "language": "ko",
                "included_genres": [27, 10765],
                "time": "medium",
            },
            seen=["movie:550", "tv:1399"],
        )
    )

    assert request.filters.min_rating == 7
    assert request.filters.era.value == "recent"
    assert request.filters.language.value == "ko"
    assert request.filters.included_genres == [27, 10765]
    assert request.filters.time.value == "medium"
    assert request.seen == ["movie:550", "tv:1399"]


def test_same_number_for_a_movie_and_a_tv_show_stays_distinct() -> None:
    request = RecommendRequest.model_validate(_body(seen=["movie:1399", "tv:1399"]))

    assert request.seen == ["movie:1399", "tv:1399"]


def test_language_enum_matches_the_config_allow_list() -> None:
    assert [code.value for code in LanguageCode if code.value != "any"] == list(
        ALLOWED_LANGUAGES
    )


# -- rejected moods -----------------------------------------------------


def test_four_moods_are_rejected() -> None:
    errors = _errors(RecommendRequest, _body(moods=["happy", "sad", "bored", "curious"]))

    assert "moods" in _fields(RecommendRequest, errors)


def test_zero_moods_are_rejected() -> None:
    errors = _errors(RecommendRequest, _body(moods=[]))

    assert "moods" in _fields(RecommendRequest, errors)


def test_unknown_mood_is_rejected() -> None:
    errors = _errors(RecommendRequest, _body(moods=["ecstatic"]))

    assert "moods" in _fields(RecommendRequest, errors)
    assert "happy" in errors[0]["msg"]


def test_repeated_mood_is_rejected() -> None:
    errors = _errors(RecommendRequest, _body(moods=["happy", "happy"]))

    assert "repeat" in errors[0]["msg"]


def test_unknown_type_is_rejected() -> None:
    errors = _errors(RecommendRequest, _body(type="documentary"))

    assert "type" in _fields(RecommendRequest, errors)


# -- rejected filters ---------------------------------------------------


@pytest.mark.parametrize("rating", [5, 9, 7.5, "high", True])
def test_unknown_min_rating_is_rejected(rating: Any) -> None:
    errors = _errors(
        RecommendRequest, _body(filters={"min_rating": rating})
    )

    assert "min_rating" in _fields(RecommendRequest, errors)


@pytest.mark.parametrize("rating", [6, 7, 8])
def test_documented_min_rating_presets_are_accepted(rating: int) -> None:
    request = RecommendRequest.model_validate(_body(filters={"min_rating": rating}))

    assert request.filters.min_rating == rating


def test_18_plus_filter_requires_a_boolean() -> None:
    request = RecommendRequest.model_validate(
        _body(filters={"exclude_18_plus": True})
    )

    assert request.filters.exclude_18_plus is True


@pytest.mark.parametrize("value", ["true", 1, None])
def test_18_plus_filter_rejects_non_boolean_values(value: Any) -> None:
    errors = _errors(RecommendRequest, _body(filters={"exclude_18_plus": value}))

    assert "exclude_18_plus" in _fields(RecommendRequest, errors)


def test_unknown_era_is_rejected() -> None:
    errors = _errors(RecommendRequest, _body(filters={"era": "classic"}))

    assert "era" in _fields(RecommendRequest, errors)


def test_unknown_language_is_rejected() -> None:
    errors = _errors(RecommendRequest, _body(filters={"language": "de"}))

    assert "language" in _fields(RecommendRequest, errors)


@pytest.mark.parametrize("code", [*ALLOWED_LANGUAGES, "any"])
def test_documented_languages_are_accepted(code: str) -> None:
    request = RecommendRequest.model_validate(_body(filters={"language": code}))

    assert request.filters.language.value == code


def test_unknown_time_bucket_is_rejected() -> None:
    errors = _errors(RecommendRequest, _body(filters={"time": "epic"}))

    assert "time" in _fields(RecommendRequest, errors)


def test_time_bucket_is_accepted_for_movies_and_both() -> None:
    for media_type in ("movie", "both"):
        request = RecommendRequest.model_validate(
            _body(type=media_type, filters={"time": "short"})
        )
        assert request.filters.time.value == "short"


def test_time_bucket_is_rejected_for_tv() -> None:
    errors = _errors(RecommendRequest, _body(type="tv", filters={"time": "short"}))

    assert "only available" in errors[0]["msg"]


def test_actor_filter_cannot_be_combined_with_runtime_filter() -> None:
    errors = _errors(
        RecommendRequest,
        _body(filters={"actor_id": 287, "actor_name": "Brad Pitt", "time": "short"}),
    )

    assert "unavailable when an actor filter is selected" in errors[0]["msg"]


def test_unknown_excluded_genre_is_rejected() -> None:
    errors = _errors(
        RecommendRequest, _body(filters={"included_genres": [999_999]})
    )

    assert "included_genres" in _fields(RecommendRequest, errors)


def test_duplicate_excluded_genre_is_rejected() -> None:
    errors = _errors(RecommendRequest, _body(filters={"included_genres": [27, 27]}))

    assert "included_genres" in _fields(RecommendRequest, errors)


def test_genre_given_as_a_string_is_rejected() -> None:
    errors = _errors(RecommendRequest, _body(filters={"included_genres": ["27"]}))

    assert "included_genres" in _fields(RecommendRequest, errors)


def test_sorting_cannot_be_requested() -> None:
    # Sorting is decided by the mood, never by the client.
    errors = _errors(RecommendRequest, _body(sort="vote_average.desc"))

    assert errors[0]["type"] == "extra_forbidden"


def test_sorting_inside_filters_is_rejected() -> None:
    errors = _errors(RecommendRequest, _body(filters={"order": "desc"}))

    assert errors[0]["type"] == "extra_forbidden"


# -- seen ids -----------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        "123",
        "",
        "movie:",
        ":123",
        "movie:0",
        "movie:0123",
        "movie:abc",
        "MOVIE:12",
        "movie:12345678901",
        " tv:12",
        "movie:12 ",
        "film:12",
    ],
)
def test_bad_seen_id_is_rejected(bad: str) -> None:
    errors = _errors(RecommendRequest, _body(seen=[bad]))

    assert "seen" in _fields(RecommendRequest, errors)


def test_seen_ids_are_capped_at_300() -> None:
    accepted = [f"movie:{index}" for index in range(1, SEEN_IDS_MAX + 1)]
    rejected = [f"movie:{index}" for index in range(1, SEEN_IDS_MAX + 2)]

    assert len(
        RecommendRequest.model_validate(_body(seen=accepted)).seen
    ) == SEEN_IDS_MAX

    errors = _errors(RecommendRequest, _body(seen=rejected))
    assert "seen" in _fields(RecommendRequest, errors)


# -- search query -------------------------------------------------------


@pytest.mark.parametrize("query", ["ab", "dark", "a" * 100, "  dark  ", "فيلم"])
def test_valid_search_query_is_accepted(query: str) -> None:
    assert SearchQuery.model_validate({"q": query}).q


def test_search_query_is_trimmed() -> None:
    assert SearchQuery.model_validate({"q": "  dark knight  "}).q == "dark knight"


@pytest.mark.parametrize("query", ["a", "", "   ", "a" * 101, "  a  "])
def test_short_or_long_search_query_is_rejected(query: str) -> None:
    with pytest.raises(ValidationError):
        SearchQuery.model_validate({"q": query})


def test_search_rejects_unknown_parameters() -> None:
    with pytest.raises(ValidationError):
        SearchQuery.model_validate({"q": "dark", "page": 2})


# -- similar request -----------------------------------------------------


def _similar(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "source_id": 550,
        "source_type": "movie",
        "type": "movie",
    }
    body.update(overrides)
    return body


def test_minimal_similar_request_is_accepted() -> None:
    request = SimilarRequest.model_validate(_similar())

    assert request.source_id == 550
    assert request.source_type.value == "movie"
    assert request.type.value == "movie"
    assert request.filters.min_rating is None
    assert request.seen == []
    assert request.surprise is False


def test_full_similar_request_is_accepted() -> None:
    request = SimilarRequest.model_validate(
        _similar(
            source_type="tv",
            type="both",
            filters={"min_rating": 8, "era": "recent", "included_genres": [27]},
            seen=["movie:1"],
            surprise=True,
        )
    )

    assert request.source_type.value == "tv"
    assert request.type.value == "both"
    assert request.filters.min_rating == 8
    assert request.seen == ["movie:1"]
    assert request.surprise is True


def test_source_type_cannot_be_both() -> None:
    errors = _errors(SimilarRequest, _similar(source_type="both"))

    assert "source_type" in _fields(SimilarRequest, errors)


def test_source_type_is_required() -> None:
    body = _similar()
    body.pop("source_type")

    assert "source_type" in _fields(SimilarRequest, _errors(SimilarRequest, body))


@pytest.mark.parametrize("source_id", [0, -1, "550", 1.5, True, 10**10])
def test_bad_source_id_is_rejected(source_id: Any) -> None:
    errors = _errors(SimilarRequest, _similar(source_id=source_id))

    assert "source_id" in _fields(SimilarRequest, errors)


def test_ten_digit_source_id_is_accepted() -> None:
    request = SimilarRequest.model_validate(_similar(source_id=9_999_999_999))

    assert request.source_id == 9_999_999_999


@pytest.mark.parametrize("flag", ["true", 1, "yes", None])
def test_surprise_must_be_a_real_boolean(flag: Any) -> None:
    errors = _errors(SimilarRequest, _similar(surprise=flag))

    assert "surprise" in _fields(SimilarRequest, errors)


@pytest.mark.parametrize("media_type", ["movie", "tv", "both"])
def test_every_result_type_is_accepted_for_similar(media_type: str) -> None:
    assert (
        SimilarRequest.model_validate(_similar(type=media_type)).type.value
        == media_type
    )


def test_similar_rejects_time_for_tv() -> None:
    errors = _errors(
        SimilarRequest, _similar(type="tv", filters={"time": "short"})
    )

    assert "only available" in errors[0]["msg"]


def test_similar_rejects_unknown_fields() -> None:
    errors = _errors(SimilarRequest, _similar(page=2))

    assert errors[0]["type"] == "extra_forbidden"


def test_similar_rejects_a_bad_seen_id() -> None:
    errors = _errors(SimilarRequest, _similar(seen=["550"]))

    assert "seen" in _fields(SimilarRequest, errors)
