import time

from uuid import uuid4

from auth_store import connect


class ThreadNotFoundError(Exception):
    pass


def init_thread_store():

    with connect() as conn:

        conn.executescript("""
            CREATE TABLE IF NOT EXISTS chat_threads (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                created_at INTEGER NOT NULL,

                FOREIGN KEY (user_id)
                    REFERENCES users(id)
                    ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_chat_threads_user
            ON chat_threads(user_id);
        """)

def create_thread(user_id: str) -> str:

    thread_id = str(uuid4())

    with connect() as conn:

        conn.execute(
            """
            INSERT INTO chat_threads (
                id,
                user_id,
                created_at
            )
            VALUES (?, ?, ?)
            """,
            (
                thread_id,
                user_id,
                int(time.time())
            )
        )

    return thread_id

def require_owned_thread(
    thread_id: str,
    user_id: str
) -> str:

    with connect() as conn:

        row = conn.execute(
            """
            SELECT id
            FROM chat_threads
            WHERE id = ?
              AND user_id = ?
            """,
            (thread_id, user_id)
        ).fetchone()

    if row is None:

        raise ThreadNotFoundError(
            "Thread not found"
        )

    return row["id"]

def resolve_thread(
    user_id: str,
    thread_id: str | None
) -> str:

    if thread_id is None:

        return create_thread(user_id)

    return require_owned_thread(
        thread_id,
        user_id
    )