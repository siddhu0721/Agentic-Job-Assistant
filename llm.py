import os
from functools import lru_cache

from langchain_google_genai import ChatGoogleGenerativeAI
import settings  # Loads the project's environment before Gemini configuration.


@lru_cache(maxsize=1)
def get_model():
    return ChatGoogleGenerativeAI(
        model=os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite"),
        temperature=0,
        timeout=float(os.getenv("GEMINI_TIMEOUT_SECONDS", "60")),
        max_retries=2,
    )
