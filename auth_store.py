import hashlib
import re
import secrets
import sqlite3
import time

from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from pwdlib import PasswordHash
from pwdlib.exceptions import HashVerificationError, UnknownHashError

from schemas import UserPublic
from settings import AUTH_DB_PATH as DB_PATH

SESSION_TTL = 24 * 60 * 60  # 24 hours
TOKEN_FORMAT = re.compile(r"[A-Za-z0-9_-]{43}")

password_hasher = PasswordHash.recommended()

_dummy_hash: str | None = None


@contextmanager
def connect(db_path=None):

    conn = sqlite3.connect(db_path or DB_PATH, timeout=5)

    conn.row_factory = sqlite3.Row

    conn.execute("PRAGMA foreign_keys = ON")

    try:
        with conn:
            yield conn

    finally:
        conn.close()


def init_auth_store(db_path=None):

    global _dummy_hash

    Path(db_path or DB_PATH).parent.mkdir(parents=True, exist_ok=True)

    with connect(db_path) as conn:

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


def normalize_email(email: str) -> str:
    return email.strip().casefold()


def create_user(
    email: str,
    password: str,
    *,
    db_path=None
) -> UserPublic:

    normalized_email = normalize_email(email)

    user_id = str(uuid4())

    hashed_password = password_hasher.hash(password)

    try:

        with connect(db_path) as conn:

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
    password: str,
    *,
    db_path=None
) -> UserPublic | None:

    normalized_email = normalize_email(email)

    with connect(db_path) as conn:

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

    try:
        valid = password_hasher.verify(password, stored_hash)
    except (HashVerificationError, UnknownHashError, ValueError):
        # Preserve the same public failure for an unusable stored credential.
        if _dummy_hash is not None and stored_hash != _dummy_hash:
            password_hasher.verify(password, _dummy_hash)
        return None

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
    previous_token: str | None = None,
    *,
    db_path=None
) -> str:

    token = secrets.token_urlsafe(32)

    token_hash = hash_token(token)

    now = int(time.time())

    expires_at = now + SESSION_TTL

    with connect(db_path) as conn:

        conn.execute(
            "DELETE FROM sessions WHERE expires_at <= ?",
            (now,)
        )

        if previous_token and TOKEN_FORMAT.fullmatch(previous_token):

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
    token: str,
    *,
    db_path=None
) -> UserPublic | None:

    if not TOKEN_FORMAT.fullmatch(token):
        return None

    with connect(db_path) as conn:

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

def delete_session(token: str, *, db_path=None) -> None:

    if not TOKEN_FORMAT.fullmatch(token):
        return

    with connect(db_path) as conn:

        conn.execute(
            """
            DELETE FROM sessions
            WHERE token_hash = ?
            """,
            (hash_token(token),)
        )

def list_user_ids(*, db_path=None) -> list[str]:
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT id FROM users"
        ).fetchall()

    return [row["id"] for row in rows]


def user_exists(user_id: str, *, db_path=None) -> bool:
    with connect(db_path) as conn:
        row = conn.execute(
            "SELECT 1 FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()

    return row is not None
