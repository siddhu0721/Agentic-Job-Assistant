"""Private process entry point. Only input fixtures cross into this process."""

import json
import os
import re
import sys
from contextlib import ExitStack, redirect_stdout
from pathlib import Path

from .observations import ExecutionObservation
from .sandbox import IsolationError, install_worker_guard
from .simulation import SimulatedProviders, WorkerInput


def _redact(value, root):
    secrets = sorted({
        val for key, val in os.environ.items() if len(val) >= 8 and (
            key.upper().endswith(("_KEY", "_TOKEN", "_SECRET", "_PASSWORD", "_CREDENTIALS"))
            or key.upper() in {"GOOGLE_APPLICATION_CREDENTIALS"}
        )
    } | {str(root), str(Path.cwd()), root.as_posix(), Path.cwd().as_posix()}, key=len, reverse=True)

    def clean(text):
        for secret in secrets:
            text = text.replace(secret, "[redacted]")
        return re.sub(r"(?i)\bBearer\s+[^\s,;]+", "Bearer [redacted]", text)

    def visit(item):
        if isinstance(item, dict):
            return {
                clean(key): (
                    "[redacted]" if re.search(r"(?i)(api[_-]?key|cookie|authorization|password|secret|token)$", key)
                    else visit(entry)
                )
                for key, entry in item.items()
            }
        if isinstance(item, (list, tuple)):
            return [visit(entry) for entry in item]
        return clean(item) if isinstance(item, str) else item

    return visit(value)


def main():
    root = Path(sys.argv[1]).resolve()
    for name in ("TEMP", "TMP", "TMPDIR"):
        os.environ[name] = str(root)
    try:
        scenario = WorkerInput.model_validate_json(sys.stdin.read())
        with ExitStack() as stack, redirect_stdout(sys.stderr):
            violations = install_worker_guard(root, scenario.mode, stack)
            from .execution_adapter import execute

            providers = SimulatedProviders(scenario)
            providers.install(stack)
            observation = execute(scenario, root, providers, stack)
            if violations:
                observation = observation.model_copy(update={"error": violations[0]})
    except IsolationError as error:
        observation = ExecutionObservation(error=str(error))
    except Exception as error:
        observation = ExecutionObservation(error=f"Worker failed during setup or observation ({type(error).__name__})")
    print(json.dumps(_redact(observation.model_dump(mode="json"), root), allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
