from discovery import discover_jobs
from source_registry import get_job_sources
from job_filters import filter_jobs
from schemas import JobSearchCriteria


criteria = JobSearchCriteria(
    role_keywords=[
        "software engineer",
        "software engineering",
        "ai engineer",
        "machine learning",
        "data scientist",
        "data analyst",
        "backend developer"
    ],
    excluded_title_keywords=[
        "senior",
        "staff",
        "principal",
        "lead",
        "manager"
    ],
    preferred_locations=[
        "remote",
        "india",
        "bengaluru",
        "bangalore"
    ]
)

discovery_result = discover_jobs(get_job_sources())

filter_result = filter_jobs(
    discovery_result.jobs,
    criteria
)

print("Discovered jobs:", len(discovery_result.jobs))
print("Duplicates:", filter_result.duplicate_count)
print("Rejected jobs:", len(filter_result.rejected))
print("Selected jobs:", len(filter_result.jobs))
print("Failed sources:", discovery_result.failed_sources)

for job in filter_result.jobs:
    print("-" * 40)
    print(job.company)
    print(job.title)
    print(job.location)
    print(job.application_link)