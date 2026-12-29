import logging

from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import APIRouter, UploadFile, HTTPException
from starlette.concurrency import run_in_threadpool

from fastapi import Depends

from schemas import (
    CandidateProfile,
    JobSearchCriteria,
    UserPublic,
)

from api.auth_routes import (
    get_current_user,
    require_trusted_origin,
)

from user_data_store import (
    get_user_profile,
    save_user_profile,
    get_user_preferences,
    save_user_preferences,
)

from profile_store import parse_resume_pdf


router = APIRouter(
    prefix="/profile",
    tags=["Profile"],
    dependencies=[Depends(get_current_user)]
)

logger = logging.getLogger(__name__)

MAX_PDF_BYTES = 5 * 1024 * 1024

@router.get(
    "",
    response_model=CandidateProfile | None
)
def get_profile(
    current_user: UserPublic = Depends(get_current_user)
):

    return get_user_profile(
        current_user.id
    )


@router.put(
    "",
    response_model=CandidateProfile,
    dependencies=[Depends(require_trusted_origin)]
)
def update_profile(
    profile: CandidateProfile,
    current_user: UserPublic = Depends(get_current_user)
):

    return save_user_profile(
        current_user.id,
        profile
    )

@router.get(
    "/preferences",
    response_model=JobSearchCriteria | None
)
def read_preferences(
    current_user: UserPublic = Depends(get_current_user)
):

    return get_user_preferences(
        current_user.id
    )


@router.put(
    "/preferences",
    response_model=JobSearchCriteria,
    dependencies=[Depends(require_trusted_origin)]
)
def update_preferences(
    preferences: JobSearchCriteria,
    current_user: UserPublic = Depends(get_current_user)
):

    return save_user_preferences(
        current_user.id,
        preferences
    )

def parse_uploaded_resume(
    content: bytes
) -> CandidateProfile:

    with TemporaryDirectory() as directory:

        path = Path(directory) / "resume.pdf"

        path.write_bytes(content)

        return parse_resume_pdf(path)

@router.post(
    "/parse-resume",
    response_model=CandidateProfile,
    dependencies=[Depends(require_trusted_origin)]
)
async def upload_resume(file: UploadFile):

    try:
        content = await file.read(MAX_PDF_BYTES + 1)

        if len(content) > MAX_PDF_BYTES:

            raise HTTPException(
                status_code=413,
                detail="Resume must be smaller than 5 MB"
            )

        if not content:

            raise HTTPException(
                status_code=400,
                detail="Resume is empty"
            )

        if not content.startswith(b"%PDF-"):

            raise HTTPException(
                status_code=415,
                detail="Only PDF resumes are supported"
            )

        try:
            profile = await run_in_threadpool(
                parse_uploaded_resume,
                content
            )

            return profile

        except Exception as error:

            logger.warning(
                "Resume parsing failed: %s",
                type(error).__name__
            )

            raise HTTPException(
                status_code=422,
                detail="Unable to extract the resume profile"
            ) from error

    finally:

        await file.close()