# Handoff

- Current milestone and part: M4, Part B security fixes, after Part A audit.
- SEC-07 implementation: POST bodies are counted as received, capped at 16 KiB, after rate limiting and before route parsing; oversize response is friendly 413.
- SEC-08 implementation: `Settings.enable_docs` controls docs routes and defaults to false. `.env.example` documents the local-only opt-in.
- SEC-04 implementation: TMDB poster paths accept only `/name.jpg`, `/name.png`, or `/name.webp`; invalid paths become null.
- SEC-05 implementation: `X-Frame-Options: DENY` is set by common response-header middleware.
- SEC-09: `pip-audit` 2.10.1 is installed in `.venv` only; `requirements.txt` was not changed.
- Dependency scan: `.venv\Scripts\pip-audit.exe -r requirements.txt` reported `No known vulnerabilities found`.
- `git diff -- requirements.txt` was empty; `git diff --check` reported no whitespace errors.
- Verified tests: `tests/test_config.py` and `tests/test_schemas.py`, 98 passed in 0.40s.
- Syntax check: `.venv\Scripts\python.exe -m compileall -q film_el_sahra tests` completed successfully.
- Added but not runtime-verified tests: body cap, docs-route toggle, poster-path validation, and X-Frame-Options.
- Full suite: collected 345 tests but stalled at `tests/test_api.py::test_recommend_returns_five_cards_with_the_documented_fields`; stopped at 120 seconds.
- The focused faulthandler trace points to Windows asyncio self-pipe creation blocking in `socket.accept`, before request handling.
- Exact next step: investigate the Windows asyncio/TestClient startup stall, then rerun `\.venv\Scripts\python.exe -m pytest -x -v --durations=5` and verify the Part B tests.
- Local development docs: add `ENABLE_DOCS=true` to `.env`; leave it unset in production.
- No accepted risks recorded. No git state commands that mutate the repository were run.
