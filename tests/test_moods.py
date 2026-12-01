"""Tests for moods.json and its loader."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from film_el_sahra.moods import (
    EXPECTED_MOOD_IDS,
    MOODS_PATH,
    MOVIE_GENRE_IDS,
    MOVIE_SORT_OPTIONS,
    TV_GENRE_IDS,
    TV_SORT_OPTIONS,
    MoodCatalog,
    MoodConfigError,
    load_moods,
)


@pytest.fixture
def raw_moods() -> dict[str, Any]:
    return json.loads(MOODS_PATH.read_text(encoding="utf-8"))


def _write(tmp_path: Path, data: dict[str, Any]) -> Path:
    path = tmp_path / "moods.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def test_catalog_contains_exactly_the_nine_expected_moods() -> None:
    catalog = load_moods()

    assert isinstance(catalog, MoodCatalog)
    assert len(catalog.moods) == 9
    assert set(catalog.moods) == set(EXPECTED_MOOD_IDS)
    assert catalog.ids == EXPECTED_MOOD_IDS


def test_every_mood_has_all_required_fields() -> None:
    for mood in load_moods().moods.values():
        assert mood.id
        assert mood.name_ar.strip()
        assert mood.name_en.strip()
        assert mood.weight > 0
        assert mood.why_en.strip()
        assert mood.why_ar.strip()


def test_every_mood_has_non_empty_movie_and_tv_genre_ids() -> None:
    for mood in load_moods().moods.values():
        assert mood.movie_genre_ids, f"{mood.id} has no movie genre IDs"
        assert mood.tv_genre_ids, f"{mood.id} has no TV genre IDs"


def test_genre_ids_come_from_the_official_tmdb_lists() -> None:
    for mood in load_moods().moods.values():
        assert set(mood.movie_genre_ids) <= MOVIE_GENRE_IDS
        assert set(mood.tv_genre_ids) <= TV_GENRE_IDS


def test_sort_fields_are_valid_for_their_own_media_type() -> None:
    for mood in load_moods().moods.values():
        assert mood.sort_by_movie in MOVIE_SORT_OPTIONS
        assert mood.sort_by_tv in TV_SORT_OPTIONS


def test_why_templates_contain_the_genres_placeholder() -> None:
    for mood in load_moods().moods.values():
        assert "{genres}" in mood.why_en
        assert "{genres}" in mood.why_ar


def test_missing_field_names_the_mood_and_the_field(
    tmp_path: Path, raw_moods: dict[str, Any]
) -> None:
    del raw_moods["moods"][0]["sort_by_tv"]

    with pytest.raises(MoodConfigError) as excinfo:
        load_moods(_write(tmp_path, raw_moods))

    assert "happy" in str(excinfo.value)
    assert "sort_by_tv" in str(excinfo.value)


def test_empty_genre_list_is_rejected(
    tmp_path: Path, raw_moods: dict[str, Any]
) -> None:
    raw_moods["moods"][0]["tv_genre_ids"] = []

    with pytest.raises(MoodConfigError) as excinfo:
        load_moods(_write(tmp_path, raw_moods))

    assert "tv_genre_ids" in str(excinfo.value)


def test_genre_id_from_the_wrong_media_type_is_rejected(
    tmp_path: Path, raw_moods: dict[str, Any]
) -> None:
    # 10759 is "Action & Adventure" on TV and does not exist for movies.
    raw_moods["moods"][0]["movie_genre_ids"] = [10759]

    with pytest.raises(MoodConfigError) as excinfo:
        load_moods(_write(tmp_path, raw_moods))

    assert "10759" in str(excinfo.value)


def test_sort_option_from_the_wrong_media_type_is_rejected(
    tmp_path: Path, raw_moods: dict[str, Any]
) -> None:
    # revenue.desc exists only for discover/movie.
    raw_moods["moods"][0]["sort_by_tv"] = "revenue.desc"

    with pytest.raises(MoodConfigError) as excinfo:
        load_moods(_write(tmp_path, raw_moods))

    assert "sort_by_tv" in str(excinfo.value)


def test_duplicate_mood_id_is_rejected(
    tmp_path: Path, raw_moods: dict[str, Any]
) -> None:
    raw_moods["moods"][1]["id"] = raw_moods["moods"][0]["id"]

    with pytest.raises(MoodConfigError) as excinfo:
        load_moods(_write(tmp_path, raw_moods))

    assert "duplicate" in str(excinfo.value)


def test_missing_mood_is_rejected(
    tmp_path: Path, raw_moods: dict[str, Any]
) -> None:
    del raw_moods["moods"][0]

    with pytest.raises(MoodConfigError) as excinfo:
        load_moods(_write(tmp_path, raw_moods))

    assert "missing" in str(excinfo.value)
    assert "happy" in str(excinfo.value)


def test_unknown_field_is_rejected(
    tmp_path: Path, raw_moods: dict[str, Any]
) -> None:
    raw_moods["moods"][0]["sort_by"] = "popularity.desc"
    broken = copy.deepcopy(raw_moods)

    with pytest.raises(MoodConfigError) as excinfo:
        load_moods(_write(tmp_path, broken))

    assert "sort_by" in str(excinfo.value)


def test_missing_file_is_reported_clearly(tmp_path: Path) -> None:
    with pytest.raises(MoodConfigError) as excinfo:
        load_moods(tmp_path / "nope.json")

    assert "Cannot read moods file" in str(excinfo.value)
