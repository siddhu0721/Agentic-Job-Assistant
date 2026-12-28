from pathlib import Path
from schemas import CandidateProfile


def save_profile(profile: CandidateProfile, path: str):

    file = Path(path)

    file.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    file.write_text(
        profile.model_dump_json(indent=4),
        encoding="utf-8"
    )


def load_profile(path: str) -> CandidateProfile:

    file = Path(path)

    return CandidateProfile.model_validate_json(
        file.read_text(encoding="utf-8")
    )

from resume_parser import extract_pdf_text, parse_resume
from profile_store import save_profile

text = extract_pdf_text("data/Anonymized_Resume.pdf")

profile = parse_resume(text)

save_profile(profile, "data/demo_profile.json")