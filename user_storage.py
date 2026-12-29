import os

from dataclasses import dataclass
from pathlib import Path
from uuid import UUID


USER_DATA_ROOT = Path(
    os.getenv(
        "USER_DATA_ROOT",
        str(
            Path(__file__).resolve().parent
            / "data"
            / "users"
        )
    )
)


@dataclass(frozen=True)
class UserStorage:

    user_id: str
    directory: Path

    @property
    def applications_db(self) -> Path:
        return self.directory / "applications.sqlite3"

    @property
    def inventory_db(self) -> Path:
        return self.directory / "inventory.sqlite3"

    @property
    def monitoring_db(self) -> Path:
        return self.directory / "monitoring.sqlite3"

    @property
    def analysis_cache_db(self) -> Path:
        return self.directory / "analysis_cache.sqlite3"

    @property
    def checkpoints_db(self) -> Path:
        return self.directory / "checkpoints.sqlite3"


def get_storage_for_user(user_id: str) -> UserStorage:

    normalized_id = str(UUID(user_id))

    directory = USER_DATA_ROOT / normalized_id

    directory.mkdir(
        parents=True,
        exist_ok=True
    )

    return UserStorage(
        user_id=normalized_id,
        directory=directory
    )