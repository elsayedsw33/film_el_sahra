# PRD: فيلم السهره (Film El-Sahra)

**Tagline:** مزاجك إيه الليلة؟ / What's your mood tonight?
**Version:** 1.4 (MVP)
**Owner:** Elsayed
**Build window:** 2 days (AI Week, days 6 and 7)

---

## 1. Problem

Choosing what to watch takes longer than watching. Streaming apps push what they want to promote, and generic "top 10" lists ignore how you feel right now. Groups of friends waste the evening scrolling and arguing.

## 2. Goal

One core feature: **get 5 movie or TV show suggestions for tonight, either by picking a mood (or up to three) or by typing a movie or TV show you liked and getting titles with the same vibe, plus a few optional filters.**

The app is for real daily use by me and my friends, so it must be fast, phone-friendly and Arabic-first. It is not a demo that only works on a laptop.

## 3. Target users

- Me and my friends, mostly on phones, mostly in the evening.
- Arabic is the main UI language, with English available.
- No technical knowledge needed. Open the link, tap, get picks.

## 4. Core user flow

1. Open the app (Arabic by default, English toggle available).
2. Choose type: **Movie / TV Series / Both**.
3. Choose a search mode:
   - **By mood:** pick **1 to 3 moods** from the mood list.
   - **Same vibe as...:** type a movie or TV show name, pick it from the suggestions, and get titles with a similar feel (section 5.1b).
4. Optionally set filters (section 5.3).
5. Tap **Find** and see 5 recommendation cards.
6. Per result: tap **Save**, tap **Show different picks**, or tap **Surprise me** for one random pick.

## 5. Functional requirements

### 5.1 Types and moods

- Types: Movie, TV Series, Both.
- **Both:** movie and TV candidates are ranked together, then interleaved so at least two of each type appear whenever both pools are non-empty.
- Moods (initial list): Happy, Sad, Stressed, Bored, Romantic, Adventurous, Curious, Want to laugh, Want a thrill.
- The user picks **one mood or up to three**. Selecting a fourth is blocked in the UI and rejected by the API.
- **Combination rule:** titles are ranked by how many of the selected moods they match. Titles matching all selected moods come first, then titles matching all but one, and so on. If fewer than 5 match everything, fill the remainder from the next best group.
- Selected filters remain active during fallback. If fewer than 5 titles satisfy them, return the available matches rather than silently weakening language, release-era, or minimum-rating filters.
- Moods are defined in `moods.json` (mood -> TMDB genre IDs per media type, keyword IDs, `sort_by_movie` / `sort_by_tv`, ranking weight, and the bilingual why-line templates). Editing that file must be enough to change a mood. No code change needed.
- **No LLM is used.** The "why this matches" line is generated from the mapping (for example "Because you want to laugh: comedy, light-hearted").

### 5.1b Same-vibe search (type a title)

The user can type the name of a movie or TV show they liked and get 5 titles with the same vibe.

- A mode toggle switches between **By mood** and **Same vibe as...**. The two modes are separate: a typed title and moods are not combined in one search.
- The search box shows **autocomplete suggestions** (up to 8, each with an original-language title and poster, year, and Movie/TV badge) after at least 2 characters, with a short typing delay (about 300 ms) to avoid extra requests.
- Typing works in **Arabic or English**.
- The user must **pick a suggestion** (not just press Enter), so the app knows the exact title.
- **How similar titles are found:** start with TMDB's recommendations for the chosen title, then fill or re-rank using shared genres and keywords from the chosen title's details. The chosen title itself is never returned.
- Results follow the selected type (Movie / TV / Both). If the chosen title is a movie but the type is TV, use the chosen title's genres and keywords to find TV shows with a similar feel.
- All filters in section 5.3 still apply.
- **Surprise me**, **Show different picks** (no repeats), and **Save** work the same as in mood mode.
- **Surprise me** here is `POST /similar` with `surprise: true`: one random card from the same ranked pool, still respecting the filters, the result type and the no-repeat list.
- The time filter applies only to the discover fallback in this mode, because TMDB recommendations carry no runtime.
- The "why this matches" line becomes "Because you liked X: shared genres and themes" (for example "Because you liked Dark: mystery, sci-fi").
- No LLM is used.

### 5.2 Results

Each of the 5 cards shows:

- Poster (prefer a poster in the title's original language, then language-neutral artwork; with a placeholder if missing)
- Original-language title regardless of the interface language, plus year, rating, and type badge (Movie / TV)
- Clicking the poster or title opens that title's IMDb page; if TMDB has no IMDb ID, open IMDb title search for the title and year.
- Short overview (Arabic if available, otherwise English fallback)
- Genres
- One-line "why this matches" (your mood, or the title you liked in same-vibe mode)

### 5.3 Filters (all optional)

| Filter | Options |
|---|---|
| Time available | Short / Medium / Long (movie runtime only; the control is hidden when the type is TV) |
| Minimum rating | Presets 6+, 7+, 8+ (a minimum vote count applies: 200 for movies, 100 for TV) |
| Hide 18+ titles | Optional; excludes movies above US PG-13 and TV shows above TV-14 |
| Release era | Old (before 2000) / Recent (2000 and later) / Any |
| Original language | Any / Arabic / English / Korean / Turkish / Hindi / Spanish / French / Japanese |
| Include genres | Multi-select; results must match at least one selected genre as well as the mood/title search |
| Actor | Optional actor search; narrows either recommendation mode to titles featuring the selected actor |

Time buckets: up to 100 minutes is Short, 101-140 is Medium, over 140 is Long. TV ignores the time filter because TMDB runtime data for shows is missing or zero too often to filter on. The time filter is unavailable when an actor is selected because TMDB cast credits do not include reliable runtime values.

### 5.4 Buttons and behavior

- **Surprise me:** returns one random title that fits the current mood (or the chosen same-vibe title) and filters. Mood mode calls `POST /surprise`; same-vibe mode calls `POST /similar` with `surprise: true`.
- **Show different picks:** returns the next batch of 5, never repeating a title already shown in the current session.
- **Save:** adds a title to a "Saved" list stored in the browser's localStorage only. Saved titles can be removed.
- **Language toggle:** Arabic (RTL) / English (LTR). The choice is remembered in localStorage.

### 5.5 Data source

- **TMDB API only**: discover endpoints for mood search, and search, recommendations, and details endpoints for same-vibe search (movies and TV).
- The TMDB key lives in `.env` on the server. The browser must never see it.
- The key is a TMDB v4 read access token, sent as an `Authorization: Bearer` header. It is never passed as a URL parameter, so it cannot leak into logs or proxy history.
- TMDB access goes through a provider class so it can be swapped or mocked in tests.
- Responses are cached in memory (TTL 1 hour, at most 500 entries, oldest evicted first) to save quota, keep memory bounded on a small instance, and speed up repeat requests.
- TMDB adult-catalog content is always excluded (`include_adult=false`). The optional mature-rating filter also excludes US R/NC-17 movies and TV-MA shows.
- The required TMDB attribution is shown in the footer, which serves as the Credits section: the TMDB logo plus the sentence "This product uses the TMDB API but is not endorsed or certified by TMDB."

### 5.6 Error handling

- TMDB timeout, error, or rate limit: show a friendly message with a Retry button. Never show a stack trace or raw error.
- Our own rate limit: return 429 with a friendly "wait a moment" message.
- No results for the chosen filters: say so clearly and suggest loosening a filter.
- Typed title not found: show "No matching titles" in the suggestions and suggest checking the spelling or trying the other language.
- Invalid input: the API returns a clear 4xx error, and the UI prevents it where possible.

## 6. Non-functional requirements

- **Performance:** results appear in under 2 seconds on a normal mobile connection (cache hit under 500 ms).
- **Mobile-first:** usable one-handed on a phone screen. Tap targets of at least 44 px.
- **Bilingual and RTL:** Arabic RTL layout is correct. Use Baloo Bhaijaan 2 for Arabic UI text; English is available in LTR layout.
- **Availability:** the `/health` endpoint returns 200 without calling TMDB, monitored with an alert.
- **Hosting:** Render free tier. UptimeRobot pings also help reduce cold starts.
- **Privacy:** no accounts and no database. No user data is stored on the server. Saved titles stay in the user's own browser.

## 7. Security requirements

- Allow-list validation for every parameter (type, moods, filters). Reject anything unexpected.
- Title search text is trimmed and limited to 2-100 characters, and is only ever sent to TMDB as a query parameter. The chosen title must be a numeric TMDB ID plus an allowed type (movie or tv).
- Session-seen items are `movie:<id>` or `tv:<id>` strings, at most 300, matching `^(movie|tv):[1-9][0-9]{0,9}$`. TMDB movie and TV IDs are separate sequences that can collide, so bare numbers are not accepted.
- Rate limiting per client IP: `/search` and `/search/actors` 60 requests per minute, `POST` endpoints 30 per minute. Behind Render's proxy the IP comes from `CF-Connecting-IP`, then `X-Forwarded-For`, then the socket peer, and a header value is used only after it parses as a valid IP.
- The optional actor filter accepts only a selected TMDB person ID and matching display name; actor suggestions are validated and returned by `/search/actors`.
- TMDB key never exposed in the browser, logs, repo, or git history. It is sent as a Bearer header, never in a URL. `.env` is in `.gitignore`, with an `.env.example` provided.
- Treat all TMDB text (titles, overviews) as untrusted. Render safely to prevent XSS.
- Safe error messages, with no internal details leaked.
- Dependency check before deployment.

## 8. Tech stack

| Layer | Choice | Why |
|---|---|---|
| Backend | Python 3.14 + FastAPI | Current mature release, Render's default, matches my skills |
| HTTP client | httpx | Async, easy to mock |
| Frontend | Single-page HTML/JS served by FastAPI | No separate build step, simple deploy |
| Tests | pytest (TMDB mocked) | Reliable tests with no network |
| Hosting | Render | Free tier, simple deploy |
| Monitoring | UptimeRobot on `/health` | Free, supports alerts |

Technical names use an ASCII slug: repo `film-el-sahra`, Render service `film-el-sahra`, package `film_el_sahra`. Arabic appears only in UI text.

## 9. API (planned)

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Returns 200 for monitoring |
| POST | `/recommend` | Body: type, moods (1-3), filters, `seen` list. Returns 5 cards |
| POST | `/surprise` | Mood mode only. Same inputs as `/recommend`, returns 1 random card |
| GET | `/search` | Query `q` (2-100 chars). Returns up to 8 title suggestions (id, title, year, type, poster) for autocomplete |
| GET | `/search/actors` | Query `q` (2-100 chars). Returns up to 8 acting-person suggestions (id, name, profile) for the actor filter |
| POST | `/similar` | Body: chosen title ID and type, result type, filters, `seen` list, optional `surprise: true`. Returns 5 cards, or 1 when `surprise` is set |
| GET | `/` | Serves the web app |

Every card endpoint returns `{"cards": [...]}`. `seen` holds at most 300 entries, each `movie:<id>` or `tv:<id>`. The optional actor filter is `filters.actor_id` plus `filters.actor_name` and applies to both recommendation modes.

## 10. Milestones

| # | Milestone | Done when |
|---|---|---|
| M1 | Skeleton | `/health` returns 200, `moods.json` loads, key read from `.env` |
| M2 | Recommendation engine | `/recommend` works for movies, TV, and both, with multi-mood combination (up to three) and no repeats. `/search` and `/similar` work for same-vibe mode, and `/similar` with `surprise: true` returns one card. The cache is bounded at 500 entries. Tests pass with mocked TMDB (normal, empty, error, timeout) |
| M3 | UI and hardening | Mode toggle, title autocomplete, cards, filters, Surprise me in both modes, Show different picks, Saved list, Arabic/English with RTL, validation, proxy-aware rate limiting |
| M4 | Ship | Security audit fixed, deployed on Render, manual test on production, monitoring alert on |

Day 6 covers the planning files and M1 to M3. Day 7 covers review, security audit, deploy, production test, and monitoring.

## 11. Success criteria

- A friend can open the link on their phone and get picks within 10 seconds, with no explanation.
- All 9 moods return sensible results for movies and TV.
- Multi-mood combinations (two and three moods) work and rank titles matching the most moods first.
- Typing a known title (in Arabic or English) shows suggestions, and picking one returns 5 similar titles that never include the title itself.
- "Show different picks" never repeats a title in a session.
- No API key is visible in the browser network tab or the repo.
- Monitoring screenshot shows the alert is enabled.

## 12. Delivery checklist (AI Week)

- [ ] `PRD.md` and Mermaid architecture / data-flow diagram
- [ ] Short `AGENTS.md` and `TASKS.md`
- [ ] GitHub repo with organized commits and no `.env` or keys
- [ ] Security audit result with fixes applied
- [ ] Manual test of the core feature on production (not just the agent's report)
- [ ] Working link on Render
- [ ] Monitoring screenshot with alert enabled

## 13. Out of scope (NOT building)

- Anime and games (possible later via Jikan and RAWG)
- User accounts, login, or any database
- Streaming-availability info ("where to watch")
- Reviews, comments, or social features
- AI/LLM-generated recommendations
- Native mobile app
- Watch history or personalization over time
- Combining a typed title and moods in the same search (the two modes stay separate)

## 14. Stretch goals (only if time remains on day 7)

- "Copy as WhatsApp message" button for a picked title, to settle the group decision quickly
- Anime support through a second provider (Jikan)

## 15. Assumptions and risks

| Item | Note |
|---|---|
| TMDB free API terms | Non-commercial use with attribution is allowed. Re-check the terms before publishing |
| Arabic overviews | Many titles lack Arabic text, so fall back to English per card |
| Render free tier | Cold starts can take about 30 seconds. UptimeRobot pings reduce this |
| Quota | In-memory cache protects against TMDB rate limits, but the cache resets on restart |
| Mood quality | Genre-based mapping is a good first version, not perfect. Tune `moods.json` after friends try it |
| Conflicting moods | Three moods can pull in opposite directions (for example Sad + Want to laugh + Thrill) and leave few exact matches. Rank by number of moods matched and never return an empty result if a partial match exists |
| Same-vibe quality | TMDB recommendations come from viewing behavior and can be generic or empty for obscure titles. Fall back to the chosen title's genres and keywords through discover |
| TV runtime data | Many shows report no runtime, so the time filter is movies only |
| Proxy headers | Render appends to `X-Forwarded-For` instead of resetting it, so the client IP is read from `CF-Connecting-IP` first. A spoofed header can only dodge our own limiter, never reach the key |
| Cached data | In memory only, capped at 500 entries, cleared on every restart or deploy |
| Scope | One provider and one feature (two input modes) keeps the 2-day timeline realistic |
