"""Legacy demo commands. By default start the authenticated scheduler worker."""

import argparse
import logging

from alert_store import AlertStore
from job_worker import run_legacy_watch
from scheduler_worker import main as start_scheduler
from watch_config import get_watch


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--once", action="store_true", help="Run the legacy demo watch")
    group.add_argument("--alerts", action="store_true", help="Read legacy demo alerts")
    group.add_argument("--read", type=int, help="Mark a legacy demo alert read")
    args = parser.parse_args()

    if args.once:
        logging.basicConfig(level=logging.INFO)
        run_legacy_watch(get_watch())
    elif args.alerts:
        for alert in AlertStore().list_unread():
            print(alert)
    elif args.read is not None:
        AlertStore().mark_read(args.read)
    else:
        start_scheduler()
