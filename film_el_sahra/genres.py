"""Cross-media genre equivalence for same-vibe search.

Movies and TV shows do not share one genre vocabulary. TV has 10759 (Action &
Adventure) where movies have 12 (Adventure) and 28 (Action), TV has 10765
(Sci-Fi & Fantasy) where movies have 14 and 878, and TV has no Horror,
Thriller, Romance or History. Sending movie-only IDs to ``/discover/tv`` — or
the reverse — would silently return nothing, so same-vibe mode translates the
source title's genres into the result type's vocabulary first.

Genres both lists share (Comedy 35, Drama 18, Crime 80, ...) map to themselves.
"""

from __future__ import annotations

from collections.abc import Sequence

from film_el_sahra.providers.tmdb import MediaTypeName

# Official TMDB movie genre IDs -> the closest TV genre IDs.
MOVIE_TO_TV: dict[int, tuple[int, ...]] = {
    12: (10759,),  # Adventure -> Action & Adventure
    14: (10765,),  # Fantasy -> Sci-Fi & Fantasy
    16: (16,),  # Animation
    18: (18,),  # Drama
    27: (9648,),  # Horror has no TV genre; Mystery is the closest shelf
    28: (10759,),  # Action -> Action & Adventure
    35: (35,),  # Comedy
    36: (10768,),  # History -> War & Politics
    37: (37,),  # Western
    53: (9648,),  # Thriller -> Mystery
    80: (80,),  # Crime
    99: (99,),  # Documentary
    10402: (99,),  # Music -> Documentary
    10749: (10766,),  # Romance -> Soap
    10751: (10751,),  # Family
    10752: (10768,),  # War -> War & Politics
    10770: (18,),  # TV Movie -> Drama
    878: (10765,),  # Science Fiction -> Sci-Fi & Fantasy
    9648: (9648,),  # Mystery
}

# Official TMDB TV genre IDs -> the closest movie genre IDs.
TV_TO_MOVIE: dict[int, tuple[int, ...]] = {
    16: (16,),  # Animation
    18: (18,),  # Drama
    35: (35,),  # Comedy
    37: (37,),  # Western
    80: (80,),  # Crime
    99: (99,),  # Documentary
    9648: (9648,),  # Mystery
    10751: (10751,),  # Family
    10759: (12, 28),  # Action & Adventure -> Adventure, Action
    10762: (10751,),  # Kids -> Family
    10763: (99,),  # News -> Documentary
    10764: (99,),  # Reality -> Documentary
    10765: (14, 878),  # Sci-Fi & Fantasy -> Fantasy, Science Fiction
    10766: (10749,),  # Soap -> Romance
    10767: (99,),  # Talk -> Documentary
    10768: (36, 10752),  # War & Politics -> History, War
}


def translate_genres(
    genre_ids: Sequence[int],
    *,
    from_type: MediaTypeName,
    to_type: MediaTypeName,
) -> tuple[int, ...]:
    """Translate genre IDs into ``to_type``'s vocabulary, in input order.

    Same-type calls return the input unchanged (de-duplicated), so callers do
    not need a special case. Unknown IDs are dropped rather than guessed.
    """

    if from_type == to_type:
        return tuple(dict.fromkeys(genre_ids))

    table = MOVIE_TO_TV if from_type == "movie" else TV_TO_MOVIE
    translated: list[int] = []
    for genre_id in genre_ids:
        for mapped in table.get(genre_id, ()):
            if mapped not in translated:
                translated.append(mapped)
    return tuple(translated)
