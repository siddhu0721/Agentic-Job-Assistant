from functools import lru_cache

from schemas import JobDescription
from prompts import job_prompt
from observability import invoke_model


@lru_cache(maxsize=1)
def get_job_chain():

    from llm import get_model

    structured_model = get_model().with_structured_output(
        JobDescription,
        method="json_schema"
    )

    return job_prompt | structured_model


def analyze_job(jd: str, chain=None) -> JobDescription:

    jd = jd.strip()

    if not jd:
        raise ValueError("Job description cannot be empty")

    if chain is None:
        chain = get_job_chain()

    result = invoke_model(chain.invoke, {"jd": jd}, category="job_extractor")

    return JobDescription.model_validate(result)
