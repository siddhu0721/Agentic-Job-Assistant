import logging

from filelock import FileLock, Timeout

from auth_store import user_exists
from user_storage import get_storage_for_user
from user_data_store import get_user_profile
from watch_adapter import get_enabled_watch

from job_worker import run_watch
from observability import Operation, OperationKind, Stage


logger = logging.getLogger(__name__)


def run_watch_for_user(
    user_id: str,
    watch_id: str,
    *,
    auth_db_path=None,
    user_data_root=None,
) -> None:
    operation = Operation(OperationKind.WATCH)
    operation.mark(Stage.ACCEPTED)
    with operation.execution():
        operation.finish(_run_watch_for_user(user_id, watch_id, auth_db_path, user_data_root))


def _run_watch_for_user(user_id, watch_id, auth_db_path, user_data_root):
    if not user_exists(user_id, db_path=auth_db_path):
        logger.warning("Skipping watch: user not found")
        return "skipped"

    storage = get_storage_for_user(user_id, root=user_data_root)
    if not storage.directory.is_dir():
        logger.info("Watch storage was removed")
        return "skipped"

    lock = FileLock(
        str(storage.directory / "monitoring.lock"),
        timeout=0,
    )

    try:
        lock.acquire(timeout=30)
    except Timeout:
        logger.info("Deferring watch because another watch is running for the same user")
        return "deferred"

    try:
        try:
            watch = get_enabled_watch(storage, watch_id)

            if watch is None:
                logger.info("Watch removed or disabled")
                return "skipped"

            profile = get_user_profile(user_id, db_path=auth_db_path)

            if profile is None:
                logger.info("Skipping watch: no saved profile")
                return "skipped"

            logger.info(
                "Executing watch %s for user %s",
                watch_id,
                user_id,
            )

            run_watch(
                watch=watch,
                profile=profile,
                storage=storage,
            )
            return "completed"

        except Timeout:
            logger.info("Deferring watch because another discovery run is active")
            return "deferred"
    finally:
        lock.release()
