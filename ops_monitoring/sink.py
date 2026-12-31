"""Process-local, best-effort JSONL writer with a bounded queue."""

import logging
import os
import re
from contextlib import contextmanager
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event, Lock, Thread
from time import time
from uuid import uuid4

from .events import TelemetryEvent


logger = logging.getLogger("job_agent.telemetry.sink")
FILE_PATTERN = r"(?:api|watch)-[0-9]+-[0-9a-f]{32}\.jsonl(?:\.[1-9][0-9]*)?"
DEFAULT_MAX_BYTES = 2 * 1024 * 1024
DEFAULT_BACKUPS = 3
DEFAULT_RETENTION_DAYS = 7
_sink = None
_lifecycle_lock = Lock()
_leases = 0


class TelemetrySink:
    def __init__(self, directory, role, *, queue_size=1024, max_bytes=DEFAULT_MAX_BYTES,
                 backups=DEFAULT_BACKUPS, retention_days=DEFAULT_RETENTION_DAYS):
        if role not in {"api", "watch"} or min(queue_size, max_bytes, backups, retention_days) < 1:
            raise ValueError("Invalid telemetry writer configuration")
        self.directory = Path(directory)
        self.path = self.directory / f"{role}-{os.getpid()}-{uuid4().hex}.jsonl"
        self.queue = Queue(maxsize=queue_size)
        self.max_bytes = max_bytes
        self.backups = backups
        self.retention_days = retention_days
        self.closed = Event()
        self.count_lock = Lock()
        self.dropped = 0
        self.write_errors = 0
        self.last_cleanup = 0
        self.last_warning = 0
        self.thread = Thread(target=self._run, name=f"telemetry-{role}", daemon=True)
        self.thread.start()

    def offer(self, event):
        if self.closed.is_set():
            return
        try:
            self.queue.put_nowait(event)
        except Full:
            with self.count_lock:
                self.dropped += 1

    def _rotate(self):
        for generation in range(self.backups, 0, -1):
            older = self.path if generation == 1 else Path(f"{self.path}.{generation - 1}")
            newer = Path(f"{self.path}.{generation}")
            if older.exists():
                older.replace(newer)

    def _append(self, events):
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        size = self.path.stat().st_size if self.path.exists() else 0
        for event in events:
            line = (event.model_dump_json(exclude_none=True) + "\n").encode("utf-8")
            if size and size + len(line) > self.max_bytes:
                self._rotate()
                size = 0
            flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
            with os.fdopen(os.open(self.path, flags, 0o600), "ab") as output:
                output.write(line)
            size += len(line)

    def _cleanup(self):
        now = time()
        if now - self.last_cleanup < 3600:
            return
        self.last_cleanup = now
        if not self.directory.is_dir():
            return
        for file in self.directory.iterdir():
            if re.fullmatch(FILE_PATTERN, file.name) and not file.is_symlink():
                try:
                    if now - file.stat().st_mtime > self.retention_days * 86400:
                        file.unlink(missing_ok=True)
                except OSError:
                    continue

    def _run(self):
        while not self.closed.is_set() or not self.queue.empty():
            try:
                events = [self.queue.get(timeout=0.1)]
            except Empty:
                events = []
            while len(events) < 64:
                try:
                    events.append(self.queue.get_nowait())
                except Empty:
                    break
            with self.count_lock:
                dropped, failed = self.dropped, self.write_errors
            try:
                self._cleanup()
            except OSError:
                logger.warning("Local telemetry retention could not be checked")
            if not events and not (dropped or failed):
                continue
            batch = events
            if dropped or failed:
                batch = [*events, TelemetryEvent(stage="sink_health", outcome="loss", dropped=dropped, write_errors=failed)]
            try:
                self._append(batch)
            except OSError:
                with self.count_lock:
                    self.dropped += len(events)
                    self.write_errors += 1
                if time() - self.last_warning > 30 or self.closed.is_set():
                    logger.warning("Local telemetry write failed. Events may be unavailable.")
                    self.last_warning = time()
                continue
            with self.count_lock:
                self.dropped -= dropped
                self.write_errors -= failed

    def close(self):
        self.closed.set()
        self.thread.join(timeout=2)
        if self.thread.is_alive() or self.dropped or self.write_errors:
            logger.warning("Local telemetry closed with undrained events or write failures")


def emit(**fields):
    writer = _sink
    if writer is not None:
        try:
            writer.offer(TelemetryEvent(**fields))
        except Exception:
            # No exception text or input fields are emitted to application logs.
            logger.warning("Local telemetry dropped an invalid event")


def enabled():
    return _sink is not None


@contextmanager
def writer_lifespan(role, directory=None, *, use_environment=True):
    global _sink, _leases
    target = directory or (os.getenv("JOB_AGENT_TELEMETRY_DIR") if use_environment else None)
    acquired = False
    if target:
        with _lifecycle_lock:
            try:
                if _sink is None:
                    _sink = TelemetrySink(target, role)
                _leases += 1
                acquired = True
            except (OSError, ValueError, RuntimeError):
                logger.warning("Local telemetry could not be initialized")
    try:
        yield
    finally:
        if acquired:
            retiring = None
            with _lifecycle_lock:
                _leases -= 1
                if not _leases:
                    retiring, _sink = _sink, None
            if retiring is not None:
                retiring.close()
