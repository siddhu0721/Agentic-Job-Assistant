import sqlite3
import json
from uuid import uuid4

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

        conn.execute("""
            CREATE TABLE IF NOT EXISTS tool_executions (
                operation_id TEXT PRIMARY KEY,
                request_json TEXT NOT NULL,
                result_json TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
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


def execute_write_once(
    action: str,
    args: dict,
    operation_id: str | None = None,
    *,
    db_path=DB_PATH
) -> dict:

    operation_id = operation_id or str(uuid4())

    request = json.dumps(
        {
            "action": action,
            "args": args
        },
        sort_keys=True
    )

    with get_connection(db_path) as conn:

        conn.execute("BEGIN IMMEDIATE")

        previous = conn.execute("""
            SELECT request_json, result_json
            FROM tool_executions
            WHERE operation_id = ?
        """, (operation_id,)).fetchone()

        if previous is not None:

            if previous["request_json"] != request:
                raise ValueError("Operation ID conflict")

            return json.loads(previous["result_json"])

        if action == "track_job":

            company = args["company"].strip()
            role = args["role"].strip()

            if not company or not role:
                raise ValueError("Company and role are required")

            cur = conn.execute("""
                INSERT INTO applications (
                    company, role, application_link, status
                )
                VALUES (?, ?, ?, ?)
            """, (
                company,
                role,
                args.get("application_link"),
                args.get("status", "Interested")
            ))

            app_id = cur.lastrowid

        elif action == "update_job_status":

            app_id = args["application_id"]

            cur = conn.execute("""
                UPDATE applications
                SET status = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
            """, (args["status"], app_id))

            if cur.rowcount == 0:
                raise LookupError("Application not found")

        else:

            raise ValueError("Unsupported write operation")

        row = conn.execute("""
            SELECT * FROM applications WHERE id = ?
        """, (app_id,)).fetchone()

        result = ApplicationRecord.model_validate(
            dict(row)
        ).model_dump(mode="json")

        conn.execute("""
            INSERT INTO tool_executions (
                operation_id,
                request_json,
                result_json
            )
            VALUES (?, ?, ?)
        """, (
            operation_id,
            request,
            json.dumps(result)
        ))

        return result
