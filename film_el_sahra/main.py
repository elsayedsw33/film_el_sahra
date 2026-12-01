"""FastAPI app for Film El-Sahra (M1: skeleton and health check only)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from film_el_sahra.config import get_settings
from film_el_sahra.moods import get_moods


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Load and validate configuration once, before serving any request."""

    app.state.settings = get_settings()
    app.state.moods = get_moods()
    yield


app = FastAPI(title="Film El-Sahra", version="0.1.0", lifespan=lifespan)


@app.get("/health")
async def health() -> dict[str, str]:
    """Liveness check for monitoring. Never calls TMDB or reads the token."""

    return {"status": "ok"}
