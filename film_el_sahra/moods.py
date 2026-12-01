"""Load and validate ``moods.json`` once at startup.

The JSON file is the only place mood behaviour is defined: genres per media
type, keyword IDs, sort order per media type, ranking weight, and the
"why this matches" sentence templates. Editing the file is enough to change a
mood; no code change is needed.

The genre and sort IDs below are the official TMDB lists, so a typo in
``moods.json`` fails loudly at startup instead of producing a query that
silently returns nothing.

Sources (fetched 2026-12-01):
    https://developer.themoviedb.org/reference/genre-movie-list
    https://developer.themoviedb.org/reference/genre-tv-list
    https://developer.themoviedb.org/reference/discover-movie
    https://developer.themoviedb.org/reference/discover-tv
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

MOODS_PATH = Path(__file__).with_name("moods.json")

# Display order used by the UI later.
EXPECTED_MOOD_IDS: tuple[str, ...] = (
    "happy",
    "sad",
    "stressed",
    "bored",
    "romantic",
    "adventurous",
    "curious",
    "want_to_laugh",
    "want_a_thrill",
)

MOVIE_GENRE_IDS: frozenset[int] = frozenset(
    {
        28,  # Action
        12,  # Adventure
        16,  # Animation
        35,  # Comedy
        80,  # Crime
        99,  # Documentary
        18,  # Drama
        10751,  # Family
        14,  # Fantasy
        36,  # History
        27,  # Horror
        10402,  # Music
        9648,  # Mystery
        10749,  # Romance
        878,  # Science Fiction
        10770,  # TV Movie
        53,  # Thriller
        10752,  # War
        37,  # Western
    }
)

TV_GENRE_IDS: frozenset[int] = frozenset(
    {
        10759,  # Action & Adventure
        16,  # Animation
        35,  # Comedy
        80,  # Crime
        99,  # Documentary
        18,  # Drama
        10751,  # Family
        10762,  # Kids
        9648,  # Mystery
        10763,  # News
        10764,  # Reality
        10765,  # Sci-Fi & Fantasy
        10766,  # Soap
        10767,  # Talk
        10768,  # War & Politics
        37,  # Western
    }
)

# `discover/movie` sort_by options, per the official reference docs.
MOVIE_SORT_OPTIONS: frozenset[str] = frozenset(
    {
        "original_title.asc",
        "original_title.desc",
        "popularity.asc",
        "popularity.desc",
        "revenue.asc",
        "revenue.desc",
        "primary_release_date.asc",
        "primary_release_date.desc",
        "title.asc",
        "title.desc",
        "vote_average.asc",
        "vote_average.desc",
        "vote_count.asc",
        "vote_count.desc",
    }
)

# `discover/tv` sort_by options, per the official reference docs.
TV_SORT_OPTIONS: frozenset[str] = frozenset(
    {
        "first_air_date.asc",
        "first_air_date.desc",
        "name.asc",
        "name.desc",
        "original_name.asc",
        "original_name.desc",
        "popularity.asc",
        "popularity.desc",
        "vote_average.asc",
        "vote_average.desc",
        "vote_count.asc",
        "vote_count.desc",
    }
)

MOOD_FIELDS: frozenset[str] = frozenset(
    {
        "id",
        "name_ar",
        "name_en",
        "movie_genre_ids",
        "tv_genre_ids",
        "keyword_ids",
        "sort_by_movie",
        "sort_by_tv",
        "weight",
        "why_en",
        "why_ar",
    }
)

GENRES_PLACEHOLDER = "{genres}"


class MoodConfigError(RuntimeError):
    """Raised when ``moods.json`` is missing, unreadable or invalid."""


@dataclass(frozen=True, slots=True)
class Mood:
    """One validated mood. Genre/sort IDs are already checked against TMDB."""

    id: str
    name_ar: str
    name_en: str
    movie_genre_ids: tuple[int, ...]
    tv_genre_ids: tuple[int, ...]
    keyword_ids: tuple[int, ...]
    sort_by_movie: str
    sort_by_tv: str
    weight: float
    why_en: str
    why_ar: str


@dataclass(frozen=True, slots=True)
class MoodCatalog:
    """All moods, keyed by id, in the display order from the file."""

    moods: dict[str, Mood]

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(self.moods)

    def get(self, mood_id: str) -> Mood | None:
        return self.moods.get(mood_id)


def _error(where: str, message: str) -> MoodConfigError:
    return MoodConfigError(f"Invalid moods.json ({where}): {message}")


def _require_text(data: dict[str, Any], key: str, where: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise _error(where, f"'{key}' must be a non-empty string.")
    return value.strip()


def _require_id_list(
    data: dict[str, Any],
    key: str,
    where: str,
    allowed: frozenset[int] | None,
    label: str,
    allow_empty: bool,
) -> tuple[int, ...]:
    value = data.get(key)
    if not isinstance(value, list):
        raise _error(where, f"'{key}' must be a list of TMDB {label} IDs.")
    if not value and not allow_empty:
        raise _error(where, f"'{key}' must contain at least one TMDB {label} ID.")

    ids: list[int] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int) or item <= 0:
            raise _error(
                where,
                f"'{key}' contains {item!r}, which is not a positive integer ID.",
            )
        if allowed is not None and item not in allowed:
            raise _error(
                where,
                f"'{key}' contains {item}, which is not a current TMDB {label} ID.",
            )
        if item in ids:
            raise _error(where, f"'{key}' contains {item} more than once.")
        ids.append(item)
    return tuple(ids)


def _require_sort(
    data: dict[str, Any], key: str, where: str, allowed: frozenset[str]
) -> str:
    value = data.get(key)
    if not isinstance(value, str) or value not in allowed:
        raise _error(
            where,
            f"'{key}' must be one of: {', '.join(sorted(allowed))}.",
        )
    return value


def _require_weight(data: dict[str, Any], where: str) -> float:
    value = data.get("weight")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise _error(where, "'weight' must be a number greater than 0.")
    return float(value)


def _require_why_template(data: dict[str, Any], key: str, where: str) -> str:
    value = _require_text(data, key, where)
    if GENRES_PLACEHOLDER not in value:
        raise _error(where, f"'{key}' must contain the placeholder {GENRES_PLACEHOLDER}.")
    return value


def _parse_mood(raw: Any, index: int) -> Mood:
    if not isinstance(raw, dict):
        raise MoodConfigError(f"Invalid moods.json: mood #{index} must be an object.")

    mood_id = raw.get("id")
    if not isinstance(mood_id, str) or not mood_id.strip():
        raise MoodConfigError(f"Invalid moods.json: mood #{index} has no string 'id'.")
    mood_id = mood_id.strip()
    where = f"mood '{mood_id}'"

    unknown = set(raw) - MOOD_FIELDS
    if unknown:
        raise _error(where, f"unknown field(s): {', '.join(sorted(unknown))}.")
    missing = MOOD_FIELDS - set(raw)
    if missing:
        raise _error(where, f"missing field(s): {', '.join(sorted(missing))}.")

    return Mood(
        id=mood_id,
        name_ar=_require_text(raw, "name_ar", where),
        name_en=_require_text(raw, "name_en", where),
        movie_genre_ids=_require_id_list(
            raw, "movie_genre_ids", where, MOVIE_GENRE_IDS, "movie genre", False
        ),
        tv_genre_ids=_require_id_list(
            raw, "tv_genre_ids", where, TV_GENRE_IDS, "TV genre", False
        ),
        keyword_ids=_require_id_list(
            raw, "keyword_ids", where, None, "keyword", True
        ),
        sort_by_movie=_require_sort(raw, "sort_by_movie", where, MOVIE_SORT_OPTIONS),
        sort_by_tv=_require_sort(raw, "sort_by_tv", where, TV_SORT_OPTIONS),
        weight=_require_weight(raw, where),
        why_en=_require_why_template(raw, "why_en", where),
        why_ar=_require_why_template(raw, "why_ar", where),
    )


def _parse_catalog(raw: Any) -> MoodCatalog:
    if not isinstance(raw, dict) or not isinstance(raw.get("moods"), list):
        raise MoodConfigError(
            "Invalid moods.json: the top level must be an object with a 'moods' list."
        )
    unknown = set(raw) - {"moods"}
    if unknown:
        raise MoodConfigError(
            f"Invalid moods.json: unknown top-level field(s): {', '.join(sorted(unknown))}."
        )

    moods: dict[str, Mood] = {}
    for index, item in enumerate(raw["moods"]):
        mood = _parse_mood(item, index)
        if mood.id in moods:
            raise _error(f"mood '{mood.id}'", "duplicate mood id.")
        moods[mood.id] = mood

    missing = [mood_id for mood_id in EXPECTED_MOOD_IDS if mood_id not in moods]
    extra = [mood_id for mood_id in moods if mood_id not in EXPECTED_MOOD_IDS]
    if missing or extra:
        details = []
        if missing:
            details.append(f"missing: {', '.join(missing)}")
        if extra:
            details.append(f"unknown: {', '.join(extra)}")
        raise MoodConfigError(
            "Invalid moods.json: expected the 9 moods "
            f"({', '.join(EXPECTED_MOOD_IDS)}); {'; '.join(details)}."
        )

    return MoodCatalog(moods=moods)


def load_moods(path: Path | None = None) -> MoodCatalog:
    """Read and validate a moods file. Raises ``MoodConfigError`` if invalid."""

    moods_path = MOODS_PATH if path is None else Path(path)
    try:
        text = moods_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise MoodConfigError(
            f"Cannot read moods file at {moods_path}: {exc.strerror or 'unknown error'}."
        ) from None

    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise MoodConfigError(
            f"moods.json is not valid JSON ({moods_path.name}, "
            f"line {exc.lineno}, column {exc.colno})."
        ) from None

    return _parse_catalog(raw)


@lru_cache(maxsize=1)
def get_moods() -> MoodCatalog:
    """Return the validated mood catalog, loaded once per process."""

    return load_moods()
