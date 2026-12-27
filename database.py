import sqlite3

from pathlib import Path
from contextlib import contextmanager, closing

from schemas import ApplicationRecord, ApplicationStatus


DB_PATH = Path("data/applications.db")


@contextmanager
def get_connection(db_path=DB_PATH):

    with closing(sqlite3.connect(db_path)) as conn:

        conn.row_factory = sqlite3.Row

        with conn:
            yield conn


def init_db(db_path=DB_PATH):

    Path(db_path).parent.mkdir(
        parents=True,
        exist_ok=True
    )

    with get_connection(db_path) as conn:

        conn.execute("""
            CREATE TABLE IF NOT EXISTS applications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,

                company TEXT NOT NULL,

                role TEXT NOT NULL,

                application_link TEXT,

                status TEXT NOT NULL DEFAULT 'Interested'
                    CHECK (
                        status IN (
                            'Interested',
                            'Applied',
                            'Interviewing',
                            'Offer',
                            'Rejected',
                            'Withdrawn'
                        )
                    ),

                created_at TEXT NOT NULL
                    DEFAULT CURRENT_TIMESTAMP,

                updated_at TEXT NOT NULL
                    DEFAULT CURRENT_TIMESTAMP
            )
        """)

def add_application(
    company: str,
    role: str,
    application_link: str | None = None,
    status: ApplicationStatus = "Interested",
    *,
    db_path=DB_PATH
) -> int:

    company = company.strip()
    role = role.strip()

    if not company or not role:
        raise ValueError("Company and role are required")

    with get_connection(db_path) as conn:

        cur = conn.execute("""
            INSERT INTO applications (
                company,
                role,
                application_link,
                status
            )
            VALUES (?, ?, ?, ?)
        """, (company, role, application_link, status))

        return int(cur.lastrowid)


def get_application(
    application_id: int,
    *,
    db_path=DB_PATH
) -> ApplicationRecord:

    with get_connection(db_path) as conn:

        row = conn.execute("""
            SELECT *
            FROM applications
            WHERE id = ?
        """, (application_id,)).fetchone()

        if row is None:
            raise LookupError("Application not found")

        return ApplicationRecord.model_validate(dict(row))


def list_applications(
    status: ApplicationStatus | None = None,
    *,
    db_path=DB_PATH
) -> list[ApplicationRecord]:

    with get_connection(db_path) as conn:

        if status is None:

            rows = conn.execute("""
                SELECT *
                FROM applications
                ORDER BY id DESC
            """).fetchall()

        else:

            rows = conn.execute("""
                SELECT *
                FROM applications
                WHERE status = ?
                ORDER BY id DESC
            """, (status,)).fetchall()

        return [
            ApplicationRecord.model_validate(dict(row))
            for row in rows
        ]


def update_application_status(
    application_id: int,
    status: ApplicationStatus,
    *,
    db_path=DB_PATH
) -> ApplicationRecord:

    with get_connection(db_path) as conn:

        cur = conn.execute("""
            UPDATE applications
            SET status = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (status, application_id))

        if cur.rowcount == 0:
            raise LookupError("Application not found")

        row = conn.execute("""
            SELECT *
            FROM applications
            WHERE id = ?
        """, (application_id,)).fetchone()

        return ApplicationRecord.model_validate(dict(row))


