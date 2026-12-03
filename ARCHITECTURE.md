# ARCHITECTURE.md: Film El-Sahra

**Version:** 1.2 (matches `PRD.md` v1.4)
**Scope:** how the app is wired, where trust boundaries sit, and what each request costs in TMDB calls.

---

## 1. Components

```mermaid
flowchart TD
    subgraph B["Browser - phone first, Arabic RTL by default"]
        UI["index.html + app.js<br/>type selector, mood picker, filters,<br/>same-vibe autocomplete, cards,<br/>Saved list in localStorage"]
    end

    subgraph F["FastAPI app - one process on Render free tier"]
        RL{"Rate limit dependency<br/>in memory, per client IP<br/>IP from CF-Connecting-IP,<br/>then X-Forwarded-For<br/>GET search routes: 60 per min<br/>POST endpoints: 30 per min"}
        VA["Validation - schemas.py<br/>Pydantic allow-lists:<br/>type, 1-3 moods, filter enums,<br/>query 2-100 chars, seen list max 300"]
        RT["Routes - main.py<br/>GET /  GET /health  GET /search  GET /search/actors<br/>POST /recommend  POST /surprise<br/>POST /similar with optional surprise flag"]
        SV["Recommender service<br/>services/recommender.py<br/>merge, mood scoring, actor-credit filter,<br/>no-repeat, why-this-matches, fallback ladder"]
        PR["TMDB provider - providers/tmdb.py<br/>only module that holds the key<br/>Bearer auth, include_adult=false,<br/>timeout and error mapping"]
        CA["Cache - cache.py<br/>in-process dict, TTL 1 hour<br/>max 500 entries, oldest evicted<br/>key = path + query params + language"]
    end

    subgraph X["External"]
        TM[("TMDB API v3<br/>discover, search, recommendations,<br/>details, genre lists")]
    end

    UI -->|"1 JSON over HTTPS"| RL
    RL -->|"2 under limit"| VA
    VA -->|"3 valid input"| RT
    RT -->|"4a mood and surprise"| SV
    RT -->|"4b same vibe"| SV
    RT -->|"4c autocomplete"| PR
    SV -->|"5 discover per mood,<br/>or details + recommendations"| PR
    PR <-->|"6 read or write"| CA
    PR -->|"7 HTTPS + Bearer"| TM
    TM -->|"8 JSON"| PR
```

The browser only ever talks to our FastAPI routes. The TMDB key is read from `.env` at startup, lives in the provider instance, and is sent as an `Authorization: Bearer` header, so it never appears in a URL, a log line, or a response body. Validation happens once, at the route boundary, so everything downstream can assume the input is already legal. Rate limiting runs before validation so abusive traffic costs nothing, and the client IP it counts against is resolved from Render's proxy headers as described in section 7. The cache sits between the provider and TMDB, not between the browser and FastAPI, so a cache hit never skips validation.

---

## 2. Mood mode flow

```mermaid
flowchart TD
    M1["POST /recommend or /surprise<br/>type, 1-3 moods, filters, seen list"] --> M2["One discover query per mood per type<br/>with_genres joined by OR<br/>+ user filters + include_adult=false<br/>+ sort_by_movie or sort_by_tv for that mood"]
    M2 --> M3["Parallel requests, page 1<br/>optional extra keyword query per mood"]
    M3 --> M4["Merge by media_type + id<br/>matched_moods = selected moods whose genres<br/>appear in the candidate's genre_ids"]
    M4 --> M5["Rank 3 of 3, then 2 of 3, then 1 of 3<br/>score weights read from moods.json"]
    M5 --> M6{"5 unseen cards?"}
    M6 -->|"yes"| M9["Return 5 cards<br/>+ why-this-matches line"]
    M6 -->|"no"| M7["Fetch page 2-3 for the top mood<br/>and drop session-seen IDs"]
    M7 --> M8{"still short?"}
    M8 -->|"no"| M9
    M8 -->|"yes"| M10["Fallback:<br/>broaden mood genres,<br/>preserve every selected filter"]
    M10 --> M9
```

`with_genres` accepts comma (AND) or pipe (OR). A single AND query across three moods returns almost nothing, so each mood is fetched on its own with OR semantics and the moods are combined locally. `matched_moods` is derived from `genre_ids`, which every discover result already contains, so no per-title detail calls are needed. Keyword IDs from `moods.json` are used as an extra OR query per mood and as a scoring bonus, never as a hard filter. For type `Both`, movie and TV candidates are ranked together and then interleaved so at least two of each type appear whenever both pools are non-empty.

Sort order is stored per media type — `sort_by_movie` and `sort_by_tv` — because the two `discover` endpoints accept different option lists (`revenue.desc` and `primary_release_date.desc` are movie-only; `first_air_date.*` and `name.*` are TV-only). The loader validates each field against its own official list, and any `vote_average.desc` sort still carries the `vote_count` floor from decision 10.

**Cost:** 3 moods x 2 types = 6 parallel discover calls, plus at most 3 keyword calls. One network round trip, comfortably inside the 2-second budget. `/surprise` reuses the same pool and returns one random card from it, so it never invents a separate path.

**No repeats:** the client sends a `seen` list and the service compares `f"{media_type}:{id}"` against it. TMDB movie IDs and TV IDs are separate sequences that can collide, so bare integers would suppress the wrong title. `schemas.py` validates every entry against `^(movie|tv):[1-9][0-9]{0,9}$` and rejects more than 300 entries.

---

## 3. Same-vibe mode flow

```mermaid
flowchart TD
    V1["POST /similar<br/>source id + source type + result type<br/>+ filters + seen list + optional surprise flag"] --> V2["GET /movie or /tv with<br/>append_to_response=keywords,recommendations"]
    V2 --> V3["Tier 1: recommendation results<br/>keep requested type, drop the source title,<br/>drop adult=true, apply rating, language, era,<br/>and require selected genres"]
    V3 --> V4["Tier 2: discover on source genres or keywords<br/>AND selected include-genres filter"]
    V4 --> V5["Rank: tier 1 first,<br/>then shared genre count,<br/>then shared keyword count, then rating"]
    V5 --> V6{"5 unseen cards?"}
    V6 -->|"yes"| V9{"surprise flag set?"}
        V6 -->|"no"| V7["Broaden discover genres,<br/>preserve every selected filter"]
    V7 --> V9
    V9 -->|"yes"| V10["Return 1 random card<br/>from the same ranked pool"]
    V9 -->|"no"| V8["Return 5 cards<br/>Because you liked X: shared genres"]
```

Recommendations are capped at roughly two pages and accept no filters, and they do not honour `include_adult` or certifications. They are therefore used only when selected filters can be checked locally; the discover pass applies the selected genre and mature-rating filters. A result may contain fewer than five cards when filters leave too few matches.

**Surprise me** in this mode is the same route with `surprise: true`. The service runs the identical pipeline and then returns one random card from the ranked pool instead of five, so a surprise pick still respects the filters, the result type and the no-repeat list. Mood mode keeps its own `POST /surprise`, which shares the mood pool.

---

## 4. Locked decisions

These are the answers agreed during planning. Items 1-5, 13, 14 and 15 are deviations or additions that need a matching line in `PRD.md` and `TASKS.md`. Items 6-12 are defaults recorded in config; item 15 lives in `moods.json`.

| # | Decision | Note |
|---|---|---|
| 1 | TMDB v4 read access token, sent as `Authorization: Bearer` | v3 query-string keys would land in URLs and logs, which `AGENTS.md` forbids. `.env.example` must say which token to paste. |
| 2 | "Time available" applies to movies only | `discover/tv` accepts `with_runtime`, but show-level runtime is often null or zero and is absent from responses, so the filter would silently hide good shows. The TV option is hidden in the UI. |
| 3 | In same-vibe mode, runtime filters tier 2 only | Recommendation payloads carry no runtime. Filtering tier 1 would need up to 40 detail calls. |
| 4 | Rate limits: `/search` 60 per min, `POST` endpoints 30 per min, per client IP | The single 30/min bucket in the PRD breaks 300 ms autocomplete. |
| 5 | `Both` guarantees at least 2 of each type when both pools are non-empty | Ranking still decides the order. |
| 6 | `/health` never calls TMDB | Keeps the UptimeRobot ping free and fast. |
| 7 | Era: Old is before 2000, Recent is 2000 and later | UI labels only; the thresholds live in config. |
| 8 | Time buckets: movies 100/140 min only | TV has no time filter at all (decision 2), so no TV buckets exist. Config constants, not in `moods.json`. |
| 9 | Language allow-list: `ar, en, ko, tr, hi, es, fr, ja` | `with_original_language` takes one code per request. |
| 10 | `vote_count` floors: 200 for movies, 100 for TV | Without a floor, `vote_average.gte=8` returns 1-vote 10/10 titles. |
| 11 | Seen items are `movie:<id>` / `tv:<id>` strings, capped at 300 and pattern-validated | TMDB movie and TV IDs are separate sequences that can collide, so bare integers would hide the wrong title. |
| 12 | Genre ID to name maps cached from `/genre/movie/list` and `/genre/tv/list` | Needed for the "why this matches" line in both languages. |
| 13 | Same-vibe surprise is a `surprise` flag on `POST /similar` | One route, one ranking pool; returns 1 card instead of 5. `/surprise` stays mood-only. |
| 14 | Client IP from `CF-Connecting-IP`, then `X-Forwarded-For`, then the socket peer | Section 7. A spoofed header can only dodge our own limiter; it can never reach the key. |
| 15 | Mood sort order is per media type: `sort_by_movie` and `sort_by_tv` | One value cannot be valid for both `discover` endpoints. Each is validated against its own official option list, and `vote_average.desc` keeps the vote-count floors from decision 10. |

---

## 5. Caching

- One process-wide dict with a lock; each entry stores the value plus an expiry timestamp.
- Hard cap of 500 entries, enforced on every write. Insertion order is tracked in an `OrderedDict`; when a write would exceed the cap, the oldest inserted entry is evicted first. Expired entries are dropped on read. A 512 MB free instance therefore cannot be pushed into a memory problem by a client cycling query strings.
- Key: HTTP path, every query parameter in sorted order, and `language`. Different languages must not share an entry, because TMDB returns localized `title` and `overview` fields.
- Card and autocomplete presentation uses the TMDB original title and fetches original-language posters plus `external_ids` via one details request, preferring a matching poster and then a language-neutral one. These payloads use the same cache and one-hour TTL. Card IMDb IDs are accepted only in the `tt` plus digits format.
- TTL: 1 hour for everything, per the PRD. Restarts clear the cache; on Render free tier that also means one cold cache per deploy or spin-up.
- The cache stores parsed provider payloads, never raw request objects, so a cached entry can never carry the API key.
- Genre lists are the one thing that would benefit from a longer TTL; keeping them at 1 hour keeps the rule simple and still costs two calls per hour.

---

## 6. Error mapping

| Situation | Provider raises | Route returns | UI shows |
|---|---|---|---|
| Invalid input | not reached | 422 with field names | Inline message, no request sent |
| Over rate limit | not reached | 429 + `Retry-After` | "Too many tries, wait a moment" |
| TMDB 401 / 403 | `ProviderAuthError` | 502 | "Service unavailable", logged without the key |
| TMDB 404 on a chosen title | `ProviderNotFound` | 404 | "No matching titles, check the spelling" |
| TMDB 429 | `ProviderRateLimited` | 503 | Friendly message + Retry |
| Timeout or connection error | `ProviderTimeout` | 504 | Friendly message + Retry |
| TMDB 5xx | `ProviderError` | 502 | Friendly message + Retry |
| Valid request, zero matches | empty list | 200 | "No results, try loosening a filter" |

No route ever returns a stack trace, a raw TMDB body, or the exception message. Internal detail goes to the server log only, with the key redacted.

---

## 7. Client IP behind Render's proxy

The app never sees the phone's address directly. On Render a request travels client → Cloudflare → Render load balancer → our process, so `request.client.host` is a proxy address. Render's guidance is to read `X-Forwarded-For`, and a live Render request shows why that header alone is not enough:

```text
x-forwarded-for: 81.97.145.24, 172.71.195.88, 10.226.252.196
cf-connecting-ip: 81.97.145.24
```

The first entry is the real client, the second is a Cloudflare edge address, the third is Render-internal. Render appends to the header instead of resetting it, so a client that sends its own `X-Forwarded-For` can prepend a fake entry. `CF-Connecting-IP` is overwritten by Cloudflare and carries exactly one address, which makes it the trustworthy source.

Resolution order in `client_ip(request)`:

1. `CF-Connecting-IP`, if it parses as an IP address.
2. The first entry of any `X-Forwarded-For` header — read with `getlist()` and joined, because the header may legitimately appear more than once — that parses as a public IP.
3. `request.client.host`, which is a proxy address on Render but is correct when running locally.

Rules:

- A header value is used only after `ipaddress.ip_address()` accepts it. Unparseable values are skipped, never trimmed into a key by hand.
- If all three sources fail, the request is bucketed as `unknown`. A shared bucket is stricter than no bucket.
- Do not start uvicorn with `--proxy-headers --forwarded-allow-ips="*"`; that trusts anything a client sends. The helper parses the headers itself and uvicorn's proxy handling stays at its default.
- Residual risk: if Cloudflare ever stops sending `CF-Connecting-IP`, a client could prepend a fake `X-Forwarded-For` entry and dodge our limiter. The impact stops there — the TMDB token stays server-side and TMDB's own ceiling is far higher.
- Counters live in memory, one bucket per route class and IP, with a sliding one-minute window. Two instances would each allow the full quota; the free tier runs one.

## 8. Runtime shape

- One `httpx.AsyncClient` created on app startup and closed on shutdown, with connect 5 s / read 8 s timeouts.
- One automatic retry, only for 429 and 503, with a short backoff. Everything else fails fast into the mapping above.
- All TMDB calls for a single user request run concurrently with `asyncio.gather`.
- The app is stateless apart from the cache and the rate-limit counters, so a second Render instance would work but each instance would keep its own cache and counters. That is acceptable for this scope and is recorded as a known limitation, not solved.

---

## 9. Documented limitations

- Arabic overviews fall back to English per card. TMDB returns an empty string, not null, when a translation is missing, so the check must be for empty.
- Arabic search only finds titles that TMDB has an Arabic translation for. Obscure titles may need the English name.
- Recommendations are behavioural and can be generic or empty for niche titles; the discover tier exists for that reason.
- TV runtime is missing or zero for many shows, which is why the time filter is movies only.
- In-memory cache and rate limiting reset on every deploy or restart.
- TMDB attribution needs both the logo and the exact sentence "This product uses the TMDB API but is not endorsed or certified by TMDB." in an About/Credits area that links to themoviedb.org.
