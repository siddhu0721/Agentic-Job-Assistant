import logging

from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import APIRouter, UploadFile, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from fastapi import Depends
from pypdf.errors import PyPdfError

from schemas import (
    CandidateProfile,
    JobSearchCriteria,
    UserPublic,
)

from api.auth_routes import (
    get_auth_db,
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
    request: Request,
    current_user: UserPublic = Depends(get_current_user)
):

    return get_user_profile(
        current_user.id,
        db_path=get_auth_db(request)
    )


@router.put(
    "",
    response_model=CandidateProfile,
    dependencies=[Depends(require_trusted_origin)]
)
def update_profile(
    profile: CandidateProfile,
    request: Request,
    current_user: UserPublic = Depends(get_current_user)
):

    return save_user_profile(
        current_user.id,
        profile,
        db_path=get_auth_db(request)
    )

@router.get(
    "/preferences",
    response_model=JobSearchCriteria | None
)
def read_preferences(
    request: Request,
    current_user: UserPublic = Depends(get_current_user)
):

    return get_user_preferences(
        current_user.id,
        db_path=get_auth_db(request)
    )


@router.put(
    "/preferences",
    response_model=JobSearchCriteria,
    dependencies=[Depends(require_trusted_origin)]
)
def update_preferences(
    preferences: JobSearchCriteria,
    request: Request,
    current_user: UserPublic = Depends(get_current_user)
):

    return save_user_preferences(
        current_user.id,
        preferences,
        db_path=get_auth_db(request)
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

        except (ValueError, OSError, PyPdfError) as error:

            logger.warning(
                "Resume parsing failed: %s",
                type(error).__name__
            )

            raise HTTPException(
                status_code=422,
                detail="Unable to extract PDF text or a valid profile. Scanned PDFs without text are unsupported."
            ) from error

        except Exception as error:
            logger.warning("Resume extraction service failed: %s", type(error).__name__)
            raise HTTPException(status_code=502, detail="Resume extraction service unavailable") from error

    finally:

        await file.close()
