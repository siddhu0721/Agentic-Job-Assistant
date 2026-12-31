"""Explicitly authorized Gemini judge transport with a disposable worker boundary."""

import json
import os
import subprocess
import sys
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from pydantic import ValidationError

from ..sandbox import install_worker_guard, worker_environment
from .judge import Reply, assess, require_authorization, result_for
from .schemas import EvidenceBundle, JudgeConfig, JudgeResult, Judgment


PROJECT = Path(__file__).resolve().parents[2]


def gemini_transport(config, key):
    from langchain_google_genai import ChatGoogleGenerativeAI

    model = ChatGoogleGenerativeAI(
        model=config.model, api_key=key, vertexai=False,
        # The installed SDK expects an attempt count. Zero restores SDK retries.
        temperature=config.temperature, timeout=config.timeout_seconds, max_retries=1,
    )
    output = model.with_structured_output(Judgment, method="json_schema", include_raw=True)

    def invoke(messages):
        result = output.invoke(list(messages))
        return Reply(result["parsed"], getattr(result.get("raw"), "usage_metadata", None))

    return invoke


def run_isolated_judge(bundle, config, *, allow_live_judge=False, judge_empty_answer=False):
    require_authorization(config, allow_live_judge)
    if config.mode != "live":
        raise ValueError("The live worker only accepts live judge configuration")
    start = perf_counter()
    env = worker_environment("live")
    for name in ("LANGSMITH_API_KEY", "LANGCHAIN_API_KEY"):
        env.pop(name, None)
    try:
        with TemporaryDirectory(prefix="job-agent-judge-") as root:
            with subprocess.Popen(
                [sys.executable, "-B", "-m", "evaluations.judging.live", root, "--allow-live-judge"],
                cwd=PROJECT, env=env, text=True, encoding="utf-8",
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            ) as process:
                try:
                    packet = json.dumps({
                        "bundle": bundle.model_dump(mode="json"), "config": config.model_dump(mode="json"),
                        "judge_empty_answer": judge_empty_answer,
                    })
                    output, _ = process.communicate(packet, timeout=15 + config.timeout_seconds * (1 + config.retries))
                except BaseException:
                    process.kill()
                    process.communicate()
                    raise
                if process.returncode == 0:
                    result = JudgeResult.model_validate_json(output)
                    if (result.case_id, result.step, result.mode) != (bundle.case_id, bundle.step, config.mode):
                        raise ValueError("Judge worker reported a different evaluation")
                    return result.model_copy(update={"duration_seconds": perf_counter() - start})
    except subprocess.TimeoutExpired:
        code, reason = "timeout", "Judge worker exceeded its wall-clock limit"
    except (OSError, ValidationError, ValueError):
        code, reason = "worker_error", "Judge worker returned no usable result"
    else:
        code, reason = "worker_error", "Judge worker exited unsuccessfully"
    return result_for(
        config, bundle.case_id, step=bundle.step, status="error", error_code=code, reason=reason,
        evidence_coverage=bundle.coverage, evidence_gaps=bundle.evidence_gaps, duration_seconds=perf_counter() - start,
    )


def _main():
    if len(sys.argv) != 3 or sys.argv[2] != "--allow-live-judge":
        return 2
    from dotenv import dotenv_values

    from ..worker import _redact

    root = Path(sys.argv[1]).resolve()
    for name in ("TEMP", "TMP", "TMPDIR"):
        os.environ[name] = str(root)
    packet = json.load(sys.stdin)
    config = JudgeConfig.model_validate(packet["config"])
    if config.mode != "live":
        return 2
    bundle = EvidenceBundle.model_validate(packet["bundle"])
    try:
        with ExitStack() as stack, redirect_stdout(sys.stderr):
            violations = install_worker_guard(root, "live", stack)
            envfile = dotenv_values(PROJECT / ".env")
            key = (
                os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
                or envfile.get("GOOGLE_API_KEY") or envfile.get("GEMINI_API_KEY")
            )
            if not key:
                result = result_for(
                    config, bundle.case_id, step=bundle.step, status="error",
                    error_code="missing_credentials", reason="Gemini judge credentials are unavailable",
                )
            else:
                result = assess(
                    bundle, config, transport=gemini_transport(config, key), allow_live_judge=True,
                    judge_empty_answer=packet.get("judge_empty_answer") is True,
                )
            if violations:
                result = result_for(
                    config, bundle.case_id, step=bundle.step, status="error",
                    error_code="isolation_error", reason="Judge transport violated the worker isolation policy",
                )
    except Exception:
        result = result_for(
            config, bundle.case_id, step=bundle.step, status="error",
            error_code="worker_error", reason="Judge worker setup failed",
        )
    # Only the typed result crosses the pipe. Normalize accidental key echo
    # before serialization so no provider credentials reach result files.
    data = _redact(result.model_dump(mode="json"), root)
    if key := locals().get("key"):
        output = json.dumps(data, ensure_ascii=False).replace(key, "[redacted]")
    else:
        output = json.dumps(data, ensure_ascii=False)
    print(output)
    return 0


if __name__ == "__main__":
    sys.exit(_main())
