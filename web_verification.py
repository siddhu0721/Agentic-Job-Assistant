from schemas import (
    WebJobLead,
    VerificationIssue,
    VerificationResult
)

from web_discovery import parse_ats_url

from job_sources.greenhouse import (
    fetch_greenhouse_posting
)

from job_sources.lever import (
    fetch_lever_posting
)

from job_sources.base import (
    JobSourceError,
    PostingUnavailableError
)


def verify_web_leads(
    leads: list[WebJobLead],
    company_names: dict[str, str] | None = None
) -> VerificationResult:

    result = VerificationResult()

    company_names = company_names or {}

    for lead in leads:

        ats_info = parse_ats_url(str(lead.url))

        if ats_info is None:
            result.unsupported.append(lead)
            continue

        provider, board, posting = ats_info

        company = company_names.get(
            f"{provider}:{board}"
        )

        try:

            if provider == "greenhouse":

                job = fetch_greenhouse_posting(
                    board,
                    posting,
                    company
                )

            else:

                job = fetch_lever_posting(
                    board,
                    posting,
                    company
                )

            result.jobs.append(job)

        except PostingUnavailableError:

            result.unavailable.append(lead)

        except (
            JobSourceError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
        ) as e:

            result.failed.append(
                VerificationIssue(
                    lead=lead,
                    reason=str(e)
                )
            )

    return result
