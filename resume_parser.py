from pathlib import Path
from pypdf import PdfReader
from functools import lru_cache

from schemas import CandidateProfile
from prompts import resume_prompt

def extract_pdf_text(path:str)->str:
    file = Path(path)

    if not file.is_file():
        raise FileNotFoundError(path)

    if file.suffix.lower()!=".pdf":
        raise ValueError("Only PDF files are supported")

    reader=PdfReader(file)

    if reader.is_encrypted:
        raise ValueError("Encrypted PDFs are not supported")

    pages=[]

    for page in reader.pages:
        text=page.extract_text()

        if text:
            pages.append(text)

    result = "\n\n".join(pages).strip()

    if not result:
        raise ValueError("No extractable text found in PDF")

    return result


@lru_cache(maxsize=1)
def get_resume_chain():

    from llm import model

    structured_model = model.with_structured_output(
        CandidateProfile,
        method="json_schema"
    )

    return resume_prompt | structured_model


def parse_resume(text: str, chain=None) -> CandidateProfile:

    text = text.strip()

    if not text:
        raise ValueError("Resume text cannot be empty")

    if chain is None:
        chain = get_resume_chain()

    result = chain.invoke({
        "resume": text
    })

    return CandidateProfile.model_validate(result)