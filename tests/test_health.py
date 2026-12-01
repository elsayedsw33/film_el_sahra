"""Tests for the /health endpoint."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from film_el_sahra.main import app


def test_health_returns_200_and_ok_body() -> None:
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_answers_without_the_token_after_startup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with TestClient(app) as client:
        # The app has started, so /health must not depend on the token at all.
        monkeypatch.delenv("TMDB_READ_ACCESS_TOKEN", raising=False)
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
