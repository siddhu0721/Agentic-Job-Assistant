from fastapi.testclient import TestClient
from io import BytesIO
from pypdf import PdfWriter
from api.main import create_app
from api.profile_routes import MAX_PDF_BYTES
from database import add_application, init_db
from job_inventory import JobInventory
from user_storage import get_storage_for_user
from schemas import CandidateProfile, DiscoveredJob, JobDescription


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


def test_empty_inventory(api_client):
    response = api_client.get("/jobs")
    assert response.status_code == 200
    assert response.json() == []


def test_jobs_returns_inventory_and_filters_status(api_client):
    app = api_client.app
    user_id = api_client.get("/auth/me").json()["id"]
    storage = get_storage_for_user(user_id, root=app.state.user_data_root)
    job = DiscoveredJob(
        source="greenhouse",
        board_token="example",
        source_job_id="101",
        company="Example",
        title="AI Engineer",
        description="Python required",
        application_link="https://example.com/jobs/101"
    )
    JobInventory(storage.inventory_db).record_discovery([job], ["greenhouse:example"])
    init_db(db_path=storage.applications_db)
    add_application("Another Company", "Data Engineer", db_path=storage.applications_db)

    inventory = api_client.get("/jobs", params={"status": "observed"})
    assert inventory.status_code == 200
    assert [record["job"]["source_job_id"] for record in inventory.json()] == ["101"]
    assert api_client.get("/jobs", params={"status": "missing"}).json() == []
    assert api_client.get("/jobs", params={"status": "Interested"}).status_code == 422

    applications = api_client.get("/applications")
    assert applications.status_code == 200
    assert [record["role"] for record in applications.json()] == ["Data Engineer"]


def test_missing_alert(api_client):
    assert api_client.patch("/alerts/999/read").status_code == 404


def test_invalid_search_request(api_client):
    response = api_client.post("/jobs/search", json={"criteria": {}, "max_results": 100})
    assert response.status_code == 422


def test_resume_upload_checks_size_type_and_saves_only_explicitly(api_client, monkeypatch):
    def upload(data):
        return api_client.post("/profile/parse-resume", files={
            "file": ("resume.pdf", data, "application/pdf")
        })

    assert upload(b"").status_code == 400
    assert upload(b"not a PDF").status_code == 415
    assert upload(b"%PDF-" + b"a" * MAX_PDF_BYTES).status_code == 413
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    pdf = BytesIO()
    writer.write(pdf)
    assert upload(pdf.getvalue()).status_code == 422

    def extract(path):
        assert path.read_bytes() == pdf.getvalue()
        return CandidateProfile(skills=["Python"])

    monkeypatch.setattr("api.profile_routes.parse_resume_pdf", extract)
    draft = upload(pdf.getvalue())
    assert draft.status_code == 200
    assert draft.json()["skills"] == ["Python"]
    assert api_client.get("/profile").json() is None
    assert api_client.put("/profile", json=draft.json()).status_code == 200
    assert api_client.get("/profile").json() == draft.json()


def test_search_uses_saved_preferences_and_current_profile(api_client, monkeypatch):
    class Source:
        source_id = "lever:example"

        def fetch_jobs(self):
            return [DiscoveredJob(
                source="lever", board_token="example", source_job_id="5",
                company="Example", title="Engineer", description="Python",
                application_link="https://example.org/jobs/5",
            )]

    assert api_client.post("/jobs/search", json={}).status_code == 409
    assert api_client.put("/profile/preferences", json={"role_keywords": ["Engineer"]}).status_code == 200
    assert api_client.put("/profile", json={"skills": ["Python"]}).status_code == 200
    monkeypatch.setattr("api.main.get_job_sources", lambda: [Source()])
    monkeypatch.setattr("discovery_pipeline.analyze_job", lambda _: JobDescription(required_skills=["Python"]))

    first = api_client.post("/jobs/search", json={}).json()
    assert first["jobs"][0]["required_coverage"] == 100
    assert first["fresh_extractions"] == 1 and first["filtered_count"] == 1
    assert api_client.put("/profile", json={"skills": ["SQL"]}).status_code == 200
    second = api_client.post("/jobs/search", json={}).json()
    assert second["cache_hits"] == 1
    assert second["jobs"][0]["required_coverage"] == 0
    explicit = api_client.post("/jobs/search", json={"criteria": {"role_keywords": ["Designer"]}}).json()
    assert explicit["jobs"] == []
    assert len(api_client.get("/jobs").json()) == 1
