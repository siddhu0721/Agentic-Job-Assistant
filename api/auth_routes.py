from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Request,
    Response
)

from fastapi.security import APIKeyCookie

from schemas import AuthCredentials, UserPublic
from settings import API_ORIGIN, COOKIE_SECURE, FRONTEND_ORIGIN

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

def get_auth_db(request: Request):
    return getattr(request.app.state, "auth_db_path", None)

def require_trusted_origin(request: Request):

    origins = request.headers.getlist("origin")
    trusted = getattr(request.app.state, "trusted_origins", {FRONTEND_ORIGIN, API_ORIGIN})

    if len(origins) != 1 or origins[0] not in trusted:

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
def register(credentials: AuthCredentials, request: Request):

    password = credentials.password.get_secret_value()

    if not 12 <= len(password) <= 128:

        raise HTTPException(
            status_code=400,
            detail="Password must contain 12 to 128 characters"
        )

    try:

        return create_user(
            str(credentials.email),
            password,
            db_path=get_auth_db(request)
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
        password,
        db_path=get_auth_db(request)
    )

    if user is None:

        raise HTTPException(
            status_code=401,
            detail="Invalid email or password"
        )

    token = create_session(
        user.id,
        previous_token=request.cookies.get(COOKIE_NAME),
        db_path=get_auth_db(request)
    )

    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        secure=getattr(request.app.state, "cookie_secure", COOKIE_SECURE),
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
    request: Request,
    token: str | None = Depends(session_cookie)
) -> UserPublic:

    if not token:

        raise HTTPException(
            status_code=401,
            detail="Authentication required"
        )

    user = get_session_user(token, db_path=get_auth_db(request))

    if user is None:

        raise HTTPException(
            status_code=401,
            detail="Invalid or expired session"
        )

    expected_user = request.headers.get("x-expected-user")
    if expected_user is not None and expected_user != user.id:
        raise HTTPException(status_code=401, detail="The signed-in account changed")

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
        expected_user = request.headers.get("x-expected-user")
        if expected_user is not None:
            user = get_session_user(token, db_path=get_auth_db(request))
            if user is not None and user.id != expected_user:
                raise HTTPException(status_code=401, detail="The signed-in account changed")
        delete_session(token, db_path=get_auth_db(request))

    response = Response(status_code=204)

    response.delete_cookie(
        key=COOKIE_NAME,
        path="/",
        secure=getattr(request.app.state, "cookie_secure", COOKIE_SECURE),
        httponly=True,
        samesite="strict"
    )

    return response
