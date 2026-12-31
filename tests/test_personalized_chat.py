import json

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, ToolMessage

from api.main import create_app
from conftest import sign_in
from schemas import CandidateProfile, DiscoveredJob, JobDescription, VerificationResult, WebJobLead
from ops_monitoring.metrics import read_events as read_telemetry
from settings import FRONTEND_ORIGIN
from test_chat_api import read_events


REQUEST = (
    "Find remote software development, AI engineering and data scientist internships, "
    "identify the best one for my profile and remove the ones in which I am not eligible."
)
PROFILE = {
    "education": [{"degree": "Bachelor's", "branch": "Computer Science"}],
    "skills": ["Python"],
    "professional_experience_years": 0,
    "projects": [{"name": "Private project marker", "description": "Private description marker", "technologies": ["SQL"]}],
}


class ChatModel:
    def __init__(self, choice=None, arguments=None):
        self.choice = choice
        self.arguments = arguments or {}
        self.system_messages = []

    def bind_tools(self, tools):
        return self

    def invoke(self, messages):
        self.system_messages.append(messages[0].content)
        if isinstance(messages[-1], ToolMessage):
            return AIMessage(content=messages[-1].content)
        if messages[-1].content == REQUEST and self.choice:
            return AIMessage(content="", tool_calls=[{
                "name": self.choice, "id": "test-search", "args": self.arguments,
            }])
        context = messages[0].content.split("\n")[-1]
        return AIMessage(content=context if context.startswith("{") else "No profile context.")


@pytest.fixture
def boards(monkeypatch):
    def listing(job_id, title, mode="Remote", employment="Internship"):
        return DiscoveredJob(
            source="greenhouse", board_token="synthetic-labs", source_job_id=job_id,
            company="Synthetic Labs", title=title, description=job_id,
            source_work_mode=mode, source_employment_type=employment,
            application_link=f"https://example.com/{job_id}",
        )

    jobs = [
        listing("best", "Software Engineering Intern"),
        listing("degree", "AI Engineer Intern"),
        listing("year", "Data Scientist Intern"),
        listing("onsite", "AI Engineer Intern", mode="Onsite"),
        listing("permanent", "Data Scientist", employment="Full-time"),
        listing("unknown-mode", "Software Developer Intern", mode=None),
        listing("unrelated", "Sales Intern"),
    ]
    requirements = {
        "best": JobDescription(required_skills=["Python", "SQL"], min_experience=0),
        "degree": JobDescription(eligible_branches=["Mechanical Engineering"]),
        "year": JobDescription(eligible_batches=[2027]),
        "unknown-mode": JobDescription(min_experience=0),
    }

    class Source:
        source_id = "greenhouse:synthetic-labs"
        company = "Synthetic Labs"

        def fetch_jobs(self):
            return jobs

    def analyze(job_text):
        job_id = job_text.splitlines()[-1]
        return requirements.get(job_id, JobDescription()).model_copy(deep=True)

    def forbid_generic(**kwargs):
        pytest.fail("Personalized search invoked the unverified lead tool")

    safe_queries = []
    unverified = WebJobLead(title="Unverified job", url="https://example.com/unverified", snippet="")

    def web_search(**kwargs):
        safe_queries.append(kwargs["query"])
        return [unverified]

    monkeypatch.setenv("TAVILY_API_KEY", "no-live-provider")
    monkeypatch.setattr("discovery_tool.get_job_sources", lambda: [Source()])
    monkeypatch.setattr("discovery_pipeline.analyze_job", analyze)
    monkeypatch.setattr("web_search_tool.search_web_leads", forbid_generic)
    monkeypatch.setattr("discovery_tool.search_web_leads", web_search)
    monkeypatch.setattr("discovery_tool.verify_web_leads", lambda leads, _: VerificationResult(unsupported=leads))
    return safe_queries


def open_client(tmp_path, model, *, telemetry_dir=None):
    return TestClient(create_app(data_dir=tmp_path, model_factory=lambda: model, telemetry_dir=telemetry_dir),
                      base_url="https://testserver", headers={"Origin": FRONTEND_ORIGIN})


def chat(client, message, *, stream=False, thread_id=None):
    payload = {"message": message, "thread_id": thread_id}
    if stream:
        response = client.post("/chat/stream", json=payload)
        events = read_events(response)
        assert events[-1][0] == "state", events
        return events[-1][1]
    response = client.post("/chat", json=payload)
    assert response.status_code == 200
    return response.json()


@pytest.mark.parametrize(("stream", "proposal"), [(False, "search_web_job_leads"), (True, "search_job_opportunities")])
def test_personalized_search_uses_verified_owner_pipeline(tmp_path, boards, stream, proposal):
    incorrect_search = {"query": "private person marker"} if proposal == "search_web_job_leads" else {
        "role_keywords": ["Sales"], "work_modes": ["Onsite"], "employment_types": ["Full-time"],
    }
    model = ChatModel(proposal, incorrect_search)
    preferences = {"role_keywords": ["Sales"], "excluded_title_keywords": ["Intern"], "preferred_locations": ["Kochi"]}
    telemetry_dir = tmp_path / "telemetry"
    with open_client(tmp_path, model, telemetry_dir=telemetry_dir) as client:
        sign_in(client, "personalization@example.com")
        assert client.put("/profile", json=PROFILE).status_code == 200
        assert client.put("/profile/preferences", json=preferences).status_code == 200
        response = chat(client, REQUEST, stream=stream)
        assert client.get("/profile/preferences").json() == preferences
        assert client.get(f"/chat/{response['thread_id']}/history").json() == response

    data = json.loads(response["messages"][-1]["content"])["data"]
    assert data["search_path"] == "personalized"
    assert [item["job_id"] for item in data["jobs"]] == ["best"]
    assert data["best_match"]["job_id"] == "best"
    assert data["best_match"]["required_coverage"] == 100
    needs_verification = {item["job_id"]: item for item in data["needs_verification"]}
    assert set(needs_verification) == {"year", "unknown-mode"}
    assert needs_verification["year"]["eligibility_status"] == "Needs review"
    assert needs_verification["year"]["verification_reasons"] == ["eligibility_not_confirmed"]
    assert needs_verification["unknown-mode"]["verification_reasons"] == ["work_mode_unknown"]
    assert data["eligibility_counts"]["ineligible"] == 1
    if proposal == "search_web_job_leads":
        assert boards == ["Remote Software Developer AI Engineer Data Scientist Internship jobs"]
        assert data["web_verification"]["unsupported"] == 1
        assert all("unverified" not in item["application_link"] for item in (*data["jobs"], *data["needs_verification"]))
    events, parsing = read_telemetry(telemetry_dir)
    assert parsing["malformed"] == 0
    assert any(event.stage == "profile_context" and event.profile_status == "incomplete" for event in events)
    assert any(event.stage == "tool_selection" and event.tool_name == proposal for event in events)
    counts = next(event.discovery_counts for event in events if event.stage == "discovery_results")
    assert counts.ineligible == counts.recommended == 1
    wire = "".join(event.model_dump_json() for event in events)
    assert all(value not in wire for value in ("Python", "Kochi", "Private description marker", "private person marker"))
    assert '"professional_experience_years": 0.0' in model.system_messages[0]
    assert "Private description marker" not in model.system_messages[0]


def test_search_still_runs_when_model_tries_to_answer_without_tools(tmp_path, boards):
    with open_client(tmp_path, ChatModel()) as client:
        sign_in(client, "fallback@example.com")
        assert client.put("/profile", json=PROFILE).status_code == 200
        response = chat(client, REQUEST)
    answer = response["messages"][-1]["content"]
    assert "Best match from the checked listings: Software Engineering Intern" in answer
    assert "**Needs verification**" in answer
    assert "Needs review" in answer


def test_draft_is_unsaved_and_profile_changes_are_visible_on_follow_up(tmp_path, monkeypatch):
    monkeypatch.setattr("api.profile_routes.parse_uploaded_resume", lambda _: CandidateProfile(skills=["DraftSkill"]))
    model = ChatModel()
    with open_client(tmp_path, model) as client:
        sign_in(client, "draft@example.com")
        upload = client.post("/profile/parse-resume", files={"file": ("draft.pdf", b"%PDF-draft", "application/pdf")})
        assert upload.status_code == 200
        assert client.get("/profile").json() is None
        missing = chat(client, "What do you know about my saved profile?")
        thread = missing["thread_id"]
        assert model.system_messages[-1].endswith(json.dumps({
            "profile_status": "missing", "education": [], "documented_skills": [],
            "professional_experience_years": None, "missing_fields": [],
            "saved_search_preferences": {"role_keywords": [], "excluded_title_keywords": [], "preferred_locations": []},
        }))
        assert "DraftSkill" not in model.system_messages[-1]

        assert client.put("/profile", json=upload.json()).status_code == 200
        chat(client, "What facts are in my profile now?", stream=True, thread_id=thread)
        saved = json.loads(model.system_messages[-1].splitlines()[-1])
        assert saved["profile_status"] == "incomplete"
        assert saved["documented_skills"] == ["DraftSkill"]
        assert "graduation year" in saved["missing_fields"] and "skills" not in saved["missing_fields"]

        assert client.put("/profile", json={"skills": ["UpdatedSkill"]}).status_code == 200
        chat(client, "And after my edit?", thread_id=thread)
        assert json.loads(model.system_messages[-1].splitlines()[-1])["documented_skills"] == ["UpdatedSkill"]
        assert "DraftSkill" not in model.system_messages[-1]


def test_separate_accounts_only_receive_their_own_profile(tmp_path):
    model = ChatModel()
    with open_client(tmp_path, model) as first, TestClient(
        first.app, base_url="https://testserver", headers={"Origin": FRONTEND_ORIGIN},
    ) as second:
        for client, name in ((first, "first"), (second, "second")):
            sign_in(client, f"{name}@example.com")
            assert client.put("/profile", json={"skills": [name + "Synthetic"]}).status_code == 200
        first_chat = chat(first, "Tell me about my profile.")
        assert second.get(f"/chat/{first_chat['thread_id']}/history").status_code == 404
        chat(second, "Tell me about my profile.", stream=True)
        assert "firstSynthetic" in model.system_messages[0] and "secondSynthetic" not in model.system_messages[0]
        assert "secondSynthetic" in model.system_messages[-1] and "firstSynthetic" not in model.system_messages[-1]


def test_personalized_web_proposal_with_no_saved_profile_skips_providers(tmp_path, boards):
    model = ChatModel("search_web_job_leads", {"query": "remote internships"})
    with open_client(tmp_path, model) as client:
        sign_in(client, "missing@example.com")
        response = chat(client, REQUEST)
    error = json.loads(response["messages"][-1]["content"])
    assert not error["success"] and "save the draft" in error["error"]
    assert boards == []


def test_exploratory_web_search_remains_available(tmp_path, monkeypatch):
    class ExploratoryModel(ChatModel):
        def invoke(self, messages):
            if isinstance(messages[-1], ToolMessage):
                return AIMessage(content=messages[-1].content)
            return AIMessage(content="", tool_calls=[{
                "name": "search_web_job_leads", "id": "exploratory", "args": {"query": "public AI roles"},
            }])

    monkeypatch.setenv("TAVILY_API_KEY", "synthetic")
    seen = []
    monkeypatch.setattr("web_search_tool.search_web_leads", lambda **kwargs: seen.append(kwargs["query"]) or [])
    with open_client(tmp_path, ExploratoryModel()) as client:
        sign_in(client, "exploratory@example.com")
        response = chat(client, "Find public AI Engineer jobs on the web. Unverified leads are fine.")
    assert seen == ["public AI roles"]
    assert json.loads(response["messages"][-1]["content"])["data"]["count"] == 0
