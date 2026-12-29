from fastapi.testclient import TestClient
from api.main import create_app
from database import add_application
from schemas import DiscoveredJob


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


def test_jobs_returns_inventory_and_filters_status(tmp_path):
    app = create_app(data_dir=tmp_path)
    with TestClient(app) as client:
        job = DiscoveredJob(
            source="greenhouse",
            board_token="example",
            source_job_id="101",
            company="Example",
            title="AI Engineer",
            description="Python required",
            application_link="https://example.com/jobs/101"
        )
        app.state.inventory.record_discovery([job], ["greenhouse:example"])
        add_application(
            "Another Company", "Data Engineer", db_path=app.state.applications_db
        )

        inventory = client.get("/jobs", params={"status": "observed"})
        assert inventory.status_code == 200
        assert [record["job"]["source_job_id"] for record in inventory.json()] == ["101"]
        assert client.get("/jobs", params={"status": "missing"}).json() == []
        assert client.get("/jobs", params={"status": "Interested"}).status_code == 422

        applications = client.get("/applications")
        assert applications.status_code == 200
        assert [record["role"] for record in applications.json()] == ["Data Engineer"]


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
