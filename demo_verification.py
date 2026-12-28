from web_discovery import search_web_leads
from web_verification import verify_web_leads


leads = search_web_leads(
    query="Software engineering internships India",
    max_results=10,
    ats_only=True
)

result = verify_web_leads(leads)

print("Search results:", len(leads))
print("Retrieved:", len(result.jobs))
print("Unavailable:", len(result.unavailable))
print("Unsupported:", len(result.unsupported))
print("Failed:", len(result.failed))

for job in result.jobs:

    print("-" * 40)
    print(job.company)
    print(job.title)
    print(job.location)
    print(job.application_link)
    print(job.verified_at)