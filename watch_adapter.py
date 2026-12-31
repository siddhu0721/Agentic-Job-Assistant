from dataclasses import dataclass
from datetime import datetime

from user_storage import UserStorage
from monitoring_store import MonitoringStore


@dataclass(frozen=True)
class WatchSpec:
    watch_id: str
    interval_minutes: int
    start_at: datetime

    def __post_init__(self):
        if self.interval_minutes <= 0:
            raise ValueError("Invalid watch interval")

        if self.start_at.utcoffset() is None:
            raise ValueError("Watch timestamp must include timezone")


def list_enabled_watch_specs(
    storage: UserStorage,
) -> list[WatchSpec]:
    try:
        storage.monitoring_db.stat()
    except FileNotFoundError:
        return []
    store = MonitoringStore(
        db_path=storage.monitoring_db
    )

    watches = store.list_watches()

    return [
        WatchSpec(
            watch_id=watch.watch_id,
            interval_minutes=watch.interval_minutes,
            start_at=watch.created_at,
        )
        for watch in watches
        if watch.enabled
    ]


def get_enabled_watch(
    storage: UserStorage,
    watch_id: str,
):
    store = MonitoringStore(
        db_path=storage.monitoring_db
    )

    watch = store.get_watch(watch_id)

    if watch is None or not watch.enabled:
        return None

    return watch
