"""Tests that GET / and /static assets are served with expected content types."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from film_el_sahra.main import app

STATIC_DIR = Path(__file__).resolve().parents[1] / "film_el_sahra" / "static"


def test_root_serves_html_shell() -> None:
    with TestClient(app) as client:
        resp = client.get("/")

    assert resp.status_code == 200
    assert "text/html" in resp.headers["Content-Type"]
    assert "/static/styles.css" in resp.text
    assert "/static/app.js" in resp.text


def test_static_assets_serve_with_correct_content_types() -> None:
    with TestClient(app) as client:
        css = client.get("/static/styles.css")
        assert css.status_code == 200
        assert "text/css" in css.headers["Content-Type"]

        i18n = client.get("/static/i18n.js")
        assert i18n.status_code == 200
        assert "javascript" in i18n.headers["Content-Type"]

        js = client.get("/static/app.js")
        assert js.status_code == 200
        assert "javascript" in js.headers["Content-Type"]

        font = client.get("/static/fonts/cairo-arabic-400-normal.woff2")
        assert font.status_code == 200


def test_frontend_uses_no_unsafe_dom_sinks() -> None:
    for js_file in ("app.js", "i18n.js"):
        text = (STATIC_DIR / js_file).read_text(encoding="utf-8")
        assert "innerHTML" not in text
        assert "insertAdjacentHTML" not in text
        assert "document.write" not in text
        assert "eval(" not in text
