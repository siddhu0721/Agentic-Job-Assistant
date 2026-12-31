"""Regenerate the client types from FastAPI without starting the app or opening a database."""

import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from api.main import app


def main():
    frontend = Path(__file__).resolve().parents[1] / "frontend"
    with TemporaryDirectory() as temporary:
        document = Path(temporary) / "openapi.json"
        document.write_text(json.dumps(app.openapi()), encoding="utf-8")
        subprocess.run(
            [
                "node", "node_modules/openapi-typescript/bin/cli.js",
                str(document), "--output", "src/lib/generated-api.ts",
            ],
            cwd=frontend,
            check=True,
        )


if __name__ == "__main__":
    main()
