"""Declarative model and provider inputs for the isolated worker."""

import json
import re
from contextlib import ExitStack
from html import escape
from unittest.mock import patch
from urllib.parse import urlsplit

import requests
from langchain_core.messages import AIMessage
from pydantic import JsonValue, model_validator

from schemas import JobDescription
from .dataset_loader import PACKAGE_ROOT, ResolvedInput
from .schemas import (
    CandidateFixture, CaseInput, Category, DatasetModel, InitialState, ListingFixture, SearchFixture,
)
from .observations import Mode
from .search_models import ProviderResult


class FixtureError(RuntimeError):
    pass


class ScriptCall(DatasetModel):
    name: str
    args: dict[str, JsonValue]
    id: str
    job: str | None = None


class ScriptReply(DatasetModel):
    text: str = ""
    call: ScriptCall | None = None
    calls: tuple[ScriptCall, ...] = ()

    @model_validator(mode="after")
    def validate_batch(self):
        if self.call and self.calls:
            raise ValueError("use either call or calls")
        return self


class ModelFixtures(DatasetModel):
    extraction: dict[str, JobDescription]
    advice: dict[str, JsonValue]
    embeddings: dict[str, list[float]]


class WorkerInput(DatasetModel):
    category: Category
    case_id: str | None = None
    mode: Mode
    input: CaseInput
    candidate: CandidateFixture | None
    jobs: dict[str, ListingFixture]
    search_response: SearchFixture | None
    initial_state: InitialState | None
    script: tuple[tuple[ScriptReply, ...], ...]
    extractions: dict[str, JobDescription]
    model_fixtures: ModelFixtures
    capture_judge_context: bool = False
    capture_workflow: bool = False


class SimulationCatalog(DatasetModel):
    scripts: dict[str, tuple[tuple[ScriptReply, ...], ...]]
    jobs: dict[str, JobDescription]
    model: ModelFixtures

    @classmethod
    def load(cls):
        def read(name):
            return json.loads((PACKAGE_ROOT / "fixtures" / f"{name}.json").read_text(encoding="utf-8"))

        return cls(scripts=read("scripted_models"), jobs=read("extracted_jobs"), model=read("model_fixtures"))

    def worker_input(self, case_id: str, category: Category, mode: Mode, scenario: ResolvedInput):
        return WorkerInput(
            category=category,
            case_id=case_id,
            mode=mode,
            input=scenario.input,
            candidate=scenario.candidate,
            jobs=scenario.jobs,
            search_response=scenario.search_response,
            initial_state=scenario.initial_state,
            script=self.scripts.get(case_id, ()) if mode == "scripted" or category == "ranking" else (),
            extractions={key: self.jobs[key] for key in scenario.jobs if key in self.jobs},
            model_fixtures=self.model,
        )


class ScriptedModel:
    def __init__(self, jobs):
        self.jobs = jobs
        self.queue = []
        self.failure = None

    def arm(self, replies):
        self.queue = list(replies)
        self.failure = None

    def bind_tools(self, _tools):
        return self

    def invoke(self, _messages):
        if not self.queue:
            self.failure = "No scripted model response for this invocation"
            raise FixtureError(self.failure)
        reply = self.queue.pop(0)
        calls = []
        for call in (reply.call,) if reply.call else reply.calls:
            args = dict(call.args)
            if call.job is not None:
                args["jd"] = self.jobs[call.job].listing.description
            calls.append({"name": call.name, "args": args, "id": call.id})
        return AIMessage(content=reply.text, tool_calls=calls)


class FixtureChain:
    def __init__(self, invoke):
        self.invoke = invoke


class SimulatedProviders:
    def __init__(self, scenario: WorkerInput):
        from discovery_pipeline import format_job_description

        self.scenario = scenario
        self.jobs = {alias: item.listing for alias, item in scenario.jobs.items()}
        self.boards = {}
        self.postings = {}
        self.leads = []
        self.errors = []
        self.provider_results: list[ProviderResult] = []
        self.on_result = None
        self.job_keys = {(job.source, job.board_token, job.source_job_id): alias for alias, job in self.jobs.items()}
        self.extractions = dict(scenario.model_fixtures.extraction)
        for alias, job in self.jobs.items():
            extracted = scenario.extractions.get(alias)
            if extracted is None:
                continue
            extracted = extracted.model_copy(update={
                "company": job.company, "role": job.title,
                "employment_type": job.source_employment_type, "work_mode": job.source_work_mode,
            })
            self.extractions[job.description] = extracted
            self.extractions[format_job_description(job)] = extracted

        if scenario.search_response:
            for reply in scenario.search_response.responses:
                if reply.provider == "tavily":
                    self.leads.extend(reply.job_ids)
                    self.web_outcome = reply.outcome
                elif reply.target_job:
                    job = self.jobs[reply.target_job]
                    self.postings[reply.provider, reply.board, job.source_job_id] = (reply.http_status, {})
                else:
                    self.boards[reply.provider, reply.board] = (reply.outcome, list(reply.job_ids))
        elif scenario.category == "ranking":
            for alias, job in self.jobs.items():
                self.boards.setdefault((job.source, job.board_token), ("ok", []))[1].append(alias)

    def extract(self, inputs):
        key = inputs["jd"].strip()
        if key not in self.extractions:
            self.errors.append("Missing structured extraction fixture")
            raise FixtureError(self.errors[-1])
        return self.extractions[key].model_copy(deep=True)

    def embed_documents(self, documents):
        # Fixed vectors keep the orchestration test independent of Gemini embeddings.
        return [self.scenario.model_fixtures.embeddings.get(word, [0, 0, 1]) for word in documents]

    def sources(self):
        from job_sources.greenhouse import GreenhouseSource
        from job_sources.lever import LeverSource

        return [
            (GreenhouseSource if provider == "greenhouse" else LeverSource)(
                board, self.jobs[ids[0]].company if ids else "Synthetic board",
            )
            for (provider, board), (_, ids) in self.boards.items()
        ]

    def row(self, alias):
        job = self.jobs[alias]
        if job.source == "greenhouse":
            return {
                "id": job.source_job_id, "title": job.title, "location": {"name": job.location},
                "content": escape(job.description), "absolute_url": str(job.application_link),
                "updated_at": job.updated_at.isoformat() if job.updated_at else None,
            }
        return {
            "id": job.source_job_id, "text": job.title, "hostedUrl": str(job.application_link),
            "descriptionPlain": job.description, "workplaceType": job.source_work_mode,
            "categories": {"location": job.location, "commitment": job.source_employment_type},
        }

    def record_result(self, result):
        self.provider_results.append(result)
        if self.on_result:
            self.on_result(result)

    def http_get(self, url, *, params=None, **_kwargs):
        parsed = urlsplit(url)
        greenhouse = re.fullmatch(r"/v1/boards/([^/]+)/jobs(?:/(\d+))?", parsed.path)
        lever = re.fullmatch(r"/v0/postings/([^/]+)(?:/([^/]+))?", parsed.path)
        if parsed.hostname == "boards-api.greenhouse.io" and greenhouse:
            provider, (board, posting) = "greenhouse", greenhouse.groups()
        elif parsed.hostname == "api.lever.co" and lever:
            provider, (board, posting) = "lever", lever.groups()
        else:
            self.errors.append("Unexpected fixture HTTP destination")
            raise FixtureError(self.errors[-1])

        status = 200
        if posting is not None:
            status, payload = self.postings.get((provider, board, posting), (404, {}))
            identity = self.job_keys.get((provider, board, posting), f"{provider}:{board}:{posting}")
            self.record_result(ProviderResult(
                source=f"{provider}:{board}", endpoint="posting",
                outcome="unavailable" if status in {404, 410} else "ok", http_status=status, jobs=(identity,),
            ))
        else:
            outcome, ids = self.boards[provider, board]
            returned = ids if provider == "greenhouse" else ids[(params or {}).get("skip", 0):]
            self.record_result(ProviderResult(
                source=f"{provider}:{board}", endpoint="board", outcome=outcome,
                http_status=None if outcome == "timeout" else status, jobs=tuple(returned),
            ))
            if outcome == "timeout":
                raise requests.Timeout("Simulated provider timeout")
            if outcome == "malformed":
                payload = {"unexpected": []}
            elif provider == "greenhouse":
                payload = {"jobs": [self.row(alias) for alias in returned]}
            else:
                payload = [self.row(alias) for alias in returned]
        response = requests.Response()
        response.status_code = status
        response.encoding = "utf-8"
        response._content = json.dumps(payload).encode("utf-8")
        response.url = url
        return response

    def tavily_search(self, **kwargs):
        results = []
        outcome = getattr(self, "web_outcome", "ok")
        leads = self.leads[:kwargs["max_results"]]
        self.record_result(ProviderResult(
            source="tavily", endpoint="lead_search", outcome=outcome,
            http_status=None if outcome == "timeout" else 200, jobs=tuple(leads),
        ))
        if outcome == "timeout":
            raise requests.Timeout("Simulated provider timeout")
        if outcome == "malformed":
            return {"unexpected": []}
        for alias in leads:
            job = self.jobs[alias]
            base = (
                f"https://job-boards.greenhouse.io/{job.board_token}/jobs"
                if job.source == "greenhouse" else f"https://jobs.lever.co/{job.board_token}"
            )
            results.append({"url": f"{base}/{job.source_job_id}", "title": job.title})
        return {"results": results}

    def install(self, stack: ExitStack):
        import analyzer
        import api.main
        import discovery_tool
        import hybrid_matcher
        import semantic_matcher
        import web_discovery

        stack.enter_context(patch.object(requests, "get", self.http_get))
        stack.enter_context(patch.object(discovery_tool, "get_job_sources", self.sources))
        stack.enter_context(patch.object(api.main, "get_job_sources", self.sources))
        stack.enter_context(patch.object(
            web_discovery, "TavilyClient", lambda **_: _TavilyFixture(self.tavily_search),
        ))
        if self.scenario.mode == "scripted" or self.scenario.category in {"eligibility", "ranking"}:
            stack.enter_context(patch.object(analyzer, "get_job_chain", lambda: FixtureChain(self.extract)))
            stack.enter_context(patch.object(semantic_matcher, "get_embedding_model", lambda: self))
            stack.enter_context(patch.object(hybrid_matcher, "get_advice_chain", lambda: FixtureChain(
                lambda _: self.scenario.model_fixtures.advice,
            )))


class _TavilyFixture:
    def __init__(self, search):
        self.search = search
