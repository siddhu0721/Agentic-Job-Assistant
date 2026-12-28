import argparse
import logging

from dotenv import load_dotenv

from apscheduler.schedulers.blocking import (
    BlockingScheduler
)

from job_worker import run_watch
from watch_config import get_watch
from alert_store import AlertStore


load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)


def start_scheduler():

    watch = get_watch()

    scheduler = BlockingScheduler(
        timezone="Asia/Kolkata"
    )

    scheduler.add_job(

        run_watch,

        trigger="cron",

        hour="9,18",
        minute=0,

        args=[watch],

        id=watch.watch_id,

        max_instances=1,

        coalesce=True,

        misfire_grace_time=3600
    )

    print("Job discovery scheduler started")

    try:
        scheduler.start()

    except (KeyboardInterrupt, SystemExit):

        if scheduler.running:
            scheduler.shutdown(wait=True)


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    group = parser.add_mutually_exclusive_group()

    group.add_argument("--once", action="store_true")
    group.add_argument("--alerts", action="store_true")
    group.add_argument("--read", type=int)

    args = parser.parse_args()

    if args.once:

        run_watch(get_watch())

    elif args.alerts:

        for alert in AlertStore().list_unread():
            print(alert)

    elif args.read is not None:

        AlertStore().mark_read(args.read)

    else:

        start_scheduler()