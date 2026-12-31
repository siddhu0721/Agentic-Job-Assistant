import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(PROJECT_ROOT / ".env")

DATA_ROOT = PROJECT_ROOT / "data"
AUTH_DB_PATH = PROJECT_ROOT / Path(os.getenv("AUTH_DB_PATH") or DATA_ROOT / "auth.sqlite3").expanduser()
USER_DATA_ROOT = PROJECT_ROOT / Path(os.getenv("USER_DATA_ROOT") or DATA_ROOT / "users").expanduser()
FRONTEND_ORIGIN = os.getenv("FRONTEND_ORIGIN", "http://127.0.0.1:3000").rstrip("/")
API_ORIGIN = os.getenv("API_ORIGIN", "http://127.0.0.1:8000").rstrip("/")
COOKIE_SECURE = os.getenv("AUTH_COOKIE_SECURE", "true").lower() != "false"
