import pytest

from fastapi import FastAPI
from fastapi.testclient import TestClient

import auth_store

from api.auth_routes import (
    router as auth_router,
    FRONTEND_ORIGIN,
)

from api.profile_routes import router as profile_router

from user_data_store import init_user_data_store


@pytest.fixture
def isolated_app(tmp_path, monkeypatch):

    monkeypatch.setattr(
        auth_store,
        "DB_PATH",
        tmp_path / "test_auth.sqlite3"
    )

    auth_store.init_auth_store()

    init_user_data_store()

    app = FastAPI()

    app.include_router(auth_router)

    app.include_router(profile_router)

    return app

def create_authenticated_user(client, email):

    headers = {
        "Origin": FRONTEND_ORIGIN
    }

    credentials = {
        "email": email,
        "password": "local-test-password-123"
    }

    response = client.post(
        "/auth/register",
        json=credentials,
        headers=headers
    )

    assert response.status_code == 201

    response = client.post(
        "/auth/login",
        json=credentials,
        headers=headers
    )

    assert response.status_code == 200

    return response.json()

def test_profile_requires_authentication(isolated_app):

    with TestClient(
        isolated_app,
        base_url="https://testserver"
    ) as client:

        response = client.get("/profile")

        assert response.status_code == 401

def test_preferences_are_isolated(isolated_app):

    with TestClient(
        isolated_app,
        base_url="https://testserver"
    ) as user_a, TestClient(
        isolated_app,
        base_url="https://testserver"
    ) as user_b:

        create_authenticated_user(
            user_a,
            "alice@example.com"
        )

        create_authenticated_user(
            user_b,
            "bob@example.com"
        )

        headers = {
            "Origin": FRONTEND_ORIGIN
        }

        preferences_a = {
            "role_keywords": ["Software Engineer"],
            "preferred_locations": ["India"],
            "excluded_title_keywords": ["Senior"]
        }

        preferences_b = {
            "role_keywords": ["Data Scientist"],
            "preferred_locations": ["Remote"],
            "excluded_title_keywords": ["Director"]
        }

        response = user_a.put(
            "/profile/preferences",
            json=preferences_a,
            headers=headers
        )

        assert response.status_code == 200

        response = user_b.get(
            "/profile/preferences"
        )

        assert response.json() is None

        response = user_b.put(
            "/profile/preferences",
            json=preferences_b,
            headers=headers
        )

        assert response.status_code == 200

        response_a = user_a.get(
            "/profile/preferences"
        )

        response_b = user_b.get(
            "/profile/preferences"
        )

        assert response_a.json()["role_keywords"] == [
            "Software Engineer"
        ]

        assert response_b.json()["role_keywords"] == [
            "Data Scientist"
        ]

def test_untrusted_origin_rejected(isolated_app):

    with TestClient(
        isolated_app,
        base_url="https://testserver"
    ) as client:

        create_authenticated_user(
            client,
            "alice@example.com"
        )

        response = client.put(
            "/profile/preferences",
            json={
                "role_keywords": ["Software Engineer"],
                "preferred_locations": [],
                "excluded_title_keywords": []
            },
            headers={
                "Origin": "https://untrusted.example"
            }
        )

        assert response.status_code == 403