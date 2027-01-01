import os
import re
from dataclasses import dataclass, field
from ipaddress import IPv6Address, ip_address
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(PROJECT_ROOT / ".env")

DATA_ROOT = PROJECT_ROOT / "data"
AUTH_DB_PATH = PROJECT_ROOT / Path(os.getenv("AUTH_DB_PATH") or DATA_ROOT / "auth.sqlite3").expanduser()
USER_DATA_ROOT = PROJECT_ROOT / Path(os.getenv("USER_DATA_ROOT") or DATA_ROOT / "users").expanduser()
FRONTEND_ORIGIN = os.getenv("FRONTEND_ORIGIN", "http://127.0.0.1:3000").rstrip("/")
API_ORIGIN = os.getenv("API_ORIGIN", "http://127.0.0.1:8000").rstrip("/")
COOKIE_SECURE = os.getenv("AUTH_COOKIE_SECURE", "true").lower() != "false"

TRACE_SWITCHES = (
    "LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING", "LANGCHAIN_TRACING_V2",
    "LANGSMITH_OTEL_ENABLED",
)


def _flag(env, key, default):
    raw = env.get(key)
    if raw is None or not raw.strip():
        return default
    value = raw.strip().casefold()
    if value in {"true", "1", "on", "yes"}:
        return True
    if value in {"false", "0", "off", "no"}:
        return False
    raise ValueError(f"{key} must be true or false")


def _positive_int(env, key, default, upper_bound):
    raw = env.get(key, str(default))
    if not re.fullmatch(r"[0-9]{1,9}", raw) or not 1 <= int(raw) <= upper_bound:
        raise ValueError(f"{key} must be an integer between 1 and {upper_bound}")
    return int(raw)


def _origin(value, key, *, https_only):
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        port = parsed.port
        allowed = {"https"} if https_only else {"http", "https"}
        if (parsed.scheme not in allowed or not host or parsed.username is not None
                or parsed.path not in {"", "/"} or "?" in value or "#" in value
                or not re.fullmatch(r"[A-Za-z0-9.\-:\[\]]+", parsed.netloc)
                or any(char.isspace() for char in value) or port == 0 or parsed.netloc.endswith(":")):
            raise ValueError
    except ValueError:
        scheme = "HTTPS" if https_only else "HTTP or HTTPS"
        raise ValueError(f"{key} must be an exact {scheme} origin without credentials or a path") from None
    authority = f"[{host}]" if ":" in host else host
    if port is not None and port != (443 if parsed.scheme == "https" else 80):
        authority += f":{port}"
    return f"{parsed.scheme}://{authority}"


def normalized_ip(value: str) -> str:
    if "%" in value:
        raise ValueError("Scoped IP addresses are not supported")
    address = ip_address(value)
    if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return address.compressed


@dataclass(frozen=True)
class AuthSettings:
    environment: str
    frontend_origin: str
    api_origin: str
    cookie_secure: bool
    docs_enabled: bool
    rate_limit_secret: bytes | None = field(repr=False)
    login_account_limit: int
    login_source_limit: int
    login_window_seconds: int
    register_source_limit: int
    register_window_seconds: int
    max_buckets: int
    trusted_proxy_ips: frozenset[str]

    @classmethod
    def from_env(cls, env=None, *, frontend_origin=None, api_origin=None, cookie_secure=None):
        env = os.environ if env is None else env
        environment = env.get("APP_ENV", "development").strip().casefold()
        if environment not in {"development", "production"}:
            raise ValueError("APP_ENV must be development or production")
        production = environment == "production"
        frontend = frontend_origin if frontend_origin is not None else env.get("FRONTEND_ORIGIN")
        api = api_origin if api_origin is not None else env.get("API_ORIGIN")
        if production and (not frontend or not api):
            raise ValueError("Production requires explicit FRONTEND_ORIGIN and API_ORIGIN")
        cookie_secure = _flag(env, "AUTH_COOKIE_SECURE", True) if cookie_secure is None else cookie_secure
        docs_enabled = _flag(env, "API_DOCS_ENABLED", not production)
        raw_secret = env.get("AUTH_RATE_LIMIT_SECRET", "").strip()
        if raw_secret and not re.fullmatch(r"[0-9a-fA-F]{64}", raw_secret):
            raise ValueError("AUTH_RATE_LIMIT_SECRET must contain 64 hexadecimal characters")
        if production:
            if not cookie_secure:
                raise ValueError("Production requires AUTH_COOKIE_SECURE=true")
            if not raw_secret:
                raise ValueError("Production requires AUTH_RATE_LIMIT_SECRET")
            if docs_enabled:
                raise ValueError("Production requires API_DOCS_ENABLED=false")
            if any(_flag(env, key, False) for key in TRACE_SWITCHES):
                raise ValueError("Production requires external tracing to be disabled")
        try:
            proxies = frozenset(
                normalized_ip(item.strip()) for item in env.get("AUTH_TRUSTED_PROXY_IPS", "").split(",")
                if item.strip()
            )
        except ValueError:
            raise ValueError("AUTH_TRUSTED_PROXY_IPS must list exact IP addresses") from None
        return cls(
            environment=environment,
            frontend_origin=_origin(frontend or "http://127.0.0.1:3000", "FRONTEND_ORIGIN", https_only=production),
            api_origin=_origin(api or "http://127.0.0.1:8000", "API_ORIGIN", https_only=production),
            cookie_secure=cookie_secure, docs_enabled=docs_enabled,
            rate_limit_secret=bytes.fromhex(raw_secret) if raw_secret else None,
            login_account_limit=_positive_int(env, "AUTH_LOGIN_ACCOUNT_LIMIT", 10, 10_000),
            login_source_limit=_positive_int(env, "AUTH_LOGIN_SOURCE_LIMIT", 30, 10_000),
            login_window_seconds=_positive_int(env, "AUTH_LOGIN_WINDOW_SECONDS", 900, 86_400),
            register_source_limit=_positive_int(env, "AUTH_REGISTER_SOURCE_LIMIT", 5, 10_000),
            register_window_seconds=_positive_int(env, "AUTH_REGISTER_WINDOW_SECONDS", 3600, 86_400),
            max_buckets=_positive_int(env, "AUTH_RATE_LIMIT_MAX_BUCKETS", 50_000, 1_000_000),
            trusted_proxy_ips=proxies,
        )
