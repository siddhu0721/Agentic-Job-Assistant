import hashlib
import sqlite3

from pathlib import Path
from contextlib import contextmanager, closing
from pydantic import ValidationError

from schemas import DiscoveredJob, JobDescription


DEFAULT_CACHE_PATH = Path("data/job_cache.db")

EXTRACTOR_VERSION = "jd-v1"


def content_fingerprint(text: str) -> str:

    return hashlib.sha256(
        text.encode("utf-8")
    ).hexdigest()


class JobCache:

    def __init__(self, db_path=DEFAULT_CACHE_PATH):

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

            with conn:
                yield conn

    def init_db(self):

        with self.connection() as conn:

            conn.execute("""
                CREATE TABLE IF NOT EXISTS job_cache (
                    source TEXT NOT NULL,
                    board_token TEXT NOT NULL,
                    source_job_id TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    extractor_version TEXT NOT NULL,
                    analysis_json TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,

                    PRIMARY KEY (
                        source,
                        board_token,
                        source_job_id,
                        content_hash,
                        extractor_version
                    )
                )
            """)

    def get(
        self,
        job: DiscoveredJob,
        content_hash: str,
        version: str = EXTRACTOR_VERSION
        ) -> JobDescription | None:

        with self.connection() as conn:

            row = conn.execute("""
                SELECT analysis_json
                FROM job_cache

                WHERE source = ?
                AND board_token = ?
                AND source_job_id = ?
                AND content_hash = ?
                AND extractor_version = ?
            """, (
                job.source,
                job.board_token,
                job.source_job_id,
                content_hash,
                version
            )).fetchone()

        if row is None:
            return None

        try:
            return JobDescription.model_validate_json(
                row[0]
            )

        except ValidationError:
            return None

    def put(
        self,
        job: DiscoveredJob,
        content_hash: str,
        analysis: JobDescription,
        version: str = EXTRACTOR_VERSION
    ):

        with self.connection() as conn:

            conn.execute("""
                INSERT INTO job_cache (
                    source,
                    board_token,
                    source_job_id,
                    content_hash,
                    extractor_version,
                    analysis_json
                )

                VALUES (?, ?, ?, ?, ?, ?)

                ON CONFLICT (
                    source,
                    board_token,
                    source_job_id,
                    content_hash,
                    extractor_version
                )

                DO UPDATE SET
                    analysis_json = excluded.analysis_json,
                    created_at = CURRENT_TIMESTAMP
            """, (
                job.source,
                job.board_token,
                job.source_job_id,
                content_hash,
                version,
                analysis.model_dump_json()
            ))