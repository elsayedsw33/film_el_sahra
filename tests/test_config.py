"""Tests for configuration loading and secret handling."""

from __future__ import annotations

import pytest

from film_el_sahra.config import ConfigError, Settings, get_settings


def test_token_is_read_from_the_environment(fake_token: str) -> None:
    settings = get_settings()

    assert settings.tmdb_read_access_token.get_secret_value() == fake_token


def test_docs_are_disabled_by_default(fake_token: str) -> None:
    settings = Settings(_env_file=None, tmdb_read_access_token=fake_token)

    assert settings.enable_docs is False


def test_missing_token_fails_with_a_clear_message(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    # cwd has no .env, so only the environment can supply the token.
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TMDB_READ_ACCESS_TOKEN", raising=False)
    get_settings.cache_clear()

    with pytest.raises(ConfigError) as excinfo:
        get_settings()

    message = str(excinfo.value)
    assert "TMDB_READ_ACCESS_TOKEN" in message
    assert ".env" in message
    assert "API Read Access Token" in message


def test_blank_token_fails_with_a_clear_message(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TMDB_READ_ACCESS_TOKEN", "   ")
    get_settings.cache_clear()

    with pytest.raises(ConfigError) as excinfo:
        get_settings()

    assert "TMDB_READ_ACCESS_TOKEN" in str(excinfo.value)
    assert "non-empty" in str(excinfo.value)


def test_token_never_appears_in_repr_or_str(fake_token: str) -> None:
    settings = Settings(_env_file=None, tmdb_read_access_token=fake_token)
    secret = settings.tmdb_read_access_token

    rendered = " | ".join(
        [
            repr(settings),
            str(settings),
            repr(secret),
            str(secret),
            repr(settings.model_dump()),
        ]
    )

    assert fake_token not in rendered
    assert "**********" in repr(secret)
    assert secret.get_secret_value() == fake_token


def test_environment_wins_over_a_dotenv_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    (tmp_path / ".env").write_text(
        "TMDB_READ_ACCESS_TOKEN=from-the-dotenv-file\n", encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TMDB_READ_ACCESS_TOKEN", "from-the-environment")
    get_settings.cache_clear()

    settings = get_settings()

    assert settings.tmdb_read_access_token.get_secret_value() == "from-the-environment"


def test_unrelated_environment_variables_are_ignored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Render sets PYTHON_VERSION and other platform variables on the service.
    monkeypatch.setenv("PYTHON_VERSION", "3.14")

    assert get_settings().tmdb_read_access_token.get_secret_value()
