"""Request models and allow-lists, validated once at the route boundary.

Every field is closed: unknown fields are rejected, moods must exist in
``moods.json``, and every filter value comes from a fixed set. Downstream code
can therefore assume legal input and never has to re-validate.

There is deliberately no sort/order field: sorting is a property of the chosen
mood (``sort_by_movie`` / ``sort_by_tv`` in ``moods.json``), not something the
client can pick.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from film_el_sahra.config import SEEN_ID_PATTERN, SEEN_IDS_MAX
from film_el_sahra.moods import MOVIE_GENRE_IDS, TV_GENRE_IDS, get_moods

# Genre IDs the "include genres" picker can use: the union of the official
# movie and TV lists, so a TV-only genre such as 10765 is valid too.
FILTERABLE_GENRE_IDS: frozenset[int] = MOVIE_GENRE_IDS | TV_GENRE_IDS
FILTERABLE_GENRES_MAX = len(FILTERABLE_GENRE_IDS)

# Mood IDs are short ASCII slugs from moods.json.
MOOD_ID_MAX_LENGTH = 40

SeenId = Annotated[str, StringConstraints(pattern=SEEN_ID_PATTERN)]
MoodId = Annotated[str, StringConstraints(min_length=1, max_length=MOOD_ID_MAX_LENGTH)]
GenreId = Annotated[int, Field(strict=True, gt=0)]
UILanguage = Literal["ar", "en"]


class MediaType(StrEnum):
    """What the user wants to watch."""

    MOVIE = "movie"
    TV = "tv"
    BOTH = "both"


class Era(StrEnum):
    """Release era. ``old`` is before 2000, ``recent`` is 2000 and later."""

    ANY = "any"
    OLD = "old"
    RECENT = "recent"


class LanguageCode(StrEnum):
    """Original-language allow-list, plus ``any``."""

    ANY = "any"
    AR = "ar"
    EN = "en"
    KO = "ko"
    TR = "tr"
    HI = "hi"
    ES = "es"
    FR = "fr"
    JA = "ja"


class TimeBucket(StrEnum):
    """Movie runtime buckets. TV has no time filter."""

    SHORT = "short"
    MEDIUM = "medium"
    LONG = "long"


class Filters(BaseModel):
    """The optional filters from the PRD, section 5.3."""

    model_config = ConfigDict(extra="forbid")

    min_rating: Literal[6, 7, 8] | None = None
    exclude_18_plus: Annotated[bool, Field(strict=True)] = False
    era: Era = Era.ANY
    language: LanguageCode = LanguageCode.ANY
    included_genres: list[GenreId] = Field(
        default_factory=list, max_length=FILTERABLE_GENRES_MAX
    )
    time: TimeBucket | None = None
    actor_id: Annotated[int, Field(strict=True, gt=0, le=9_999_999_999)] | None = None
    actor_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)] | None = None

    @field_validator("included_genres")
    @classmethod
    def _known_genres_only(cls, value: list[int]) -> list[int]:
        unknown = [genre for genre in value if genre not in FILTERABLE_GENRE_IDS]
        if unknown:
            raise ValueError(
                "included_genres must be TMDB genre IDs from the official "
                "movie and TV lists."
            )
        if len(set(value)) != len(value):
            raise ValueError("included_genres must not repeat a genre.")
        return value

    @model_validator(mode="after")
    def _actor_id_and_name_are_paired(self) -> Filters:
        if (self.actor_id is None) != (self.actor_name is None):
            raise ValueError("actor_id and actor_name must be provided together.")
        if self.actor_id is not None and self.time is not None:
            raise ValueError("filters.time is unavailable when an actor filter is selected.")
        return self


class RecommendRequest(BaseModel):
    """Body shared by ``POST /recommend`` and ``POST /surprise``."""

    model_config = ConfigDict(extra="forbid")

    type: MediaType
    moods: list[MoodId] = Field(min_length=1, max_length=3)
    filters: Filters = Field(default_factory=Filters)
    seen: list[SeenId] = Field(default_factory=list, max_length=SEEN_IDS_MAX)
    ui_language: UILanguage = "ar"

    @field_validator("moods")
    @classmethod
    def _known_moods_only(cls, value: list[str]) -> list[str]:
        catalog = get_moods()
        if any(mood_id not in catalog.moods for mood_id in value):
            raise ValueError(
                "moods must be one of: " + ", ".join(catalog.ids) + "."
            )
        if len(set(value)) != len(value):
            raise ValueError("moods must not repeat a mood.")
        return value

    @model_validator(mode="after")
    def _time_is_for_movies_only(self) -> RecommendRequest:
        # Decision 2: TV show runtime is missing or zero too often to filter on.
        if self.type is MediaType.TV and self.filters.time is not None:
            raise ValueError("filters.time is only available when type is movie or both.")
        return self


class SearchQuery(BaseModel):
    """``GET /search?q=`` — trimmed, then 2 to 100 characters."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    q: str = Field(min_length=2, max_length=100)
    lang: UILanguage = "ar"


class Card(BaseModel):
    """One recommendation card, exactly the fields the PRD asks the UI to show."""

    id: int
    media_type: MediaType
    title: str
    year: int | None = None
    rating: float
    poster_url: str | None = None
    imdb_id: str | None = None
    overview: str
    genres: list[str]
    why: str


class CardsResponse(BaseModel):
    """Every card endpoint returns ``{"cards": [...]}``."""

    cards: list[Card]


class SimilarRequest(BaseModel):
    """Body of ``POST /similar``: a source title plus the usual filters."""

    model_config = ConfigDict(extra="forbid")

    source_id: Annotated[int, Field(strict=True, gt=0, le=9_999_999_999)]
    source_type: MediaType
    type: MediaType
    filters: Filters = Field(default_factory=Filters)
    seen: list[SeenId] = Field(default_factory=list, max_length=SEEN_IDS_MAX)
    surprise: Annotated[bool, Field(strict=True)] = False
    ui_language: UILanguage = "ar"

    @field_validator("source_type")
    @classmethod
    def _source_is_one_title(cls, value: MediaType) -> MediaType:
        if value is MediaType.BOTH:
            raise ValueError("source_type must be movie or tv, not both.")
        return value

    @model_validator(mode="after")
    def _time_is_for_movies_only(self) -> SimilarRequest:
        if self.type is MediaType.TV and self.filters.time is not None:
            raise ValueError("filters.time is only available when type is movie or both.")
        return self


class Suggestion(BaseModel):
    """One autocomplete row: enough to draw it and to pick the title."""

    id: int
    media_type: MediaType
    title: str
    year: int | None = None
    poster_url: str | None = None


class SuggestionsResponse(BaseModel):
    """``GET /search`` returns ``{"suggestions": [...]}``, at most 8."""

    suggestions: list[Suggestion]


class ActorSuggestion(BaseModel):
    id: int
    name: str
    profile_url: str | None = None


class ActorSuggestionsResponse(BaseModel):
    actors: list[ActorSuggestion]
