"""Durable, all-or-nothing admission for fixed-window authentication limits."""

from dataclasses import dataclass, field
import hmac
import math
import secrets
import time

from auth_store import connect


CLEANUP_BATCH_SIZE = 128


class RateLimitCapacityError(Exception):
    """The limiter cannot retain a new active bucket within its storage bound."""


@dataclass(frozen=True)
class Bucket:
    namespace: str
    identity: str = field(repr=False)
    maximum: int
    window_seconds: int


class AuthRateLimiter:
    def __init__(self, db_path, *, secret, max_buckets, clock=time.time):
        self.db_path = db_path
        self.max_buckets = max_buckets
        self.clock = clock
        with connect(db_path) as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS auth_rate_limits (
                    bucket_digest BLOB PRIMARY KEY NOT NULL,
                    expires_at INTEGER NOT NULL,
                    attempts INTEGER NOT NULL CHECK(attempts > 0)
                ) WITHOUT ROWID;
                CREATE INDEX IF NOT EXISTS idx_auth_rate_limit_expiry
                ON auth_rate_limits(expires_at);
            """)
            if secret is None:
                # Preserve the local setup across restarts. Production requires
                # an explicitly configured secret outside the database.
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS auth_local_rate_limit_key (
                        singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
                        secret BLOB NOT NULL CHECK(length(secret) = 32)
                    )
                """)
                row = conn.execute("SELECT secret FROM auth_local_rate_limit_key WHERE singleton = 1").fetchone()
                if row is None:
                    secret = secrets.token_bytes(32)
                    conn.execute("INSERT INTO auth_local_rate_limit_key VALUES (1, ?)", (secret,))
                else:
                    secret = row["secret"]
        self._secret = secret

    def _digest(self, bucket):
        data = f"auth:v1:{bucket.namespace}:{bucket.window_seconds}\0{bucket.identity}".encode("utf-8")
        return hmac.digest(self._secret, data, "sha256")

    def consume(self, *buckets: Bucket) -> int | None:
        """Consume one attempt in every bucket, or return the wait in seconds."""
        keyed = {self._digest(bucket): bucket for bucket in buckets}
        with connect(self.db_path) as conn:
            conn.execute("BEGIN IMMEDIATE")
            # Read the clock after getting the write lock, so queued requests
            # do not spend a previous window's allowance.
            now = math.floor(self.clock())
            conn.execute("""
                DELETE FROM auth_rate_limits WHERE bucket_digest IN (
                    SELECT bucket_digest FROM auth_rate_limits
                    WHERE expires_at <= ? ORDER BY expires_at LIMIT ?
                )
            """, (now, CLEANUP_BATCH_SIZE))
            updates = []
            new_rows = 0
            retry_after = 0
            for key, bucket in keyed.items():
                row = conn.execute(
                    "SELECT expires_at, attempts FROM auth_rate_limits WHERE bucket_digest = ?", (key,),
                ).fetchone()
                new_rows += row is None
                if row is not None and row["expires_at"] > now:
                    expires_at, attempts = row["expires_at"], row["attempts"]
                else:
                    expires_at = (now // bucket.window_seconds + 1) * bucket.window_seconds
                    attempts = 0
                if attempts >= bucket.maximum:
                    retry_after = max(retry_after, expires_at - now)
                updates.append((key, expires_at, attempts + 1))
            if retry_after:
                return retry_after
            if new_rows and conn.execute("SELECT count(*) FROM auth_rate_limits").fetchone()[0] + new_rows > self.max_buckets:
                # Let bounded expiry cleanup commit, even at the capacity limit.
                conn.commit()
                raise RateLimitCapacityError
            conn.executemany("""
                INSERT INTO auth_rate_limits (bucket_digest, expires_at, attempts) VALUES (?, ?, ?)
                ON CONFLICT(bucket_digest) DO UPDATE SET expires_at = excluded.expires_at, attempts = excluded.attempts
            """, updates)
            return None
