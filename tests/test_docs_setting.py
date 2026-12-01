"""FastAPI documentation endpoints follow Settings.enable_docs."""

from __future__ import annotations

import importlib

from fastapi.testclient import TestClient

from film_el_sahra.config import get_settings


def test_docs_routes_are_disabled_by_default_and_enabled_by_setting(
    monkeypatch, tmp_path, fake_token: str
) -> None:
    from film_el_sahra import main

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TMDB_READ_ACCESS_TOKEN", fake_token)
    monkeypatch.delenv("ENABLE_DOCS", raising=False)
    get_settings.cache_clear()
    importlib.reload(main)

    with TestClient(main.app) as client:
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert client.get(path).status_code == 404

    monkeypatch.setenv("ENABLE_DOCS", "true")
    get_settings.cache_clear()
    importlib.reload(main)

    try:
        with TestClient(main.app) as client:
            for path in ("/docs", "/redoc", "/openapi.json"):
                assert client.get(path).status_code == 200
    finally:
        monkeypatch.setenv("ENABLE_DOCS", "false")
        get_settings.cache_clear()
        importlib.reload(main)
