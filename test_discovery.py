from job_sources.greenhouse import fetch_greenhouse_jobs


jobs = fetch_greenhouse_jobs(
    board_token="razorpaysoftwareprivatelimited",
    company="Razorpay"
)

print(f"Total jobs: {len(jobs)}")

for job in jobs[:5]:
    print("-" * 50)
    print("Company:", job.company)
    print("Title:", job.title)
    print("Location:", job.location)
    print("Link:", job.application_link)