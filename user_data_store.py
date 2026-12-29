import time

from auth_store import connect

from schemas import (
    CandidateProfile,
    JobSearchCriteria,
)


def init_user_data_store():

    with connect() as conn:

        conn.executescript("""
            CREATE TABLE IF NOT EXISTS candidate_profiles (
                user_id TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL,
                updated_at INTEGER NOT NULL,

                FOREIGN KEY (user_id)
                    REFERENCES users(id)
                    ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS job_preferences (
                user_id TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL,
                updated_at INTEGER NOT NULL,

                FOREIGN KEY (user_id)
                    REFERENCES users(id)
                    ON DELETE CASCADE
            );
        """)

def get_user_profile(
    user_id: str
) -> CandidateProfile | None:

    with connect() as conn:

        row = conn.execute(
            """
            SELECT payload_json
            FROM candidate_profiles
            WHERE user_id = ?
            """,
            (user_id,)
        ).fetchone()

    if row is None:
        return None

    return CandidateProfile.model_validate_json(
        row["payload_json"]
    )

def save_user_profile(
    user_id: str,
    profile: CandidateProfile
) -> CandidateProfile:

    with connect() as conn:

        conn.execute(
            """
            INSERT INTO candidate_profiles (
                user_id,
                payload_json,
                updated_at
            )
            VALUES (?, ?, ?)

            ON CONFLICT(user_id) DO UPDATE SET
                payload_json = excluded.payload_json,
                updated_at = excluded.updated_at
            """,
            (
                user_id,
                profile.model_dump_json(),
                int(time.time())
            )
        )

    return profile

def get_user_preferences(
    user_id: str
) -> JobSearchCriteria | None:

    with connect() as conn:

        row = conn.execute(
            """
            SELECT payload_json
            FROM job_preferences
            WHERE user_id = ?
            """,
            (user_id,)
        ).fetchone()

    if row is None:
        return None

    return JobSearchCriteria.model_validate_json(
        row["payload_json"]
    )


def save_user_preferences(
    user_id: str,
    preferences: JobSearchCriteria
) -> JobSearchCriteria:

    with connect() as conn:

        conn.execute(
            """
            INSERT INTO job_preferences (
                user_id,
                payload_json,
                updated_at
            )
            VALUES (?, ?, ?)

            ON CONFLICT(user_id) DO UPDATE SET
                payload_json = excluded.payload_json,
                updated_at = excluded.updated_at
            """,
            (
                user_id,
                preferences.model_dump_json(),
                int(time.time())
            )
        )

    return preferences