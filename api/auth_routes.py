from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Request,
    Response
)

from fastapi.security import APIKeyCookie
from sqlite3 import Error as SQLiteError

from auth_rate_limit import Bucket, RateLimitCapacityError
from observability import record_auth_event
from schemas import AUTH_PASSWORD_MAX, AuthCredentials, RegistrationCredentials, UserPublic
from settings import API_ORIGIN, COOKIE_SECURE, FRONTEND_ORIGIN, normalized_ip

from auth_store import (
    SESSION_TTL,
    DuplicateEmailError,
    create_user,
    authenticate_user,
    create_session,
    get_session_user,
    delete_session,
    normalize_email,
)


router = APIRouter(
    prefix="/auth",
    tags=["Authentication"]
)


COOKIE_NAME = "session_token"
AUTH_BODY_LIMIT = 8192
AUTH_ATTEMPT_PATHS = {"/auth/login", "/auth/register"}
ATTEMPT_RESPONSES = {
    413: {"description": "Authentication request body exceeds 8192 bytes"},
    429: {
        "description": "Too many authentication requests",
        "headers": {"Retry-After": {
            "description": "Seconds until the exhausted allowance resets", "schema": {"type": "integer", "minimum": 1},
        }},
    },
    503: {"description": "Authentication is temporarily unavailable"},
}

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


def _source_address(request: Request, trusted_proxies: frozenset[str]) -> str:
    try:
        peer = normalized_ip(request.client.host) if request.client else "unknown"
    except ValueError:
        # Some ASGI transports have no IP peer. Share a single bucket there.
        peer = "unknown"
    forwarded = request.headers.getlist("x-forwarded-for")
    alternate = any(header in request.headers for header in ("forwarded", "x-real-ip"))
    if peer not in trusted_proxies:
        if forwarded or alternate:
            raise HTTPException(status_code=403, detail="Untrusted forwarding headers")
        return peer
    try:
        if len(forwarded) != 1 or alternate:
            raise ValueError
        return normalized_ip(forwarded[0].strip())
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid forwarded client address") from None


def _limiter_unavailable():
    record_auth_event("rate_limiter_unavailable")
    return HTTPException(status_code=503, detail="Authentication is temporarily unavailable.")


def _admit(request: Request, *, endpoint: str, email: str = ""):
    config = getattr(request.app.state, "auth_settings", None)
    limiter = getattr(request.app.state, "auth_rate_limiter", None)
    if config is None or limiter is None:
        raise _limiter_unavailable()
    source = _source_address(request, config.trusted_proxy_ips)
    if endpoint == "login":
        buckets = (
            Bucket("login:account", normalize_email(email), config.login_account_limit, config.login_window_seconds),
            Bucket("login:source", source, config.login_source_limit, config.login_window_seconds),
        )
    else:
        buckets = (Bucket("register:source", source, config.register_source_limit, config.register_window_seconds),)
    try:
        retry_after = limiter.consume(*buckets)
    except (SQLiteError, RateLimitCapacityError):
        raise _limiter_unavailable() from None
    if retry_after is not None:
        record_auth_event("login_throttled" if endpoint == "login" else "registration_throttled")
        raise HTTPException(
            status_code=429, detail="Too many requests. Try again later.", headers={"Retry-After": str(retry_after)},
        )


@router.post(
    "/register",
    response_model=UserPublic,
    status_code=201,
    dependencies=[Depends(require_trusted_origin)],
    responses=ATTEMPT_RESPONSES,
)
def register(credentials: RegistrationCredentials, request: Request):
    _admit(request, endpoint="register")

    try:

        return create_user(
            str(credentials.email),
            credentials.password.get_secret_value(),
            db_path=get_auth_db(request)
        )

    except DuplicateEmailError as error:

        raise HTTPException(
            status_code=409,
            detail="Could not create an account. If you already registered, try signing in."
        ) from error
    except SQLiteError:
        raise HTTPException(status_code=503, detail="Authentication is temporarily unavailable.") from None

@router.post(
    "/login",
    response_model=UserPublic,
    dependencies=[Depends(require_trusted_origin)],
    responses=ATTEMPT_RESPONSES,
)
def login(
    credentials: AuthCredentials,
    request: Request,
    response: Response
):

    password = credentials.password.get_secret_value()

    _admit(request, endpoint="login", email=str(credentials.email))

    if not 1 <= len(password) <= AUTH_PASSWORD_MAX:
        record_auth_event("login_failed")
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password"
        )

    try:
        user = authenticate_user(str(credentials.email), password, db_path=get_auth_db(request))
        token = create_session(
            user.id, previous_token=request.cookies.get(COOKIE_NAME), db_path=get_auth_db(request),
        ) if user is not None else None
    except SQLiteError:
        raise HTTPException(status_code=503, detail="Authentication is temporarily unavailable.") from None

    if user is None:

        record_auth_event("login_failed")
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password"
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
    record_auth_event("login_succeeded")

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

        record_auth_event("session_validation_failed")
        raise HTTPException(
            status_code=401,
            detail="Authentication required"
        )

    user = get_session_user(token, db_path=get_auth_db(request))

    if user is None:

        record_auth_event("session_validation_failed")
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired session"
        )

    expected_user = request.headers.get("x-expected-user")
    if expected_user is not None and expected_user != user.id:
        record_auth_event("session_validation_failed")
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
                record_auth_event("session_validation_failed")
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
    record_auth_event("logout")

    return response
