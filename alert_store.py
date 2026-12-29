import json
import sqlite3

from pathlib import Path
from contextlib import closing

from schemas import DiscoveredJob


class AlertStore:

    def __init__(
        self,
        db_path="data/alerts.db"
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
                CREATE TABLE IF NOT EXISTS job_alerts (

                    id INTEGER PRIMARY KEY AUTOINCREMENT,

                    watch_id TEXT NOT NULL,
                    source TEXT NOT NULL,
                    board_token TEXT NOT NULL,
                    source_job_id TEXT NOT NULL,

                    payload_json TEXT NOT NULL,

                    created_at TEXT
                        DEFAULT CURRENT_TIMESTAMP,

                    is_read INTEGER DEFAULT 0,

                    UNIQUE (
                        watch_id,
                        source,
                        board_token,
                        source_job_id
                    )
                )
            """)

    def add_alert(
        self,
        watch_id: str,
        job: DiscoveredJob,
        payload: dict
    ) -> bool:

        with closing(
            sqlite3.connect(self.db_path, timeout=10)
        ) as conn, conn:

            cursor = conn.execute("""
                INSERT INTO job_alerts (
                    watch_id,
                    source,
                    board_token,
                    source_job_id,
                    payload_json
                )

                VALUES (?, ?, ?, ?, ?)

                ON CONFLICT (
                    watch_id,
                    source,
                    board_token,
                    source_job_id
                )

                DO NOTHING
            """, (
                watch_id,
                job.source,
                job.board_token,
                job.source_job_id,
                json.dumps(payload)
            ))

            return cursor.rowcount == 1

    def list_unread(self) -> list[dict]:

        with closing(
            sqlite3.connect(self.db_path)
        ) as conn:

            conn.row_factory = sqlite3.Row

            rows = conn.execute("""
                SELECT *
                FROM job_alerts
                WHERE is_read = 0
                ORDER BY created_at DESC
            """).fetchall()

        return [
            {
                "id": row["id"],
                "watch_id": row["watch_id"],
                "created_at": row["created_at"],
                "job": json.loads(row["payload_json"])
            }
            for row in rows
        ]

    def mark_read(self, alert_id: int) -> bool:

        with closing(
            sqlite3.connect(self.db_path)
        ) as conn, conn:

            cursor = conn.execute("""
                UPDATE job_alerts

                SET is_read = 1

                WHERE id = ?
            """, (alert_id,))

            return cursor.rowcount == 1