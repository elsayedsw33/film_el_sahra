"""Shared test setup.

Three guarantees, in this order:

1. A fake token is put in the **environment** before ``film_el_sahra.config``
   is imported, so no test ever needs a real credential. An environment
   variable outranks ``.env`` in pydantic-settings, so a developer's real
   ``.env`` can never win over it either.
2. The settings cache is cleared around every test, so one test's
   environment changes cannot leak into the next one.
3. ``run_with_provider`` builds a real provider on top of ``httpx.MockTransport``,
   so provider and cache behaviour is exercised without any network access.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable, Iterator
from typing import Any

import httpx
import pytest

from tests.support import FAKE_TOKEN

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


@pytest.fixture
def run_with_provider(
    fake_token: str,
) -> Callable[..., Any]:
    """Return a helper that runs an async scenario against a fake TMDB.

    Usage::

        result = run_with_provider(handler, lambda provider: provider.discover(...))
    """

    def run(
        handler: Callable[[httpx.Request], httpx.Response],
        scenario: Callable[[Any], Awaitable[Any]],
        *,
        cache: Any = None,
        retry_backoff: float = 0.0,
    ) -> Any:
        from film_el_sahra.cache import TTLCache
        from film_el_sahra.providers.tmdb import TMDBProvider, build_client

        async def main() -> Any:
            transport = httpx.MockTransport(handler)
            async with build_client(fake_token, transport=transport) as client:
                provider = TMDBProvider(
                    client=client,
                    cache=TTLCache() if cache is None else cache,
                    retry_backoff=retry_backoff,
                )
                return await scenario(provider)

        return asyncio.run(main())

    return run
