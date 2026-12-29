from fastapi.testclient import TestClient
from api.main import create_app


def test_health(tmp_path):

    app = create_app(
        data_dir=tmp_path
    )

    with TestClient(app) as client:

        response = client.get("/health")

        assert response.status_code == 200
        assert response.json() == {
            "status": "ok"
        }


def test_empty_inventory(tmp_path):

    app = create_app(
        data_dir=tmp_path
    )

    with TestClient(app) as client:

        response = client.get("/jobs")

        assert response.status_code == 200
        assert response.json() == []


def test_missing_alert(tmp_path):

    app = create_app(
        data_dir=tmp_path
    )

    with TestClient(app) as client:

        response = client.patch(
            "/alerts/999/read"
        )

        assert response.status_code == 404


def test_invalid_search_request(tmp_path):

    app = create_app(
        data_dir=tmp_path
    )

    with TestClient(app) as client:

        response = client.post(
            "/jobs/search",
            json={
                "criteria": {},
                "max_results": 100
            }
        )

        assert response.status_code == 422