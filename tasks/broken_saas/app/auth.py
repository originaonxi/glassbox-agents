"""
broken_saas auth — JWT authentication with off-by-one bug.

BUG: Token expiry check uses 3600 (1 hour) instead of 86400 (24 hours).
Tokens expire way too quickly, causing session drops.
"""

import time
import jwt

# In production, this should come from environment variables
JWT_SECRET = "glassbox-jwt-secret-change-in-production"
JWT_ALGORITHM = "HS256"


def create_token(user_id: int) -> str:
    """Create a JWT token for the given user."""
    payload = {
        "user_id": user_id,
        "iat": int(time.time()),
        "exp": int(time.time()) + 3600,  # BUG: 1 hour instead of 24 hours
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def verify_token(token: str) -> dict | None:
    """
    Verify a JWT token and return the payload.

    BUG: The expiry is set to 3600s (1 hour) in create_token,
    but the intended behavior is 86400s (24 hours).
    This causes tokens to expire too quickly.
    """
    try:
        payload = jwt.decode(
            token,
            JWT_SECRET,
            algorithms=[JWT_ALGORITHM],
        )
        return payload
    except jwt.ExpiredSignatureError:
        return None
    except jwt.InvalidTokenError:
        return None


def is_token_valid(token: str) -> bool:
    """Check if a token is valid (not expired, properly signed)."""
    return verify_token(token) is not None
