"""Isolate both application and evaluation test suites before collection."""

import pytest


def pytest_configure(config):
    # Application modules read configuration at import time. A fixture alone
    # runs too late to protect those imports from a developer's environment.
    environment = pytest.MonkeyPatch()
    config.add_cleanup(environment.undo)
    environment.setenv("PYTHON_DOTENV_DISABLED", "1")

    for name in (
        "APP_ENV", "FRONTEND_ORIGIN", "API_ORIGIN", "API_DOCS_ENABLED",
        "AUTH_COOKIE_SECURE", "AUTH_TRUSTED_PROXY_IPS", "AUTH_LOGIN_ACCOUNT_LIMIT",
        "AUTH_LOGIN_SOURCE_LIMIT", "AUTH_LOGIN_WINDOW_SECONDS", "AUTH_REGISTER_SOURCE_LIMIT",
        "AUTH_REGISTER_WINDOW_SECONDS", "AUTH_RATE_LIMIT_MAX_BUCKETS", "AUTH_DB_PATH",
        "USER_DATA_ROOT", "JOB_AGENT_TELEMETRY_DIR", "GEMINI_MODEL", "GEMINI_TIMEOUT_SECONDS",
        "GOOGLE_API_KEY", "GEMINI_API_KEY", "GOOGLE_APPLICATION_CREDENTIALS",
        "TAVILY_API_KEY", "LANGSMITH_API_KEY", "LANGCHAIN_API_KEY",
    ):
        environment.delenv(name, raising=False)
    environment.setenv("AUTH_RATE_LIMIT_SECRET", "ad" * 32)

    from settings import TRACE_SWITCHES

    for name in TRACE_SWITCHES:
        environment.setenv(name, "false")
