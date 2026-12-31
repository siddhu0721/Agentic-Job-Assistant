import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TypeVar

from filelock import FileLock
from pydantic import BaseModel
from schemas import CandidateProfile, JobSearchCriteria


DATA_DIR = Path(__file__).resolve().parent / "data"

PROFILE_PATH = DATA_DIR / "active_profile.json"

PREFERENCES_PATH = DATA_DIR / "job_preferences.json"


T = TypeVar("T", bound=BaseModel)


def read_model(path: Path, model: type[T]) -> T | None:

    if not path.parent.exists():
        return None

    with FileLock(str(path) + ".lock", timeout=5):

        if not path.exists():
            return None

        return model.model_validate_json(
            path.read_text(encoding="utf-8")
        )


def write_model(path: Path, model: BaseModel) -> None:

    path.parent.mkdir(parents=True, exist_ok=True)

    with FileLock(str(path) + ".lock", timeout=5):

        temporary_path = None

        try:
            with NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=path.parent,
                suffix=".tmp",
                delete=False,
            ) as file:

                temporary_path = Path(file.name)

                file.write(
                    model.model_dump_json(indent=2)
                )

            os.replace(temporary_path, path)

        finally:

            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

def get_active_profile() -> CandidateProfile | None:

    return read_model(
        PROFILE_PATH,
        CandidateProfile
    )


def save_active_profile(
    profile: CandidateProfile
) -> CandidateProfile:

    write_model(PROFILE_PATH, profile)

    return profile


def get_preferences() -> JobSearchCriteria | None:

    return read_model(
        PREFERENCES_PATH,
        JobSearchCriteria
    )


def save_preferences(
    preferences: JobSearchCriteria
) -> JobSearchCriteria:

    write_model(
        PREFERENCES_PATH,
        preferences
    )

    return preferences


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


class ProfileNotConfiguredError(Exception):
    pass


def load_profile(path: str | Path | None = None) -> CandidateProfile:

    profile = get_active_profile() if path is None else read_model(Path(path), CandidateProfile)

    if profile is None:
        raise ProfileNotConfiguredError(
            "Please upload and save your resume first."
        )

    return profile

def parse_resume_pdf(path: str | Path) -> CandidateProfile:

    from resume_parser import extract_pdf_text, parse_resume

    text = extract_pdf_text(str(path))

    return parse_resume(text)

if __name__ == "__main__":
    from resume_parser import extract_pdf_text, parse_resume

    text = extract_pdf_text("data/Anonymized_Resume.pdf")
    profile = parse_resume(text)
    save_profile(profile, "data/demo_profile.json")
