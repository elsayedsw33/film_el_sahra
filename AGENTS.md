# AGENTS.md: Film El-Sahra (فيلم السهره)

Read `PRD.md` for the full spec. This file holds only the rules and commands you need on every task.

## What this is
A mobile-first, Arabic-first web app. Pick Movie / TV / Both, then either 1 to 3 moods or a title you liked ("same vibe"), plus optional filters including an actor, and get 5 recommendations from TMDB. No LLM, no auth, no database.

## Stack
Python 3.14, FastAPI, httpx, single-page HTML/JS served by FastAPI, pytest. Deploy on Render. Monitoring with UptimeRobot on `/health`.

## Environment
- OS: Windows, editor: VS Code. Give all commands for **PowerShell**.
- Python 3.14, pinned in `.python-version`. Do not use 3.15 yet (too new for some libraries and hosting).
- Secrets in `.env` only (`TMDB_READ_ACCESS_TOKEN`, holding the TMDB v4 read access token, sent as a Bearer header). Never commit `.env`. Keep `.env.example` up to date.

## Commands
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn film_el_sahra.main:app --reload     # run locally
pytest -q                                   # run tests
```

## Structure
```
film-el-sahra/
  film_el_sahra/
    main.py            # FastAPI app and routes
    config.py          # loads .env settings
    schemas.py         # request/response models and validation
    moods.json         # mood -> per-type genres, keywords, per-type sort fields
    moods.py           # loads and validates moods.json once at startup
    cache.py           # in-memory TTL cache (1 hour)
    providers/tmdb.py  # TMDB provider class (the only place that calls TMDB)
    services/recommender.py  # mood combination, ranking, no-repeat logic
    static/            # index.html, app.js, styles.css
  tests/
  PRD.md  AGENTS.md  TASKS.md  ARCHITECTURE.md  README.md
  .env.example  .gitignore  requirements.txt  .python-version
```

## Hard rules
1. **Plan first.** Use Plan Mode before changing several files. Follow `TASKS.md` one milestone at a time.
2. **Stop after each milestone** so I can review `git diff` and commit. Never "accept all" for me.
3. **Never say something works** without giving me the exact steps to verify it myself.
4. **No secrets** in code, logs, tests, or git history. The TMDB key must never reach the browser.
5. **Technical names are ASCII**: repo `film-el-sahra`, package `film_el_sahra`. Arabic only in UI text.
6. Keep scope to the PRD. Anything in "NOT building" is off limits. Ask before adding features or dependencies.

## Code conventions
- All TMDB access goes through `providers/tmdb.py`. Tests mock it, with no real network calls.
- Validate every input with an allow-list (type, moods 1-3, filters). Reject anything else with a clear 4xx.
- Always send `include_adult=false` to TMDB.
- Treat TMDB text (titles, overviews) as untrusted. Never insert it with `innerHTML`. Use `textContent`.
- Mood behavior is edited in `moods.json`, not hardcoded.
- Errors shown to users are friendly. Never expose stack traces or internal details.
- Keep functions small, add type hints, and add a test for each new behavior.

## UI rules
- Arabic (RTL) is the default. English (LTR) toggle, remembered in localStorage.
- Phone first: one-handed use, tap targets of at least 44 px.
- Arabic font: Baloo Bhaijaan 2. Arabic overview falls back to English when missing.
- Footer (the Credits area) shows the TMDB logo plus: "This product uses the TMDB API but is not endorsed or certified by TMDB."

## Definition of done (per milestone)
Tests pass, the app runs locally, I verified the behavior by hand, and the work is committed with a clear message.
