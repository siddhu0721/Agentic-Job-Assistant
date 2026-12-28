from job_inventory import JobInventory
from schemas import DiscoveredJob


def make_job(description="Python required"):

    return DiscoveredJob(
        source="greenhouse",
        board_token="example",
        source_job_id="101",
        company="Example Company",
        title="AI Engineer",
        description=description,
        application_link="https://example.com/jobs/101"
    )


def test_job_lifecycle(tmp_path):

    inventory = JobInventory(
        tmp_path / "inventory.db"
    )

    job = make_job()

    first = inventory.record_discovery(
        [job],
        ["greenhouse:example"]
    )

    assert len(first.new_jobs) == 1

    second = inventory.record_discovery(
        [job],
        ["greenhouse:example"]
    )

    assert second.unchanged_count == 1

    updated = make_job("Python and LangGraph required")

    third = inventory.record_discovery(
        [updated],
        ["greenhouse:example"]
    )

    assert len(third.changed_jobs) == 1

    fourth = inventory.record_discovery(
        [],
        ["greenhouse:example"]
    )

    assert fourth.marked_missing_count == 1

    fifth = inventory.record_discovery(
        [updated],
        ["greenhouse:example"]
    )

    assert len(fifth.reappeared_jobs) == 1

def test_failed_source_preserves_status(tmp_path):

    inventory = JobInventory(
        tmp_path / "inventory.db"
    )

    inventory.record_discovery(
        [make_job()],
        ["greenhouse:example"]
    )

    inventory.record_discovery(
        [],
        []
    )

    records = inventory.list_inventory()

    assert records[0].status == "observed"