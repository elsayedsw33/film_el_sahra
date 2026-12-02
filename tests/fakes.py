"""A programmable provider for service tests.

The service layer is tested against this fake instead of HTTP, which keeps the
assertions about ranking and query building readable and the suite offline.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from film_el_sahra.providers.tmdb import GenreMaps, MediaItem, SourceTitle

ARABIC_GENRES: dict[int, str] = {
    12: "مغامرة",
    14: "فانتازيا",
    16: "رسوم متحركة",
    18: "دراما",
    27: "رعب",
    28: "أكشن",
    35: "كوميدي",
    36: "تاريخ",
    37: "غربي",
    53: "إثارة",
    80: "جريمة",
    99: "وثائقي",
    878: "خيال علمي",
    9648: "غموض",
    10402: "موسيقى",
    10749: "رومانسي",
    10751: "عائلي",
    10759: "أكشن ومغامرة",
    10765: "خيال علمي وفانتازيا",
    10766: "دراما",
}

ENGLISH_GENRES: dict[int, str] = {
    12: "Adventure",
    14: "Fantasy",
    16: "Animation",
    18: "Drama",
    27: "Horror",
    28: "Action",
    35: "Comedy",
    36: "History",
    37: "Western",
    53: "Thriller",
    80: "Crime",
    99: "Documentary",
    878: "Science Fiction",
    9648: "Mystery",
    10402: "Music",
    10749: "Romance",
    10751: "Family",
    10759: "Action & Adventure",
    10765: "Sci-Fi & Fantasy",
    10766: "Soap",
}


def default_genre_maps(language: str = "ar") -> GenreMaps:
    names = ARABIC_GENRES if language == "ar" else ENGLISH_GENRES
    shared = dict(names)
    return GenreMaps(movie=shared, tv=shared)


def make_item(
    tmdb_id: int = 1,
    *,
    media_type: str = "movie",
    title: str | None = None,
    original_title: str | None = None,
    genre_ids: tuple[int, ...] = (35,),
    overview: str = "نظرة عامة",
    year: int | None = 2020,
    rating: float = 7.5,
    vote_count: int = 1000,
    poster_path: str | None = "/poster.jpg",
    original_language: str = "en",
) -> MediaItem:
    fallback_title = f"Movie {tmdb_id}" if media_type == "movie" else f"Show {tmdb_id}"
    return MediaItem(
        tmdb_id=tmdb_id,
        media_type=media_type,  # type: ignore[arg-type]
        title=fallback_title if title is None else title,
        original_title=fallback_title if original_title is None else original_title,
        year=year,
        rating=rating,
        vote_count=vote_count,
        popularity=50.0,
        poster_path=poster_path,
        overview=overview,
        original_language=original_language,
        genre_ids=genre_ids,
    )


@dataclass
class DiscoverCall:
    media_type: str
    params: dict[str, Any]
    language: str
    page: int


@dataclass
class DetailsCall:
    media_type: str
    tmdb_id: int
    language: str


def make_source(
    *,
    tmdb_id: int = 550,
    media_type: str = "movie",
    title: str = "Fight Club",
    year: int | None = 1999,
    genre_ids: tuple[int, ...] = (18, 53),
    keyword_ids: tuple[int, ...] = (),
    recommendations: Sequence[MediaItem] = (),
) -> SourceTitle:
    """A source title as the provider's details call would return it."""

    return SourceTitle(
        item=make_item(
            tmdb_id,
            media_type=media_type,
            title=title,
            original_title=title,
            year=year,
            genre_ids=genre_ids,
        ),
        genre_ids=genre_ids,
        keyword_ids=keyword_ids,
        recommendations=tuple(recommendations),
    )


DiscoverFn = Callable[[str, dict[str, Any], int], Sequence[MediaItem]]
SearchFn = Callable[[str, str], Sequence[MediaItem]]
DetailsFn = Callable[[str, int, str], SourceTitle]


class FakeProvider:
    """Implements the provider surface the recommender uses.

    ``discover`` may be a callable ``(media_type, params, page) -> items`` or a
    fixed sequence returned for every query. ``genre_maps`` may be a
    ``GenreMaps`` or an exception to raise. ``search`` and ``details`` take the
    same two shapes, so a test only configures what it exercises.
    """

    def __init__(
        self,
        discover: DiscoverFn | Sequence[MediaItem] | None = None,
        *,
        genre_maps: GenreMaps | Exception | None = None,
        fallback: Callable[[list[MediaItem]], list[MediaItem]] | None = None,
        search: SearchFn | Sequence[MediaItem] | None = None,
        details: SourceTitle | DetailsFn | None = None,
    ) -> None:
        self.discover_calls: list[DiscoverCall] = []
        self.genre_calls: list[str] = []
        self.fallback_calls: list[list[str]] = []
        self.original_presentation_calls: list[list[str]] = []
        self.search_calls: list[tuple[str, str]] = []
        self.details_calls: list[DetailsCall] = []
        self._discover = discover
        self._genre_maps = genre_maps
        self._fallback = fallback
        self._search = search
        self._details = details

    async def discover(
        self,
        media_type: str,
        params: dict[str, Any],
        language: str = "ar",
        page: int = 1,
    ) -> list[MediaItem]:
        self.discover_calls.append(
            DiscoverCall(
                media_type=media_type,
                params=dict(params),
                language=language,
                page=page,
            )
        )
        if self._discover is None:
            return []
        if callable(self._discover):
            return list(self._discover(media_type, params, page))
        return list(self._discover)

    async def genre_maps(self, language: str = "ar") -> GenreMaps:
        self.genre_calls.append(language)
        if isinstance(self._genre_maps, Exception):
            raise self._genre_maps
        if self._genre_maps is None:
            return default_genre_maps(language)
        return self._genre_maps

    async def with_english_text(
        self, items: Sequence[MediaItem], language: str = "ar", *, limit: int = 5
    ) -> list[MediaItem]:
        self.fallback_calls.append([item.key for item in items])
        if self._fallback is None:
            return list(items)
        return self._fallback(list(items))

    async def with_original_presentation(
        self, items: Sequence[MediaItem], *, limit: int = 8
    ) -> list[MediaItem]:
        from dataclasses import replace

        self.original_presentation_calls.append([item.key for item in items])
        return [
            replace(item, title=item.original_title or item.title)
            for item in items
        ]

    async def search(
        self, query: str, language: str = "ar", limit: int = 8
    ) -> list[MediaItem]:
        self.search_calls.append((query, language))
        if self._search is None:
            return []
        if callable(self._search):
            return list(self._search(query, language))[:limit]
        return list(self._search)[:limit]

    async def details(
        self, media_type: str, tmdb_id: int, language: str = "ar"
    ) -> SourceTitle:
        self.details_calls.append(DetailsCall(media_type, tmdb_id, language))
        if isinstance(self._details, SourceTitle):
            return self._details
        if callable(self._details):
            return self._details(media_type, tmdb_id, language)
        return make_source(tmdb_id=tmdb_id, media_type=media_type)

    @property
    def pages(self) -> list[int]:
        return [call.page for call in self.discover_calls]

    @property
    def media_types(self) -> set[str]:
        return {call.media_type for call in self.discover_calls}
