from job_sources.lever import LeverSource


source = LeverSource(
    site="hevodata",
    company="Hevo Data"
)

jobs = source.fetch_jobs()

print("Total jobs:", len(jobs))

for job in jobs[:5]:

    print("-" * 40)
    print(job.company)
    print(job.title)
    print(job.location)
    print(job.source_work_mode)
    print(job.source_employment_type)
    print(job.application_link)