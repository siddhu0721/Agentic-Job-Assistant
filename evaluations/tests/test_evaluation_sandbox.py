import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from evaluations import runner
from evaluations.sandbox import worker_environment


def test_network_and_real_database_access_are_blocked_in_worker(tmp_path):
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()
    untouched = tmp_path / "outside.sqlite3"
    code = """
import socket
import sqlite3
import sys
from contextlib import ExitStack
from pathlib import Path

from evaluations.sandbox import IsolationError, install_worker_guard

root, outside = map(Path, sys.argv[1:])
with ExitStack() as stack:
    violations = install_worker_guard(root, "scripted", stack)
    with sqlite3.connect(root / "local.sqlite3") as db:
        db.execute("CREATE TABLE local(id INTEGER)")
    for attempt in (
        lambda: socket.getaddrinfo("provider.example.com", 443),
        lambda: socket.create_connection(("127.0.0.1", 443)),
        lambda: sqlite3.connect(outside),
        lambda: outside.write_text("unexpected"),
    ):
        try:
            attempt()
        except IsolationError:
            pass
        else:
            raise AssertionError("Isolation guard allowed an out-of-scope action")
    assert len(violations) == 4
    one, two = socket.socketpair()
    with one, two:
        one.sendall(b"x")
        assert two.recv(1) == b"x"
"""
    done = subprocess.run(
        [sys.executable, "-B", "-c", code, str(sandbox), str(untouched)],
        env=worker_environment(), capture_output=True, text=True, timeout=15, check=False,
    )
    assert done.returncode == 0, done.stderr
    assert not untouched.exists()


def test_live_transport_allows_only_the_model_origin_without_making_a_request(tmp_path):
    code = """
import sys
from contextlib import ExitStack
from pathlib import Path

import httpx

from evaluations.sandbox import IsolationError, MODEL_HOST, install_worker_guard

with ExitStack() as stack:
    violations = install_worker_guard(Path(sys.argv[1]), "live", stack)
    transport = httpx.MockTransport(lambda _: httpx.Response(200))
    with httpx.Client(transport=transport) as client:
        assert client.get(f"https://{MODEL_HOST}/v1").status_code == 200
        for url in ("https://unexpected.example.com", f"http://{MODEL_HOST}", f"https://{MODEL_HOST}:444"):
            try:
                client.get(url)
            except IsolationError:
                pass
            else:
                raise AssertionError("The request was sent to an out-of-scope origin")
    assert len(violations) == 3
"""
    done = subprocess.run(
        [sys.executable, "-B", "-c", code, str(tmp_path)],
        env=worker_environment(), capture_output=True, text=True, timeout=15, check=False,
    )
    assert done.returncode == 0, done.stderr


def test_repetitions_have_fresh_database_and_clean_up(monkeypatch):
    roots = []

    def track_root(**kwargs):
        temporary = TemporaryDirectory(**kwargs)
        roots.append(Path(temporary.name))
        return temporary

    monkeypatch.setattr(runner, "TemporaryDirectory", track_root)
    result = runner.run_evaluation(case_ids=("approval-02",), repeat=2)
    assert len(set(roots)) == len(result.cases) == 2
    assert not any(root.exists() for root in roots)
    for case in result.cases:
        assert case.observation.error is None
        reserve, commit = case.observation.steps
        assert reserve.tracker_before == reserve.tracker_after == {"owner": ()}
        assert commit.tracker_before == {"owner": ()}
        assert len(commit.tracker_after["owner"]) == len(commit.ledger_writes) == 1

    timed_out = runner.run_evaluation(case_ids=("tool-01",), timeout=0.001)
    assert timed_out.cases[0].status == "error"
    assert "time limit" in timed_out.cases[0].observation.error
    assert not any(root.exists() for root in roots)
