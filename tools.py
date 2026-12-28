from typing import Annotated, Literal

from langchain_core.tools import tool, InjectedToolArg

from database import (
    DB_PATH,
    init_db,
    execute_write_once,
    get_application,
    list_applications
)

from schemas import ApplicationStatus

from discovery_tool import create_discovery_tool
import os

from web_search_tool import search_web_job_leads


def create_tools(db_path=DB_PATH, profile_path=None):

    init_db(db_path)

    @tool
    def track_job(
        company: str,
        role: str,
        application_link: str | None = None,
        status: ApplicationStatus = "Interested",
        operation_id: Annotated[
            str | None, InjectedToolArg
        ] = None
    ) -> dict:

        """Save a job opening to the local application tracker."""

        return execute_write_once(
            action="track_job",
            args={
                "company": company,
                "role": role,
                "application_link": application_link,
                "status": status
            },
            operation_id=operation_id,
            db_path=db_path
        )

    @tool
    def get_job(application_id: int) -> dict:

        """Retrieve a tracked job application using its unique ID."""

        record = get_application(
            application_id,
            db_path=db_path
        )

        return record.model_dump(mode="json")


    @tool
    def list_jobs(
        status: ApplicationStatus | None = None
    ) -> list[dict]:

        """
        Retrieve tracked job applications.
        Optionally filter by application status.
        """

        records = list_applications(
            status=status,
            db_path=db_path
        )

        return [
            record.model_dump(mode="json")
            for record in records
        ]


    @tool
    def update_job_status(
        application_id: int,
        status: ApplicationStatus,
        operation_id: Annotated[
            str | None, InjectedToolArg
        ] = None
    ) -> dict:

        """Update the status of a tracked job application."""

        return execute_write_once(
            action="update_job_status",
            args={
                "application_id": application_id,
                "status": status
            },
            operation_id=operation_id,
            db_path=db_path
        )

    @tool
    def analyze_job_description(jd: str) -> dict:

        """
        Extract structured job information from a supplied
        job description, including skills, experience,
        education and eligibility requirements.
        """

        from analyzer import analyze_job

        result = analyze_job(jd)

        return result.model_dump(mode="json")

    @tool
    def match_job(
        jd: str,
        mode: Literal["basic", "hybrid"] = "basic"
    ) -> dict:

        """
        Compare a supplied job description against the
        configured candidate profile.

        Use basic mode for exact skill matching and
        eligibility checks.

        Use hybrid mode for detailed semantic analysis
        and AI recommendations when requested.
        """

        from profile_store import load_profile
        from workflow import analyze_application

        if profile_path is None:
            raise ValueError("Candidate profile is not configured")

        candidate = load_profile(profile_path)

        result = analyze_application(
            candidate,
            jd,
            mode=mode
        )

        return result.model_dump(mode="json")

    tools = [
        track_job,
        get_job,
        list_jobs,
        update_job_status,
        analyze_job_description
    ]

    if profile_path is not None:
        tools.append(match_job)
        tools.append(create_discovery_tool(profile_path))

    if os.getenv("TAVILY_API_KEY"):
        tools.append(search_web_job_leads)

    return tools