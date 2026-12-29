import hashlib
import secrets
import sqlite3
import time
import os

from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from pwdlib import PasswordHash

from schemas import UserPublic


DB_PATH = Path(
    os.getenv(
        "AUTH_DB_PATH",
        str(
            Path(__file__).resolve().parent
            / "data"
            / "auth.sqlite3"
        )
    )
)

SESSION_TTL = 24 * 60 * 60  # 24 hours

password_hasher = PasswordHash.recommended()

_dummy_hash: str | None = None


@contextmanager
def connect():

    conn = sqlite3.connect(DB_PATH, timeout=5)

    conn.row_factory = sqlite3.Row

    conn.execute("PRAGMA foreign_keys = ON")

    try:
        with conn:
            yield conn

    finally:
        conn.close()


def init_auth_store():

    global _dummy_hash

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    with connect() as conn:

        conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                expires_at INTEGER NOT NULL,

                FOREIGN KEY (user_id)
                    REFERENCES users(id)
                    ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_sessions_user
            ON sessions(user_id);

            CREATE INDEX IF NOT EXISTS idx_sessions_expiry
            ON sessions(expires_at);
        """)

    _dummy_hash = password_hasher.hash(
        secrets.token_urlsafe(32)
    )

class DuplicateEmailError(Exception):
    pass


def create_user(
    email: str,
    password: str
) -> UserPublic:

    normalized_email = email.strip().casefold()

    user_id = str(uuid4())

    hashed_password = password_hasher.hash(password)

    try:

        with connect() as conn:

            conn.execute(
                """
                INSERT INTO users (
                    id,
                    email,
                    password_hash
                )
                VALUES (?, ?, ?)
                """,
                (
                    user_id,
                    normalized_email,
                    hashed_password
                )
            )

    except sqlite3.IntegrityError as error:

        raise DuplicateEmailError(
            "Unable to register email"
        ) from error

    return UserPublic(
        id=user_id,
        email=normalized_email
    )

def authenticate_user(
    email: str,
    password: str
) -> UserPublic | None:

    normalized_email = email.strip().casefold()

    with connect() as conn:

        row = conn.execute(
            """
            SELECT id, email, password_hash
            FROM users
            WHERE email = ?
            """,
            (normalized_email,)
        ).fetchone()

    stored_hash = (
        row["password_hash"]
        if row is not None
        else _dummy_hash
    )

    if stored_hash is None:
        raise RuntimeError(
            "Authentication store not initialized"
        )

    valid = password_hasher.verify(
        password,
        stored_hash
    )

    if row is None or not valid:
        return None

    return UserPublic(
        id=row["id"],
        email=row["email"]
    )

def hash_token(token: str) -> str:

    return hashlib.sha256(
        token.encode("utf-8")
    ).hexdigest()


def create_session(
    user_id: str,
    previous_token: str | None = None
) -> str:

    token = secrets.token_urlsafe(32)

    token_hash = hash_token(token)

    now = int(time.time())

    expires_at = now + SESSION_TTL

    with connect() as conn:

        conn.execute(
            "DELETE FROM sessions WHERE expires_at <= ?",
            (now,)
        )

        if previous_token:

            conn.execute(
                "DELETE FROM sessions WHERE token_hash = ?",
                (hash_token(previous_token),)
            )

        conn.execute(
            """
            INSERT INTO sessions (
                token_hash,
                user_id,
                expires_at
            )
            VALUES (?, ?, ?)
            """,
            (token_hash, user_id, expires_at)
        )

    return token

def get_session_user(
    token: str
) -> UserPublic | None:

    with connect() as conn:

        row = conn.execute(
            """
            SELECT users.id, users.email

            FROM sessions

            JOIN users
                ON users.id = sessions.user_id

            WHERE sessions.token_hash = ?
                AND sessions.expires_at > ?
            """,
            (
                hash_token(token),
                int(time.time())
            )
        ).fetchone()

    if row is None:
        return None

    return UserPublic(
        id=row["id"],
        email=row["email"]
    )

def delete_session(token: str) -> None:

    with connect() as conn:

        conn.execute(
            """
            DELETE FROM sessions
            WHERE token_hash = ?
            """,
            (hash_token(token),)
        )