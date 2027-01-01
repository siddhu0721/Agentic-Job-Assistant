import pytest
from fastapi.testclient import TestClient


def sign_in(client, email, *, register=True):
    credentials = {"email": email, "password": "synthetic-password-123"}
    if register:
        result = client.post("/auth/register", json=credentials)
        assert result.status_code == 201, result.json()
    result = client.post("/auth/login", json=credentials)
    assert result.status_code == 200, result.json()
    return result.json()


@pytest.fixture
def api_client(tmp_path):
    from api.main import create_app
    from settings import FRONTEND_ORIGIN

    app = create_app(data_dir=tmp_path)
    with TestClient(app, base_url="https://testserver", headers={"Origin": FRONTEND_ORIGIN}) as client:
        sign_in(client, "candidate@example.com")
        yield client
