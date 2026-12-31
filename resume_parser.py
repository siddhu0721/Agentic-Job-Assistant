from pathlib import Path
from pypdf import PdfReader
from functools import lru_cache

from schemas import CandidateProfile
from prompts import resume_prompt

MAX_RESUME_PAGES = 30
MAX_RESUME_TEXT = 100_000

def extract_pdf_text(path:str)->str:
    file = Path(path)

    if not file.is_file():
        raise FileNotFoundError(path)

    if file.suffix.lower()!=".pdf":
        raise ValueError("Only PDF files are supported")

    reader=PdfReader(file)

    if reader.is_encrypted:
        raise ValueError("Encrypted PDFs are not supported")

    if len(reader.pages) > MAX_RESUME_PAGES:
        raise ValueError("Resume is too long")

    pages = []
    total_chars = 0

    for page in reader.pages:
        text=page.extract_text()

        if text:
            total_chars += len(text)
            if total_chars > MAX_RESUME_TEXT:
                raise ValueError("Resume text is too long")
            pages.append(text)

    result = "\n\n".join(pages).strip()

    if not result:
        raise ValueError("No extractable text found in PDF")

    return result


@lru_cache(maxsize=1)
def get_resume_chain():

    from llm import get_model

    structured_model = get_model().with_structured_output(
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
