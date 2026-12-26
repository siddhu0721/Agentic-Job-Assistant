from functools import lru_cache

from schemas import JobDescription
from prompts import job_prompt


@lru_cache(maxsize=1)
def get_job_chain():

    from llm import model

    structured_model = model.with_structured_output(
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

    result = chain.invoke({"jd": jd})

    return JobDescription.model_validate(result)