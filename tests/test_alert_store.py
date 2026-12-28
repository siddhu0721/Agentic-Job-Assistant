from alert_store import AlertStore
from schemas import DiscoveredJob


def test_alert_deduplication(tmp_path):

    store = AlertStore(
        tmp_path / "alerts.db"
    )

    job = DiscoveredJob(
        source="greenhouse",
        board_token="example",
        source_job_id="101",
        company="Example",
        title="AI Engineer",
        description="Python required",
        application_link="https://example.com/jobs/101"
    )

    payload = {"title": job.title}

    assert store.add_alert(
        "watch1", job, payload
    )

    assert not store.add_alert(
        "watch1", job, payload
    )

    assert store.add_alert(
        "watch2", job, payload
    )

    assert len(store.list_unread()) == 2

    alert_id = store.list_unread()[0]["id"]

    store.mark_read(alert_id)

    assert len(store.list_unread()) == 1