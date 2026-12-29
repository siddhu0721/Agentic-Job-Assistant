import os

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Request,
    Response
)

from fastapi.security import APIKeyCookie

from schemas import AuthCredentials, UserPublic

from auth_store import (
    SESSION_TTL,
    DuplicateEmailError,
    create_user,
    authenticate_user,
    create_session,
    get_session_user,
    delete_session,
)


router = APIRouter(
    prefix="/auth",
    tags=["Authentication"]
)


COOKIE_NAME = "session_token"

COOKIE_SECURE = (
    os.getenv("AUTH_COOKIE_SECURE", "true").lower()
    != "false"
)

FRONTEND_ORIGIN = os.getenv(
    "FRONTEND_ORIGIN",
    "http://127.0.0.1:3000"
)

API_ORIGIN = os.getenv(
    "API_ORIGIN",
    "http://127.0.0.1:8000"
)

TRUSTED_ORIGINS = {
    FRONTEND_ORIGIN,
    API_ORIGIN
}

def require_trusted_origin(request: Request):

    origin = request.headers.get("origin")

    if origin not in TRUSTED_ORIGINS:

        raise HTTPException(
            status_code=403,
            detail="Untrusted request origin"
        )

@router.post(
    "/register",
    response_model=UserPublic,
    status_code=201,
    dependencies=[Depends(require_trusted_origin)]
)
def register(credentials: AuthCredentials):

    password = credentials.password.get_secret_value()

    if not 12 <= len(password) <= 128:

        raise HTTPException(
            status_code=400,
            detail="Password must contain 12 to 128 characters"
        )

    try:

        return create_user(
            str(credentials.email),
            password
        )

    except DuplicateEmailError as error:

        raise HTTPException(
            status_code=409,
            detail="Email is already registered"
        ) from error

@router.post(
    "/login",
    response_model=UserPublic,
    dependencies=[Depends(require_trusted_origin)]
)
def login(
    credentials: AuthCredentials,
    request: Request,
    response: Response
):

    password = credentials.password.get_secret_value()

    if not 1 <= len(password) <= 128:

        raise HTTPException(
            status_code=401,
            detail="Invalid email or password"
        )

    user = authenticate_user(
        str(credentials.email),
        password
    )

    if user is None:

        raise HTTPException(
            status_code=401,
            detail="Invalid email or password"
        )

    token = create_session(
        user.id,
        previous_token=request.cookies.get(COOKIE_NAME)
    )

    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="strict",
        max_age=SESSION_TTL,
        path="/",
    )

    response.headers["Cache-Control"] = "no-store"

    return user

session_cookie = APIKeyCookie(
    name=COOKIE_NAME,
    auto_error=False
)


def get_current_user(
    token: str | None = Depends(session_cookie)
) -> UserPublic:

    if not token:

        raise HTTPException(
            status_code=401,
            detail="Authentication required"
        )

    user = get_session_user(token)

    if user is None:

        raise HTTPException(
            status_code=401,
            detail="Invalid or expired session"
        )

    return user

@router.get("/me", response_model=UserPublic)
def get_me(
    response: Response,
    current_user: UserPublic = Depends(get_current_user)
):

    response.headers["Cache-Control"] = "no-store"

    return current_user

@router.post(
    "/logout",
    status_code=204,
    dependencies=[Depends(require_trusted_origin)]
)
def logout(request: Request):

    token = request.cookies.get(COOKIE_NAME)

    if token:
        delete_session(token)

    response = Response(status_code=204)

    response.delete_cookie(
        key=COOKIE_NAME,
        path="/",
        secure=COOKIE_SECURE,
        httponly=True,
        samesite="strict"
    )

    return response