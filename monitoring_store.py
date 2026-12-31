import sqlite3

from pathlib import Path
from contextlib import contextmanager, closing

from schemas import ScheduledWatch, WatchSettings


class MonitoringStore:

    def __init__(self, db_path: str | Path):

        self.db_path = Path(db_path)

        self.db_path.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        self.init_db()

    @contextmanager
    def connection(self):

        with closing(
            sqlite3.connect(self.db_path, timeout=10)
        ) as conn:

            conn.row_factory = sqlite3.Row

            with conn:
                yield conn

    def init_db(self):

        with self.connection() as conn:

            conn.execute("""
                CREATE TABLE IF NOT EXISTS job_watches (
                    watch_id TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL
                )
            """)

    def save_watch(self, watch: ScheduledWatch):

        with self.connection() as conn:

            conn.execute("""
                INSERT INTO job_watches (
                    watch_id,
                    payload_json
                )
                VALUES (?, ?)

                ON CONFLICT(watch_id) DO UPDATE SET
                    payload_json = excluded.payload_json
            """, (
                watch.watch_id,
                watch.model_dump_json()
            ))

        return watch

    def list_watches(self) -> list[ScheduledWatch]:

        with self.connection() as conn:

            rows = conn.execute("""
                SELECT payload_json
                FROM job_watches
            """).fetchall()

        return [
            ScheduledWatch.model_validate_json(
                row["payload_json"]
            )
            for row in rows
        ]

    def get_watch(
        self,
        watch_id: str
    ) -> ScheduledWatch | None:

        with self.connection() as conn:

            row = conn.execute("""
                SELECT payload_json
                FROM job_watches
                WHERE watch_id = ?
            """, (watch_id,)).fetchone()

        if row is None:
            return None

        return ScheduledWatch.model_validate_json(
            row["payload_json"]
        )

    def delete_watch(self, watch_id: str) -> bool:

        with self.connection() as conn:

            cursor = conn.execute("""
                DELETE FROM job_watches
                WHERE watch_id = ?
            """, (watch_id,))

            return cursor.rowcount > 0

    def update_watch(self, watch_id: str, settings: WatchSettings) -> ScheduledWatch | None:
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT payload_json FROM job_watches WHERE watch_id = ?", (watch_id,)
            ).fetchone()
            if row is None:
                return None
            previous = ScheduledWatch.model_validate_json(row["payload_json"])
            watch = ScheduledWatch(
                watch_id=previous.watch_id,
                created_at=previous.created_at,
                **settings.model_dump(),
            )
            conn.execute(
                "UPDATE job_watches SET payload_json = ? WHERE watch_id = ?",
                (watch.model_dump_json(), watch_id),
            )
            return watch
