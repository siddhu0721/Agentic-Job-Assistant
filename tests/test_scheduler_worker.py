from datetime import datetime, timedelta, timezone
from threading import Event
import pytest
from filelock import FileLock
from fastapi.testclient import TestClient
from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED

from apscheduler.schedulers.background import (
    BackgroundScheduler,
)

import scheduler_worker
import auth_store
import user_storage
from alert_store import AlertStore
from api.main import create_app
from background_jobs import run_watch_for_user
from conftest import sign_in
from monitoring_store import MonitoringStore
from schemas import CandidateProfile, DiscoveredJob, JobDescription, JobSearchCriteria, ScheduledWatch
from settings import FRONTEND_ORIGIN
from user_storage import get_storage_for_user
from user_data_store import init_user_data_store, save_user_profile


def test_duplicate_scheduler_worker_cannot_start(tmp_path, monkeypatch):
    monkeypatch.setattr(scheduler_worker, "DB_PATH", tmp_path / "auth.sqlite3")
    with FileLock(str(tmp_path / "scheduler-worker.lock")):
        with pytest.raises(SystemExit) as stopped:
            scheduler_worker.main()
    assert stopped.value.code == 1
    assert not (tmp_path / "auth.sqlite3").exists()


def test_reconciled_interval_executes_a_real_watch_job(tmp_path, monkeypatch):
    monkeypatch.setattr(auth_store, "DB_PATH", tmp_path / "auth.sqlite3")
    monkeypatch.setattr(user_storage, "USER_DATA_ROOT", tmp_path / "users")
    auth_store.init_auth_store()
    init_user_data_store()
    owner = auth_store.create_user("scheduled@example.com", "synthetic-password-123")
    save_user_profile(owner.id, CandidateProfile(skills=["Python"]))
    storage = get_storage_for_user(owner.id)

    class Source:
        source_id = "greenhouse:scheduled"

        def fetch_jobs(self):
            return [DiscoveredJob(
                source="greenhouse", board_token="scheduled", source_job_id="1",
                company="Example", title="Engineer", description="Python",
                application_link="https://example.org/jobs/1",
            )]

    monkeypatch.setattr("job_worker.get_job_sources", lambda: [Source()])
    monkeypatch.setattr("discovery_pipeline.analyze_job", lambda _: JobDescription(required_skills=["Python"]))
    watch = ScheduledWatch(
        watch_id="scheduled", criteria=JobSearchCriteria(), interval_minutes=1,
        created_at=datetime.now(timezone.utc) + timedelta(seconds=1),
    )
    MonitoringStore(storage.monitoring_db).save_watch(watch)
    scheduler = BackgroundScheduler(timezone=timezone.utc)
    finished = Event()
    outcomes = []

    def record(event):
        outcomes.append(event)
        finished.set()

    scheduler.add_listener(record, EVENT_JOB_ERROR | EVENT_JOB_EXECUTED)
    scheduler.start(paused=True)
    try:
        scheduler_worker.reconcile_watches(scheduler, {})
        scheduler.resume()
        assert finished.wait(6)
        assert outcomes[0].exception is None
        assert outcomes[0].job_id == f"watch:{owner.id}:scheduled"
        assert AlertStore(storage.monitoring_db).list_unread()[0]["watch_id"] == "scheduled"
    finally:
        scheduler.shutdown()
from watch_adapter import WatchSpec


def test_multi_user_watch_scheduling(monkeypatch):

    scheduler = BackgroundScheduler(
        timezone=timezone.utc
    )

    scheduler.start(paused=True)

    try:
        monkeypatch.setattr(
            scheduler_worker,
            "list_user_ids",
            lambda: ["user-a", "user-b"],
        )

        monkeypatch.setattr(
            scheduler_worker,
            "get_storage_for_user",
            lambda user_id: user_id,
        )

        monkeypatch.setattr(
            scheduler_worker,
            "list_enabled_watch_specs",
            lambda storage: [
                WatchSpec(
                    watch_id="123",
                    interval_minutes=30,
                    start_at=datetime(
                        2026, 1, 1,
                        tzinfo=timezone.utc,
                    ),
                )
            ],
        )

        signatures = {}

        scheduler_worker.reconcile_watches(
            scheduler,
            signatures,
        )

        assert scheduler.get_job("watch:user-a:123")
        assert scheduler.get_job("watch:user-b:123")

        original = scheduler.get_job(
            "watch:user-a:123"
        ).next_run_time

        scheduler_worker.reconcile_watches(
            scheduler,
            signatures,
        )

        assert scheduler.get_job(
            "watch:user-a:123"
        ).next_run_time == original

        monkeypatch.setattr(
            scheduler_worker,
            "list_user_ids",
            lambda: ["user-b"],
        )

        scheduler_worker.reconcile_watches(
            scheduler,
            signatures,
        )

        assert scheduler.get_job(
            "watch:user-a:123"
        ) is None

        assert scheduler.get_job("watch:user-b:123")

    finally:
        scheduler.shutdown()


def test_reconciliation_preserves_jobs_on_store_failure_and_applies_changes(monkeypatch):
    scheduler = BackgroundScheduler(timezone=timezone.utc)
    scheduler.start(paused=True)
    try:
        monkeypatch.setattr(scheduler_worker, "list_user_ids", lambda: ["user"])
        monkeypatch.setattr(scheduler_worker, "get_storage_for_user", lambda user_id: user_id)
        anchor = datetime(2026, 1, 1, tzinfo=timezone.utc)
        monkeypatch.setattr(scheduler_worker, "list_enabled_watch_specs", lambda _: [WatchSpec("id", 30, anchor)])
        signatures = {}
        scheduler_worker.reconcile_watches(scheduler, signatures)
        first_job = scheduler.get_job("watch:user:id")
        assert first_job

        def unavailable(_):
            raise OSError("Temporary read failure")

        monkeypatch.setattr(scheduler_worker, "list_enabled_watch_specs", unavailable)
        scheduler_worker.reconcile_watches(scheduler, signatures)
        assert scheduler.get_job(first_job.id).next_run_time == first_job.next_run_time
        monkeypatch.setattr(scheduler_worker, "list_enabled_watch_specs", lambda _: [WatchSpec("id", 45, anchor)])
        scheduler_worker.reconcile_watches(scheduler, signatures)
        assert scheduler.get_job(first_job.id).trigger.interval.total_seconds() == 45 * 60
        monkeypatch.setattr(scheduler_worker, "list_enabled_watch_specs", lambda _: [])
        scheduler_worker.reconcile_watches(scheduler, signatures)
        assert scheduler.get_job(first_job.id) is None
    finally:
        scheduler.shutdown()


def test_watches_use_latest_profiles_and_owner_scoped_alerts_and_cache(tmp_path, monkeypatch):
    app = create_app(tmp_path)
    kwargs = {"base_url": "https://testserver", "headers": {"Origin": FRONTEND_ORIGIN}}

    class Source:
        source_id = "greenhouse:test"

        def fetch_jobs(self):
            return [DiscoveredJob(
                source="greenhouse", board_token="test", source_job_id="9",
                company="Example", title="Engineer", description="Python",
                application_link="https://example.org/jobs/9",
            )]

    extracted = []

    def analyze(text):
        extracted.append(text)
        return JobDescription(required_skills=["Python"], min_experience=1)

    monkeypatch.setattr("job_worker.get_job_sources", lambda: [Source()])
    monkeypatch.setattr("discovery_pipeline.analyze_job", analyze)

    with TestClient(app, **kwargs) as a, TestClient(app, **kwargs) as b:
        user_a = sign_in(a, "alice@example.com")["id"]
        user_b = sign_in(b, "bob@example.com")["id"]
        settings = {"criteria": {"role_keywords": ["Engineer"]}, "min_relevance": 80}
        watch_a = a.post("/watches", json=settings).json()
        watch_b = b.post("/watches", json=settings).json()
        assert b.put(f"/watches/{watch_a['watch_id']}", json=settings).status_code == 404

        for client, skills in ((a, ["Python"]), (b, ["SQL"])):
            assert client.put("/profile", json={
                "skills": skills, "professional_experience_years": 1
            }).status_code == 200

        def run(user, watch):
            run_watch_for_user(
                user, watch["watch_id"], auth_db_path=app.state.auth_db_path,
                user_data_root=app.state.user_data_root,
            )

        run(user_a, watch_a)
        run(user_b, watch_b)
        assert a.get("/alerts").json()[0]["id"] == 1
        assert b.get("/alerts").json() == []
        assert len(extracted) == 2
        assert len(a.get("/jobs").json()) == len(b.get("/jobs").json()) == 1
        for user in (user_a, user_b):
            storage = get_storage_for_user(user, app.state.user_data_root)
            assert storage.analysis_cache_db.is_file()

        assert b.put("/profile", json={
            "skills": ["Python"], "professional_experience_years": 1
        }).status_code == 200
        run(user_b, watch_b)
        assert len(extracted) == 2
        assert b.get("/alerts").json()[0]["id"] == 1
        assert a.patch("/alerts/1/read").status_code == 204
        assert a.get("/alerts").json() == []
        assert len(b.get("/alerts").json()) == 1
        run(user_a, watch_a)
        assert a.get("/alerts").json() == []

        disabled = b.put(f"/watches/{watch_b['watch_id']}", json={**settings, "enabled": False})
        assert disabled.json()["created_at"] == watch_b["created_at"]
        assert not disabled.json()["enabled"]
        run(user_b, watch_b)
        assert len(extracted) == 2
        assert b.delete(f"/watches/{watch_b['watch_id']}").status_code == 204
        assert b.get("/watches").json() == []
