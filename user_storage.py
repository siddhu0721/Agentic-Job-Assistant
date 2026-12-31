from dataclasses import dataclass
from pathlib import Path
from uuid import UUID


from settings import USER_DATA_ROOT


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


def get_storage_for_user(user_id: str, root: Path | None = None) -> UserStorage:

    normalized_id = str(UUID(user_id))

    root = (root or USER_DATA_ROOT).resolve()
    directory = root / normalized_id
    if directory.resolve() != directory:
        raise ValueError("Invalid user storage directory")

    return UserStorage(
        user_id=normalized_id,
        directory=directory
    )
