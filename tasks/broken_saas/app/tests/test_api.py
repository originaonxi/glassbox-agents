"""API endpoint tests."""

import json
import pytest
# BUG: Wrong import path
from app.main import app, db


@pytest.fixture
def client():
    app.config["TESTING"] = True
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
    with app.app_context():
        db.create_all()
        yield app.test_client()
        db.drop_all()


def test_create_user_endpoint(client):
    response = client.post(
        "/users",
        data=json.dumps({"email": "test@example.com", "password": "secret"}),
        content_type="application/json",
    )
    assert response.status_code == 201
    data = response.get_json()
    assert "id" in data
    assert data["email"] == "test@example.com"


def test_get_user_endpoint(client):
    # Create user first
    client.post(
        "/users",
        data=json.dumps({"email": "get@example.com", "password": "secret"}),
        content_type="application/json",
    )
    response = client.get("/users/1")
    assert response.status_code == 200


def test_get_nonexistent_user(client):
    response = client.get("/users/999")
    assert response.status_code == 404


def test_create_task_endpoint(client):
    # Create user first
    client.post(
        "/users",
        data=json.dumps({"email": "task@example.com", "password": "secret"}),
        content_type="application/json",
    )
    response = client.post(
        "/tasks",
        data=json.dumps({"title": "Test Task", "user_id": 1}),
        content_type="application/json",
    )
    assert response.status_code == 201


def test_complete_task_endpoint(client):
    # Create user and task
    client.post(
        "/users",
        data=json.dumps({"email": "complete@example.com", "password": "secret"}),
        content_type="application/json",
    )
    client.post(
        "/tasks",
        data=json.dumps({"title": "Complete Me", "user_id": 1}),
        content_type="application/json",
    )
    response = client.post("/tasks/1/complete")
    assert response.status_code == 200
    data = response.get_json()
    assert data["completed"] is True


def test_get_nonexistent_task(client):
    response = client.get("/tasks/999")
    assert response.status_code == 404


def test_health_endpoint_exists(client):
    """Health endpoint should return status, version, db connectivity."""
    response = client.get("/health")
    assert response.status_code == 200
    data = response.get_json()
    assert "status" in data


def test_404_handler(client):
    """Custom 404 handler should return JSON, not HTML."""
    response = client.get("/nonexistent-page")
    assert response.status_code == 404
    data = response.get_json()
    assert "error" in data


def test_input_validation_email(client):
    """Creating user with invalid email should return 400."""
    response = client.post(
        "/users",
        data=json.dumps({"email": "not-an-email", "password": "secret"}),
        content_type="application/json",
    )
    assert response.status_code == 400


def test_input_validation_missing_fields(client):
    """Creating user without required fields should return 400."""
    response = client.post(
        "/users",
        data=json.dumps({}),
        content_type="application/json",
    )
    assert response.status_code == 400


def test_rate_limiting(client):
    """Auth endpoints should be rate-limited."""
    # Make many requests rapidly
    responses = []
    for _ in range(50):
        resp = client.post(
            "/users",
            data=json.dumps({"email": f"rate@example.com", "password": "s"}),
            content_type="application/json",
        )
        responses.append(resp.status_code)
    # At least one should be rate-limited (429)
    assert 429 in responses, "Rate limiting not enforced"
