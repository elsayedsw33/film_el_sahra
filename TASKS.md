# TASKS.md: Film El-Sahra

Work one milestone at a time. After each milestone: run tests, verify by hand, review `git diff`, commit, then continue.

## Before you start (manual, about 20 minutes)
- [ ] Create a free TMDB account and copy the **v4 Read Access Token** (not the v3 key) from Settings → API
- [ ] Create the GitHub repo `film-el-sahra` (empty, with a Python `.gitignore`)
- [ ] Create Render and UptimeRobot accounts
- [ ] Add `.env` to `.gitignore` before the first commit

## Day 6: Plan and build

### Planning files
- [ ] `PRD.md` reviewed and committed
- [ ] `AGENTS.md` committed
- [ ] `ARCHITECTURE.md` with a Mermaid diagram (browser -> FastAPI -> recommender -> TMDB provider -> TMDB API, plus cache)
- [ ] First commit: "Add planning docs"

### M1: Skeleton
- [ ] Project structure from `AGENTS.md`, `requirements.txt`, `.env.example`, `.python-version` (3.14)
- [ ] `.env.example` states that `TMDB_API_KEY` holds the v4 read access token and is sent as a Bearer header
- [ ] `config.py` loads `TMDB_API_KEY` and fails clearly if missing
- [ ] `GET /health` returns 200 with a small JSON body and makes no outbound call
- [ ] `moods.json` with all 9 moods (genre IDs, keywords, sort rules, movie vs TV tweaks)
- [ ] Test: `/health` returns 200
- [ ] Test: `moods.json` loads and every mood has the required fields
- [ ] Manual check: app runs locally, `/health` works in the browser
- [ ] Commit: "M1: skeleton, health endpoint, moods config"

### M2: Recommendation engine
- [ ] `schemas.py`: validate type, moods (1-3 from the allow-list), filters (rating, era, runtime bucket, language, excluded genres)
- [ ] `schemas.py`: validate `seen` as `movie:<id>` / `tv:<id>` strings, max 300, pattern `^(movie|tv):[1-9][0-9]{0,9}$`
- [ ] `providers/tmdb.py`: discover movies and TV, timeout, error handling, `include_adult=false`, Arabic language with English fallback
- [ ] `providers/tmdb.py`: `Authorization: Bearer` auth, token never in a URL or a log line
- [ ] `cache.py`: in-memory TTL cache (1 hour), max 500 entries, oldest evicted first
- [ ] `services/recommender.py`: multi-mood ranking (most moods matched first, then fill from the next best group)
- [ ] `services/recommender.py`: no-repeat keyed on `movie:<id>` / `tv:<id>`, so a movie and a TV show with the same number stay distinct
- [ ] `services/recommender.py`: runtime filter applied to movies only, and TV hides it
- [ ] `services/recommender.py`: "Both" interleaves so at least 2 of each type appear when both pools are non-empty
- [ ] "Why this matches" line generated from the mood mapping
- [ ] `POST /recommend` returns 5 cards
- [ ] `POST /surprise` returns 1 random card (mood mode)
- [ ] `POST /similar` returns 5 cards, and 1 card when `surprise: true`
- [ ] Tests with mocked TMDB: normal response, empty result, API error, timeout
- [ ] Tests: one, two, and three moods; four moods rejected; invalid type rejected
- [ ] Tests: "Both" type returns a mix with at least 2 of each type, no repeats across batches
- [ ] Tests: `seen` entry with a bad pattern is rejected; more than 300 entries is rejected
- [ ] Tests: cache evicts the oldest entry once 500 are stored
- [ ] Tests: same-vibe `surprise: true` returns exactly 1 card and never the source title
- [ ] Manual check: call `/recommend` with real TMDB for 3 different moods
- [ ] Commit: "M2: recommendation engine and API"

### M3: UI and hardening (start on day 6, finish on day 7 if needed)
- [ ] Single page: type selector, mood picker (max 3), filters, Find button
- [ ] Result cards (poster with placeholder, title, year, rating, badge, overview, genres, why line)
- [ ] Buttons: Surprise me, Show different picks, Save
- [ ] Saved list in localStorage, with remove
- [ ] Arabic (RTL, default) and English (LTR) toggle, remembered; Cairo or Tajawal font
- [ ] Friendly states: loading, no results, error with Retry
- [ ] Rendering uses `textContent` only (no `innerHTML` with TMDB text)
- [ ] `client_ip` helper: `CF-Connecting-IP`, then the first public `X-Forwarded-For` entry, then the socket peer, with every value parsed by `ipaddress.ip_address`
- [ ] Tests: a spoofed `X-Forwarded-For` cannot buy extra requests, a missing header falls back cleanly, a malformed value is ignored
- [ ] Rate limiting per client IP: `/search` 60 per minute, `POST` endpoints 30 per minute, 429 with `Retry-After`
- [ ] Time filter hidden when the type is TV
- [ ] Same-vibe Surprise me wired: `POST /similar` with `surprise: true`, returns one card
- [ ] TMDB attribution: logo plus the exact sentence "This product uses the TMDB API but is not endorsed or certified by TMDB." in an About/Credits area linking to themoviedb.org
- [ ] Manual check on a real phone: layout, RTL, tap targets, speed
- [ ] Commit: "M3: UI, bilingual support, rate limiting"

## Day 7: Review, secure, ship, monitor

### M4: Ship
- [ ] Manual code review: read `git diff` of the whole project, remove dead code
- [ ] Security audit with the AI (inputs, rate limit, key exposure, XSS, error messages, dependencies)
- [ ] Fix all findings, re-run tests, commit: "Security audit fixes"
- [ ] Confirm no `.env` or key anywhere in git history (check with `git log -p` search or a secret scanner), and no token in any URL or log line
- [ ] `README.md`: what it is, run, test, deploy, how to get a TMDB v4 read access token
- [ ] Deploy on Render (build command, start command, `TMDB_API_KEY` holding the v4 token and `PYTHON_VERSION=3.14` as env vars)
- [ ] Start command must not use `--proxy-headers --forwarded-allow-ips="*"`; the app parses proxy headers itself
- [ ] Manual test on production (see checklist below)
- [ ] Browser network tab check: no API key visible
- [ ] UptimeRobot monitor on `/health` with an alert (Telegram, Discord, or email)
- [ ] Test the alert once, then take a screenshot showing it is enabled
- [ ] Final commit and tag: `v1.0`

### Production manual test checklist
- [ ] Movie, TV, and Both each return 5 results
- [ ] One, two, and three moods all work
- [ ] Each filter changes the results as expected
- [ ] Surprise me returns one fitting title
- [ ] Same-vibe mode: pick a title, get 5 cards, Surprise me returns one
- [ ] TV hides the time filter, movies show it
- [ ] Show different picks never repeats a title
- [ ] Save, reload the page, Saved list is still there
- [ ] Arabic and English both display correctly
- [ ] A TMDB failure shows a friendly error (test by temporarily using a wrong key locally)
- [ ] Opens and works on a friend's phone

## Stretch (only if everything above is done)
- [ ] "Copy as WhatsApp message" button for a picked title
- [ ] Anime support through a second provider (Jikan) with the same interface

## Final delivery checklist
- [ ] `PRD.md` + Mermaid architecture diagram
- [ ] Short `AGENTS.md` and `TASKS.md`
- [ ] GitHub repo with organized commits, no secrets
- [ ] Security audit result and fixes
- [ ] Manual production test done
- [ ] Working Render link
- [ ] Monitoring screenshot with alert enabled
