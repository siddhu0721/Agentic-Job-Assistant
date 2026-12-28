import pytest

from tools import create_tools


@pytest.fixture
def tools(tmp_path):

    return {
        t.name: t
        for t in create_tools(tmp_path / "test.db")
    }


def test_track_job(tools):

    result = tools["track_job"].invoke({
        "company": "ABC",
        "role": "AI Engineer"
    })

    assert result["company"] == "ABC"
    assert result["status"] == "Interested"


def test_list_jobs(tools):

    tools["track_job"].invoke({
        "company": "ABC",
        "role": "SDE"
    })

    result = tools["list_jobs"].invoke({})

    assert len(result) == 1


def test_update_job_status(tools):

    record = tools["track_job"].invoke({
        "company": "ABC",
        "role": "SDE"
    })

    result = tools["update_job_status"].invoke({
        "application_id": record["id"],
        "status": "Applied"
    })

    assert result["status"] == "Applied"

def test_idempotent_write(tools):

    args = {
        "company": "ABC",
        "role": "AI Engineer",
        "operation_id": "test-operation-1"
    }

    first = tools["track_job"].invoke(args)

    second = tools["track_job"].invoke(args)

    records = tools["list_jobs"].invoke({})

    assert len(records) == 1

    assert first == second

def test_operation_conflict(tools):

    tools["track_job"].invoke({
        "company": "ABC",
        "role": "SDE",
        "operation_id": "same-operation"
    })

    with pytest.raises(ValueError):

        tools["track_job"].invoke({
            "company": "XYZ",
            "role": "SDE",
            "operation_id": "same-operation"
        })