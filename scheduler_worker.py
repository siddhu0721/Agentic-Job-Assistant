import logging
from datetime import datetime, timezone
from pathlib import Path

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.triggers.interval import IntervalTrigger

from filelock import FileLock, Timeout

from auth_store import (
    DB_PATH,
    list_user_ids,
    init_auth_store,
)

from user_storage import get_storage_for_user
from watch_adapter import list_enabled_watch_specs
from background_jobs import run_watch_for_user
from ops_monitoring.sink import writer_lifespan


logger = logging.getLogger(__name__)

def make_job_id(
    user_id: str,
    watch_id: str,
) -> str:
    return f"watch:{user_id}:{watch_id}"

def reconcile_watches(
    scheduler,
    signatures: dict,
) -> None:

    user_ids = list_user_ids()
    desired_jobs = {}
    failed_users = set()

    for user_id in user_ids:
        try:
            storage = get_storage_for_user(user_id)
            watches = list_enabled_watch_specs(storage)

            for watch in watches:
                job_id = make_job_id(
                    user_id,
                    watch.watch_id,
                )

                desired_jobs[job_id] = (
                    user_id,
                    watch,
                )

        except Exception:
            failed_users.add(user_id)
            logger.exception(
                "Could not load watches for user %s",
                user_id,
            )

    for job_id, (user_id, watch) in desired_jobs.items():

        signature = (
            watch.interval_minutes,
            watch.start_at,
        )

        existing = scheduler.get_job(job_id)

        if existing and signatures.get(job_id) == signature:
            continue

        scheduler.add_job(
            func=run_watch_for_user,
            trigger=IntervalTrigger(
                minutes=watch.interval_minutes,
                start_date=watch.start_at,
                timezone=timezone.utc,
            ),
            args=[user_id, watch.watch_id],
            id=job_id,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=300,
        )

        signatures[job_id] = signature

        logger.info("Scheduled %s", job_id)

    # Remove deleted or disabled watches.
    for job in scheduler.get_jobs():

        if not job.id.startswith("watch:"):
            continue

        owner_id = job.id.split(":", 2)[1]

        # A database failure is not equivalent
        # to deletion of a watch.
        if owner_id in failed_users:
            continue

        if job.id not in desired_jobs:
            scheduler.remove_job(job.id)
            signatures.pop(job.id, None)

            logger.info("Removed %s", job.id)

def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    scheduler = BlockingScheduler(
        timezone=timezone.utc,
        executors={
            "default": ThreadPoolExecutor(4),
            "control": ThreadPoolExecutor(1),
        },
    )

    signatures = {}

    scheduler.add_job(
        func=reconcile_watches,
        trigger="interval",
        seconds=30,
        args=[scheduler, signatures],
        id="reconcile-watches",
        executor="control",
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now(timezone.utc),
    )

    lock_path = (
        Path(DB_PATH).resolve().parent
        / "scheduler-worker.lock"
    )

    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with FileLock(str(lock_path), timeout=0), writer_lifespan("watch"):
            init_auth_store()
            from user_data_store import init_user_data_store
            init_user_data_store()

            logger.info("Starting multi-user scheduler")

            try:
                scheduler.start()

            except (KeyboardInterrupt, SystemExit):
                logger.info("Stopping scheduler")

                if scheduler.running:
                    scheduler.shutdown(wait=True)

    except Timeout:
        logger.error(
            "Another scheduler worker is already running"
        )
        raise SystemExit(1)


if __name__ == "__main__":
    main()
