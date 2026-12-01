"""Tests for the error mapping table in ARCHITECTURE.md section 6.

The handler is exercised through its pure response builders, and the bodies are
checked for leaked internals. The routes that raise these errors arrive in
M2b/M2c; these tests pin the mapping itself.
"""

from __future__ import annotations

import json

import pytest
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from film_el_sahra.main import (
    PROVIDER_ERROR_RESPONSES,
    invalid_input_response,
    provider_error_response,
)
from film_el_sahra.providers.tmdb import (
    ProviderAuthError,
    ProviderError,
    ProviderNotFound,
    ProviderRateLimited,
    ProviderTimeout,
)
from film_el_sahra.schemas import RecommendRequest

EXPECTED = [
    (ProviderAuthError("401 body with a token in it"), 502),
    (ProviderNotFound("no such id"), 404),
    (ProviderRateLimited("429"), 503),
    (ProviderTimeout("read timeout"), 504),
    (ProviderError("500 body"), 502),
]


@pytest.mark.parametrize(("error", "status_code"), EXPECTED)
def test_each_provider_error_maps_to_its_documented_status(
    error: ProviderError, status_code: int
) -> None:
    response = provider_error_response(error)

    assert response.status_code == status_code
    assert json.loads(response.body) == {"detail": PROVIDER_ERROR_RESPONSES[type(error)][1]}


@pytest.mark.parametrize(("error", "status_code"), EXPECTED)
def test_error_body_never_contains_internals(
    error: ProviderError, status_code: int
) -> None:
    body = provider_error_response(error).body.decode()

    assert str(error) not in body
    assert type(error).__name__ not in body
    assert "TMDB" not in body
    assert "Traceback" not in body
    assert "test-fake-token" not in body


def test_every_provider_error_class_has_a_mapping() -> None:
    for error_class in (
        ProviderAuthError,
        ProviderNotFound,
        ProviderRateLimited,
        ProviderTimeout,
        ProviderError,
    ):
        assert error_class in PROVIDER_ERROR_RESPONSES


def test_validation_errors_name_the_field_and_drop_the_input() -> None:
    with pytest.raises(ValidationError) as excinfo:
        RecommendRequest.model_validate(
            {"type": "movie", "moods": ["happy"], "seen": ["not-a-seen-id"]}
        )

    response = invalid_input_response(RequestValidationError(excinfo.value.errors()))
    detail = json.loads(response.body)["detail"]

    assert response.status_code == 422
    assert detail[0]["loc"] == ["seen", 0]
    assert "input" not in detail[0]
    assert "ctx" not in detail[0]


def test_validation_error_response_has_no_traceback() -> None:
    with pytest.raises(ValidationError) as excinfo:
        RecommendRequest.model_validate({"type": "tv", "moods": []})

    body = invalid_input_response(
        RequestValidationError(excinfo.value.errors())
    ).body.decode()

    assert "Traceback" not in body
    assert "film_el_sahra" not in body
