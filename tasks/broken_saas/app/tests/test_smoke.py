"""Smoke tests — basic app health check."""

import pytest
# BUG: Wrong import path (should be from app.app import app)
from app.main import app


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


def test_app_exists():
    assert app is not None


def test_index_returns_200(client):
    response = client.get("/")
    assert response.status_code == 200


def test_index_returns_json(client):
    response = client.get("/")
    data = response.get_json()
    assert data["status"] == "ok"
