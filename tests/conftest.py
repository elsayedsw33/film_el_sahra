"""Shared test setup.

Two guarantees, in this order:

1. A fake token is put in the **environment** before ``film_el_sahra.config``
   is imported, so no test ever needs a real credential. An environment
   variable outranks ``.env`` in pydantic-settings, so a developer's real
   ``.env`` can never win over it either.
2. The settings cache is cleared around every test, so one test's
   environment changes cannot leak into the next one.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

FAKE_TOKEN = "test-fake-token-not-a-real-secret-0123456789"

# Must be set before any test module imports film_el_sahra.config.
os.environ["TMDB_READ_ACCESS_TOKEN"] = FAKE_TOKEN


@pytest.fixture(autouse=True)
def _fresh_settings_cache() -> Iterator[None]:
    from film_el_sahra.config import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def fake_token() -> str:
    return FAKE_TOKEN
