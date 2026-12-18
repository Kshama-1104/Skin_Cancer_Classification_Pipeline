"""Unit tests for Argon2id password hashing, JWT validation, and API key HMAC security."""

from __future__ import annotations

from datetime import timedelta

import jwt
import pytest

from api.app.api_keys.service import compute_api_key_hmac, generate_api_key_material
from api.app.auth.security import (
    create_access_token,
    create_refresh_token,
    decode_jwt_token,
    hash_password,
    verify_password,
)
from api.app.core.config import Settings
from api.app.core.exceptions import AuthenticationError, ValidationApiError
from api.tests.conftest import build_unit_settings


def test_argon2id_hashing_and_password_strength() -> None:
    hashed = hash_password("StrongPass123")
    assert hashed.startswith("$argon2id$")
    assert verify_password("StrongPass123", hashed) is True
    assert verify_password("WrongPass123", hashed) is False
    assert verify_password("StrongPass123", "invalid-hash-format") is False

    for weak in ("short1", "onlyletters", "12345678", "bad\x00pass1"):
        with pytest.raises(ValidationApiError):
            hash_password(weak)


def test_jwt_access_and_refresh_validation_enforces_claims_and_expiry() -> None:
    settings = build_unit_settings()
    access, _, _ = create_access_token(user_id="00000000-0000-0000-0000-000000000001", role="developer", settings=settings)
    decoded = decode_jwt_token(access, settings=settings, expected_type="access")
    assert decoded["sub"] == "00000000-0000-0000-0000-000000000001"
    assert decoded["role"] == "developer"
    assert decoded["iss"] == settings.jwt_issuer
    assert decoded["aud"] == settings.jwt_audience

    # Refresh token rejected when access expected
    refresh, _, _ = create_refresh_token(
        user_id="00000000-0000-0000-0000-000000000001",
        role="developer",
        family_id="00000000-0000-0000-0000-000000000002",
        settings=settings,
    )
    with pytest.raises(AuthenticationError):
        decode_jwt_token(refresh, settings=settings, expected_type="access")

    # Expired token rejected
    expired, _, _ = create_access_token(
        user_id="00000000-0000-0000-0000-000000000001",
        role="developer",
        settings=settings,
        expires_delta=timedelta(seconds=-5),
    )
    with pytest.raises(AuthenticationError):
        decode_jwt_token(expired, settings=settings, expected_type="access")

    # Wrong issuer / audience rejected
    other_settings = build_unit_settings(jwt_issuer="wrong-issuer")
    with pytest.raises(AuthenticationError):
        decode_jwt_token(access, settings=other_settings, expected_type="access")

    # Unsigned 'none' alg rejected
    forged = jwt.encode(
        {"sub": "1", "role": "admin", "type": "access", "jti": "1", "iss": settings.jwt_issuer, "aud": settings.jwt_audience, "iat": 1, "exp": 9999999999},
        key=None,
        algorithm="none",
    )
    with pytest.raises(AuthenticationError):
        decode_jwt_token(forged, settings=settings, expected_type="access")


def test_api_key_generation_and_production_secret_validation() -> None:
    settings = build_unit_settings()
    mat = generate_api_key_material(settings)
    assert mat.raw_key.startswith("sk_live_")
    assert "." in mat.raw_key
    assert mat.key_prefix == mat.raw_key.split(".", 1)[0]
    assert mat.raw_key not in mat.key_hash
    assert mat.key_hash == compute_api_key_hmac(mat.raw_key, settings.api_key_pepper)

    # Staging/production rejects placeholder or weak secrets and SQLite
    prod_bad = Settings(
        app_env="production",
        database_url="sqlite:///./bad.db",
        jwt_secret_key="CHANGE_ME_PLACEHOLDER_SECRET_VALUE_123456",
        api_key_pepper="CHANGE_ME_PLACEHOLDER_PEPPER_VALUE_123456",
    )
    with pytest.raises(RuntimeError):
        prod_bad.validate_runtime_security()
