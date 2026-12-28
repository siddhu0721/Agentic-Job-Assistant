from typing import Protocol
from schemas import DiscoveredJob


class JobSourceError(RuntimeError):
    pass


class JobSource(Protocol):

    @property
    def source_id(self) -> str:
        ...

    def fetch_jobs(self) -> list[DiscoveredJob]:
        ...

class PostingUnavailableError(JobSourceError):
    pass