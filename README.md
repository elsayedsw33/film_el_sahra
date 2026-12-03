# Film El-Sahra (فيلم السهره)

## What it is

Film El-Sahra is an Arabic-first, mobile-friendly movie and TV recommendation app. Choose Movie, TV, or Both, then select one to three moods or find titles with the same vibe as a title you liked. Optional filters include an actor, hiding mature-rated titles, runtime, rating, release era, original language, and included genres. Selected genres narrow results; they are combined with the mood or similar-title genres. TMDB adult-catalog titles are always excluded.

The app returns five recommendations from TMDB. It has no accounts, database, or LLM. Saved titles stay in browser `localStorage`; the server cache is in memory and resets on restart.

## Requirements

- Python 3.14 (the repository pins this in `.python-version`)
- A TMDB account and the **API Read Access Token** from TMDB's Settings → API page. Use the long v4 read access token, not the v3 API key.

## Run locally (PowerShell)

From the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` and replace the placeholder value for `TMDB_READ_ACCESS_TOKEN` with your v4 read access token. The server sends it to TMDB as a Bearer header; it is not sent to the browser or included in a URL. Never commit `.env`.

Start the app:

```powershell
uvicorn film_el_sahra.main:app --reload
```

Open `http://127.0.0.1:8000`. The health endpoint is `http://127.0.0.1:8000/health` and does not call TMDB.

Documentation routes are disabled by default. To use `/docs`, `/redoc`, and `/openapi.json` during local development, add `ENABLE_DOCS=true` to `.env`, then restart the app. Do not enable them in production.

## Tests

Tests mock TMDB; they should not make real TMDB requests. Run them from the repository root in PowerShell:

```powershell
python -m pytest -q
```

## Deploy on Render

Create a Render Web Service for this repository and configure:

| Setting | Value |
|---|---|
| Build command | `pip install -r requirements.txt` |
| Start command | `uvicorn film_el_sahra.main:app --host 0.0.0.0 --port $PORT` |
| Environment variable | `TMDB_READ_ACCESS_TOKEN` — your TMDB v4 read access token |
| Python version | Keep the repository `.python-version` value `3.14`; Render selects the latest 3.14 patch. If setting `PYTHON_VERSION` in the dashboard instead, use a fully qualified version such as `3.14.10`. |
| Health check path | `/health` |

Keep `ENABLE_DOCS` unset in production. Do not add `--proxy-headers --forwarded-allow-ips="*"`: the app validates proxy IP headers itself. The start command above does not enable wildcard proxy-header trust.

Render's [`PYTHON_VERSION` setting](https://render.com/docs/python-version) requires a full patch version; the repository's `.python-version` file can use `3.14` and lets Render select the latest patch.

The Arabic interface uses Baloo Bhaijaan 2, with an English LTR toggle. Film and series titles stay in their original language regardless of the interface language; cards prefer TMDB posters in that language, and their poster/title links open IMDb. The poster gallery background and recommendation cards use TMDB artwork.

After deployment, manually verify movie, TV, and Both recommendations, both recommendation modes, the actor and 18+ filters, saved titles, and Arabic/English layout on a phone. Configure an UptimeRobot monitor for `/health` and enable an alert.

## Credits

This product uses the TMDB API but is not endorsed or certified by TMDB.
