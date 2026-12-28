from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import SecretStr

from app.api import admin


def test_admin_routes_are_disabled_without_a_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        admin, "get_settings", lambda: SimpleNamespace(admin_api_key=None)
    )

    with pytest.raises(HTTPException) as exc_info:
        admin.require_admin_key("Bearer any-value")

    assert exc_info.value.status_code == 503


@pytest.mark.parametrize("authorization", [None, "Basic abc", "Bearer wrong"])
def test_admin_key_rejects_missing_or_invalid_credentials(
    monkeypatch: pytest.MonkeyPatch,
    authorization: str | None,
) -> None:
    expected = "a" * 64
    monkeypatch.setattr(
        admin,
        "get_settings",
        lambda: SimpleNamespace(admin_api_key=SecretStr(expected)),
    )

    with pytest.raises(HTTPException) as exc_info:
        admin.require_admin_key(authorization)

    assert exc_info.value.status_code == 401
    assert exc_info.value.headers["WWW-Authenticate"] == "Bearer"


def test_admin_key_accepts_matching_bearer_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expected = "a" * 64
    monkeypatch.setattr(
        admin,
        "get_settings",
        lambda: SimpleNamespace(admin_api_key=SecretStr(expected)),
    )

    assert admin.require_admin_key(f"Bearer {expected}") is None


def test_every_admin_route_uses_the_admin_key_dependency() -> None:
    assert admin.router.routes
    for route in admin.router.routes:
        assert any(
            dependency.call is admin.require_admin_key
            for dependency in route.dependant.dependencies
        )