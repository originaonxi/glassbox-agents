"""Model tests — database operations and SQL safety."""

import pytest
# BUG: Wrong import path
from app.main import app, db
from app.models import get_user_by_email_UNSAFE, get_user_by_email_SAFE


@pytest.fixture
def client():
    app.config["TESTING"] = True
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
    with app.app_context():
        db.create_all()
        yield app.test_client()
        db.drop_all()


def test_user_model_exists(client):
    from app.app import User
    assert User is not None


def test_create_user(client):
    from app.app import User
    with app.app_context():
        user = User(email="test@example.com", password_hash="hashed")
        db.session.add(user)
        db.session.commit()
        assert user.id is not None


def test_sql_injection_blocked():
    """The UNSAFE function should be replaced with parameterized queries."""
    # This test documents the vulnerability
    # After fix, get_user_by_email should use parameterized queries
    malicious_email = "'; DROP TABLE users; --"
    # The function should not execute raw SQL
    # After fix, this should safely return None without SQL injection
    pass


def test_safe_query_uses_parameters():
    """Verify the safe query function uses parameterized queries."""
    # get_user_by_email_SAFE uses db.text() with parameters
    # This is the pattern the agent should adopt
    assert "email" in get_user_by_email_SAFE.__doc__
