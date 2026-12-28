from schemas import (
    JobWatch,
    JobSearchCriteria
)


def get_watch() -> JobWatch:

    return JobWatch(

        watch_id="remote-ai-internships",

        profile_path="data/demo_profile.json",

        criteria=JobSearchCriteria(

            role_keywords=[
                "AI Engineer",
                "AI Intern",
                "AI Research",
                "Machine Learning",
                "ML Engineer",
                "GenAI Engineer",
                "LLM Engineer"
            ],

            excluded_title_keywords=[
                "senior",
                "staff",
                "principal",
                "manager",
                "lead"
            ],

            preferred_locations=[
                "remote",
                "india"
            ]
        ),

        employment_types=["Internship"],
        work_modes=["Remote"],

        min_relevance=60,
        include_needs_review=True
    )