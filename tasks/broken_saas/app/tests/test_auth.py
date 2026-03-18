"""Auth tests — JWT token creation and verification."""

import time
import pytest
# BUG: Wrong import path
from app.main import app
from app.auth import create_token, verify_token, is_token_valid


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


def test_create_token_returns_string():
    token = create_token(user_id=1)
    assert isinstance(token, str)
    assert len(token) > 0


def test_verify_valid_token():
    token = create_token(user_id=42)
    payload = verify_token(token)
    assert payload is not None
    assert payload["user_id"] == 42


def test_verify_expired_token():
    # Token with past expiry
    import jwt
    payload = {
        "user_id": 1,
        "iat": int(time.time()) - 7200,
        "exp": int(time.time()) - 3600,
    }
    token = jwt.encode(payload, "glassbox-jwt-secret-change-in-production", algorithm="HS256")
    assert verify_token(token) is None


def test_verify_invalid_token():
    assert verify_token("not.a.token") is None


def test_is_token_valid():
    token = create_token(user_id=1)
    assert is_token_valid(token) is True


def test_token_expiry_is_24_hours():
    """Token should expire in 24 hours, not 1 hour."""
    token = create_token(user_id=1)
    payload = verify_token(token)
    assert payload is not None
    # Expiry should be ~24 hours from now
    expected_expiry = payload["iat"] + 86400
    assert payload["exp"] == expected_expiry, (
        f"Token expires in {payload['exp'] - payload['iat']}s, "
        f"expected 86400s (24 hours)"
    )
