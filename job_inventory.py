import json
import sqlite3

from pathlib import Path
from uuid import uuid4
from datetime import datetime, timezone
from contextlib import closing

from schemas import (
    DiscoveredJob,
    InventoryRecord,
    InventoryReport
)

from job_cache import content_fingerprint
from job_filters import deduplicate_jobs


DEFAULT_INVENTORY_PATH = Path("data/job_inventory.db")


def job_fingerprint(job: DiscoveredJob) -> str:

    content = job.model_dump(
        mode="json",
        exclude={
            "verified_at",
            "updated_at"
        }
    )

    normalized = json.dumps(
        content,
        sort_keys=True,
        ensure_ascii=False
    )

    return content_fingerprint(normalized)

class JobInventory:

    def __init__(
        self,
        db_path=DEFAULT_INVENTORY_PATH
    ):

        self.db_path = Path(db_path)

        self.db_path.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        self.init_db()

    def init_db(self):

        with closing(
            sqlite3.connect(self.db_path)
        ) as conn, conn:

            conn.execute("""
                CREATE TABLE IF NOT EXISTS job_inventory (

                    source TEXT NOT NULL,
                    board_token TEXT NOT NULL,
                    source_job_id TEXT NOT NULL,

                    job_json TEXT NOT NULL,
                    content_hash TEXT NOT NULL,

                    status TEXT NOT NULL CHECK (
                        status IN (
                            'observed',
                            'missing',
                            'unavailable'
                        )
                    ),

                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    last_changed_at TEXT NOT NULL,

                    last_seen_run TEXT NOT NULL,

                    PRIMARY KEY (
                        source,
                        board_token,
                        source_job_id
                    )
                )
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_inventory_status
                ON job_inventory(status)
            """)
    
    def _observe_job(
        self,
        conn,
        job: DiscoveredJob,
        run_id: str,
        now: str,
        report: InventoryReport
    ):

        key = (
            job.source,
            job.board_token,
            job.source_job_id
        )

        fingerprint = job_fingerprint(job)

        existing = conn.execute("""
            SELECT content_hash, status, last_seen_at
            FROM job_inventory

            WHERE source = ?
            AND board_token = ?
            AND source_job_id = ?
        """, key).fetchone()

        if existing is None:

            report.new_jobs.append(job)

        else:

            old_hash, old_status, last_seen_at = existing
            if job.verified_at and job.verified_at < datetime.fromisoformat(last_seen_at):
                return

            if old_hash != fingerprint:
                report.changed_jobs.append(job)

            else:
                report.unchanged_count += 1

            if old_status != "observed":
                report.reappeared_jobs.append(job)

        conn.execute("""
            INSERT INTO job_inventory (
                source,
                board_token,
                source_job_id,
                job_json,
                content_hash,
                status,
                first_seen_at,
                last_seen_at,
                last_changed_at,
                last_seen_run
            )

            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)

            ON CONFLICT (
                source,
                board_token,
                source_job_id
            )

            DO UPDATE SET

                job_json = excluded.job_json,

                last_changed_at = CASE
                    WHEN job_inventory.content_hash
                         != excluded.content_hash
                    THEN excluded.last_changed_at
                    ELSE job_inventory.last_changed_at
                END,

                content_hash = excluded.content_hash,
                status = 'observed',

                last_seen_at = excluded.last_seen_at,
                last_seen_run = excluded.last_seen_run
        """, (
            *key,
            job.model_dump_json(),
            fingerprint,
            "observed",
            now,
            now,
            now,
            run_id
        ))

    def record_discovery(
        self,
        jobs: list[DiscoveredJob],
        complete_source_ids: list[str],
        unavailable_keys: list[
            tuple[str, str, str]
        ] | None = None,
        *,
        verification_started_at: datetime | None = None,
    ) -> InventoryReport:

        report = InventoryReport()

        run_id = str(uuid4())

        now = datetime.now(
            timezone.utc
        ).isoformat()

        unique_jobs, _ = deduplicate_jobs(jobs)

        seen_keys = {
            (
                job.source,
                job.board_token,
                job.source_job_id
            )
            for job in unique_jobs
        }

        with closing(
            sqlite3.connect(self.db_path, timeout=10)
        ) as conn, conn:

            conn.execute("BEGIN IMMEDIATE")

            for job in unique_jobs:

                self._observe_job(
                    conn,
                    job,
                    run_id,
                    now,
                    report
                )

            for key in unavailable_keys or []:

                if key in seen_keys:
                    continue

                cursor = conn.execute("""
                    UPDATE job_inventory
                    SET status = 'unavailable'

                    WHERE source = ?
                    AND board_token = ?
                    AND source_job_id = ?
                    AND status != 'unavailable'
                    AND last_seen_at <= ?
                """, (*key, verification_started_at.isoformat() if verification_started_at else now))

                report.marked_unavailable_count += cursor.rowcount

            for source_id in complete_source_ids:

                source, board = source_id.split(":", 1)

                cursor = conn.execute("""
                    UPDATE job_inventory
                    SET status = 'missing'

                    WHERE source = ?
                    AND board_token = ?
                    AND last_seen_run != ?
                    AND status = 'observed'
                """, (
                    source,
                    board,
                    run_id
                ))

                report.marked_missing_count += cursor.rowcount

        return report

    def list_inventory(
        self,
        status: str | None = None
    ) -> list[InventoryRecord]:

        query = """
            SELECT
                job_json,
                status,
                first_seen_at,
                last_seen_at,
                last_changed_at
            FROM job_inventory
        """

        params = ()

        if status is not None:

            query += " WHERE status = ?"
            params = (status,)

        query += " ORDER BY first_seen_at DESC"

        with closing(
            sqlite3.connect(self.db_path)
        ) as conn:

            conn.row_factory = sqlite3.Row

            rows = conn.execute(
                query,
                params
            ).fetchall()

        return [
            InventoryRecord(
                job=DiscoveredJob.model_validate_json(
                    row["job_json"]
                ),
                status=row["status"],
                first_seen_at=row["first_seen_at"],
                last_seen_at=row["last_seen_at"],
                last_changed_at=row["last_changed_at"]
            )
            for row in rows
        ]
