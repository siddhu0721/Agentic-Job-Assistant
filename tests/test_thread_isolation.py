import pytest

import auth_store

from thread_store import (
    init_thread_store,
    create_thread,
    require_owned_thread,
    ThreadNotFoundError,
)


def test_thread_ownership(tmp_path, monkeypatch):

    monkeypatch.setattr(
        auth_store,
        "DB_PATH",
        tmp_path / "test_auth.sqlite3"
    )

    auth_store.init_auth_store()

    init_thread_store()

    user_a = auth_store.create_user(
        "alice@example.com",
        "local-test-password-123"
    )

    user_b = auth_store.create_user(
        "bob@example.com",
        "local-test-password-456"
    )

    thread_id = create_thread(user_a.id)

    assert require_owned_thread(
        thread_id,
        user_a.id
    ) == thread_id

    with pytest.raises(ThreadNotFoundError):

        require_owned_thread(
            thread_id,
            user_b.id
        )