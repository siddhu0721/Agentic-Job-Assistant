import pytest

from database import (
    init_db,
    add_application,
    get_application,
    list_applications,
    update_application_status
)


@pytest.fixture
def db(tmp_path):

    path = tmp_path / "test.db"

    init_db(path)

    return path


def test_add_application(db):

    app_id = add_application(
        "ABC",
        "Software Engineer",
        db_path=db
    )

    app = get_application(app_id, db_path=db)

    assert app.company == "ABC"
    assert app.status == "Interested"


def test_update_status(db):

    app_id = add_application(
        "ABC",
        "AI Engineer",
        db_path=db
    )

    app = update_application_status(
        app_id,
        "Applied",
        db_path=db
    )

    assert app.status == "Applied"


def test_filter_applications(db):

    add_application("ABC", "SDE", db_path=db)

    add_application(
        "XYZ",
        "AI Engineer",
        status="Applied",
        db_path=db
    )

    result = list_applications(
        status="Applied",
        db_path=db
    )

    assert len(result) == 1
    assert result[0].company == "XYZ"


def test_invalid_id(db):

    with pytest.raises(LookupError):

        get_application(999, db_path=db)