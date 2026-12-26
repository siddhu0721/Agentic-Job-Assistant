from llm import model
from schemas import JobDescription
from prompts import job_prompt

structured_model=model.with_structured_output(
    JobDescription,
    method="json_schema"
)

job_chain= job_prompt | structured_model

def analyze_job(jd:str) -> JobDescription:
    if not jd.strip():
        raise ValueError("Job description cannot be empty")

    return job_chain.invoke({
        "jd":jd
    })