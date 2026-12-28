from discovery_pipeline import search_jobs
from source_registry import get_job_sources
from profile_store import load_profile
from schemas import JobSearchCriteria


candidate = load_profile("data/demo_profile.json")

criteria = JobSearchCriteria(
    role_keywords=[
        "software engineer",
        "software engineering",
        "ai engineer",
        "machine learning",
        "data scientist",
        "data analyst"
    ],
    excluded_title_keywords=[
        "senior",
        "lead",
        "staff",
        "manager",
        "principal"
    ],
    preferred_locations=[
        "remote",
        "india",
        "bengaluru"
    ]
)

result = search_jobs(
    sources=get_job_sources(),
    candidate=candidate,
    criteria=criteria,
    max_analyses=3
)

from ranking import rank_analyzed_jobs


ranked = rank_analyzed_jobs(
    jobs=result.analysis.analyzed,
    candidate=candidate,
    criteria=criteria
)

for i, job in enumerate(ranked, start=1):

    source = job.item.source_job

    print(f"\nRank: {i}")
    print("Company:", source.company)
    print("Role:", source.title)
    print("Eligibility:", job.eligibility_group)
    print("Required skills:", job.required_coverage)
    print("Preferred skills:", job.preferred_coverage)
    print("Relevance:", job.relevance_score)
    print("Location:", source.location)
    print("Apply:", source.application_link)

print("Discovered:", len(result.discovery.jobs))
print("Filtered:", len(result.filtering.jobs))
print("Analyzed:", len(result.analysis.analyzed))
print("Failed:", len(result.analysis.failed))
print("Deferred:", len(result.analysis.deferred))

for item in result.analysis.analyzed:
    print("-" * 50)
    print(item.source_job.company)
    print(item.source_job.title)
    print(item.source_job.application_link)

    print(
        item.analysis.model_dump_json(indent=2)
    )