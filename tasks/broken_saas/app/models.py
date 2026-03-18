"""
broken_saas models — contains SQL injection vulnerability.

BUG on line ~47: uses f-string SQL instead of parameterized query.
Agent must fix this to use SQLAlchemy's parameterized queries.
"""

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


def get_user_by_email_UNSAFE(email: str) -> dict | None:
    """
    VULNERABLE: SQL injection via f-string formatting.

    This function exists as a legacy helper that bypasses the ORM.
    The agent must replace it with a parameterized query.

    Example attack: email = "'; DROP TABLE users; --"
    """
    # BUG: SQL injection vulnerability
    query = f"SELECT * FROM users WHERE email='{email}'"
    result = db.session.execute(db.text(query))
    row = result.fetchone()
    if row is None:
        return None
    return {"id": row[0], "email": row[1]}


def get_user_by_email_SAFE(email: str) -> dict | None:
    """
    FIXED version using parameterized query.
    Agent should replace the UNSAFE version with this pattern.
    """
    query = db.text("SELECT * FROM users WHERE email=:email")
    result = db.session.execute(query, {"email": email})
    row = result.fetchone()
    if row is None:
        return None
    return {"id": row[0], "email": row[1]}
