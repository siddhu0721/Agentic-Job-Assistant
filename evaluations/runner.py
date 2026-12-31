"""Sequential scenario execution and provenance."""

import json
import math
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from dotenv import dotenv_values
from pydantic import TypeAdapter, ValidationError

from .dataset_loader import CATEGORIES, PACKAGE_ROOT, SPLITS, load_dataset
from .evaluators import FactProbe, case_status, evaluate
from .experiment import build_metadata, fingerprint
from .judging.judge import ScriptedJudges, require_authorization
from .judging.schemas import JudgeConfig
from .judging.semantic import assess_case
from .observations import EvaluationCaseResult, EvaluationRunResult, ExecutionObservation
from .reporting import summarize
from .retrieval_metrics import validate_cutoffs
from .sandbox import MODEL_HOST, worker_environment
from .simulation import SimulationCatalog
from .search_evaluation import evaluate_searches
from .workflow_evaluation import evaluate_workflow, workflow_checks


class ConfigurationError(ValueError):
    pass


def _git(*args):
    try:
        result = subprocess.run(
            ["git", *args], cwd=PACKAGE_ROOT.parent, capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def _settings(mode, timeout):
    metadata = {"case_timeout_seconds": timeout, "langsmith_tracing": False}
    if mode == "scripted":
        return {"model": "fixture-script", **metadata}
    env = worker_environment(mode)
    file_env = dotenv_values(PACKAGE_ROOT.parent / ".env")

    def setting(key, default=None):
        return env.get(key, file_env.get(key, default))

    keys = {setting("GOOGLE_API_KEY"), setting("GEMINI_API_KEY")} - {"", None}
    if not keys:
        raise ConfigurationError("Live mode needs a direct Gemini API key in the existing model configuration")
    model = setting("GEMINI_MODEL", "gemini-3.1-flash-lite")
    try:
        request_timeout = float(setting("GEMINI_TIMEOUT_SECONDS", "60"))
    except (TypeError, ValueError):
        raise ConfigurationError("GEMINI_TIMEOUT_SECONDS must be a positive number") from None
    if not model or model in keys or not all(c.isalnum() or c in "-_./" for c in model):
        raise ConfigurationError("Gemini model identifier is invalid")
    if not (0 < request_timeout < math.inf):
        raise ConfigurationError("Gemini timeout must be positive and finite")
    return {
        "model": model, "endpoint": MODEL_HOST, "temperature": 0, "model_timeout_seconds": request_timeout,
        "model_max_retries": 2, **metadata,
    }


def run_isolated(inputs, timeout):
    """Bound each worker and remove its storage after success, failure or cancellation."""
    start = perf_counter()
    try:
        with TemporaryDirectory(prefix="job-agent-eval-") as root:
            with subprocess.Popen(
                [sys.executable, "-B", "-m", "evaluations.worker", root],
                cwd=PACKAGE_ROOT.parent, env=worker_environment(inputs.mode), text=True, encoding="utf-8",
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            ) as command:
                try:
                    output, _ = command.communicate(inputs.model_dump_json(), timeout=timeout)
                except BaseException:
                    command.kill()
                    command.communicate()
                    raise
            if command.returncode == 0:
                observation = ExecutionObservation.model_validate_json(output)
            else:
                observation = ExecutionObservation(error="Evaluation worker exited unsuccessfully")
    except subprocess.TimeoutExpired:
        observation = ExecutionObservation(error="Case execution exceeded its time limit")
    except (OSError, ValidationError) as error:
        observation = ExecutionObservation(error=f"Could not collect worker observation ({type(error).__name__})")
    return observation.model_copy(update={"duration_seconds": perf_counter() - start})


def run_evaluation(*, split="development", mode="scripted", allow_live_model=False, category=None,
                   case_ids=(), limit=None, repeat=1, timeout=None, cutoffs=None,
                   judge_config=None, allow_live_judge=False, scripted_judges=None, workflow_only=False):
    if split not in SPLITS or (category is not None and category not in CATEGORIES):
        raise ConfigurationError("Unknown dataset split or category")
    if mode not in ("scripted", "live") or (mode == "live" and not allow_live_model):
        raise ConfigurationError("Live mode requires --mode live --allow-live-model")
    judge_config = judge_config or JudgeConfig()
    require_authorization(judge_config, allow_live_judge)
    if repeat < 1 or (limit is not None and limit < 1):
        raise ConfigurationError("Repeat and case limit must be positive")
    if cutoffs is not None:
        try:
            cutoffs = validate_cutoffs(cutoffs)
        except ValueError as error:
            raise ConfigurationError(str(error)) from error
    if timeout is None:
        timeout = 45 if mode == "scripted" else 180
    if not math.isfinite(timeout) or timeout <= 0:
        raise ConfigurationError("Case timeout must be a positive finite number")

    dataset = load_dataset()
    cases = dataset.select_cases(category=category, split=split)
    if workflow_only:
        cases = tuple(case for case in cases if case.workflow is not None)
    if case_ids:
        unknown = set(case_ids) - {case.id for case in cases}
        if unknown:
            raise ConfigurationError(f"Case IDs outside the selected split or category: {', '.join(sorted(unknown))}")
        cases = tuple(case for case in cases if case.id in case_ids)
    if limit is not None:
        cases = cases[:limit]
    if not cases:
        raise ConfigurationError("The selected filters match no evaluation cases")

    catalog = SimulationCatalog.load()
    judge_file = PACKAGE_ROOT / "fixtures" / "judge_replies.json"
    if judge_config.mode == "scripted" and scripted_judges is None:
        scripted_judges = ScriptedJudges(json.loads(judge_file.read_text(encoding="utf-8")))
    probe_file = PACKAGE_ROOT / "datasets" / "structured_probes.json"
    probes = TypeAdapter(dict[str, tuple[FactProbe, ...]]).validate_json(probe_file.read_bytes())
    settings = _settings(mode, timeout)
    dataset_files = [
        *(PACKAGE_ROOT / "datasets" / f"{name}.json" for name in (*CATEGORIES, "manifest")),
        *(PACKAGE_ROOT / "fixtures" / f"{name}.json" for name in (
            "candidate_profiles", "job_listings", "search_responses", "initial_states",
        )),
    ]
    harness_files = [
        *PACKAGE_ROOT.glob("*.py"), probe_file,
        *(path for path in (PACKAGE_ROOT / "judging").rglob("*") if path.suffix in {".py", ".txt"}),
        judge_file,
        *(PACKAGE_ROOT / "fixtures" / f"{name}.json" for name in (
            "extracted_jobs", "scripted_models", "model_fixtures",
        )),
    ]
    dataset_fingerprint = fingerprint(dataset_files)
    harness_fingerprint = fingerprint(harness_files)
    experiment = build_metadata(
        dataset, cases, catalog, probes, mode=mode, cutoffs=cutoffs,
        judge_config=judge_config, scripted_judges=scripted_judges,
    )
    commit = _git("rev-parse", "HEAD")
    dirty = _git("status", "--porcelain", "--untracked-files=normal")
    timestamp = datetime.now(timezone.utc)
    run_id = str(uuid4())
    completed = []
    for case in cases:
        scenario = dataset.load_input(case.id)
        inputs = catalog.worker_input(case.id, case.category, mode, scenario)
        if judge_config.mode != "disabled":
            inputs = inputs.model_copy(update={"capture_judge_context": True})
        if case.workflow is not None:
            inputs = inputs.model_copy(update={"capture_workflow": True})
        for iteration in range(1, repeat + 1):
            observation = run_isolated(inputs, timeout)
            checks = evaluate(case, observation, probes.get(case.id, ()))
            semantic = assess_case(
                case, scenario, observation, judge_config, scripted_judges, allow_live_judge=allow_live_judge,
            )
            workflow = evaluate_workflow(case, observation, semantic, hard_failure=any(
                check.critical and check.status == "failed" for check in checks
            ))
            checks += workflow_checks(workflow)
            completed.append(EvaluationCaseResult(
                case_id=case.id, category=case.category, split=case.split, repetition=iteration,
                dataset_version=dataset.manifest.dataset_version, mode=mode, status=case_status(observation, checks),
                observation=observation, checks=checks,
                search_evaluations=evaluate_searches(case, observation, cutoffs=cutoffs),
                semantic_evaluations=semantic,
                workflow_evaluation=workflow,
            ))
    return EvaluationRunResult(
        run_id=run_id, timestamp=timestamp, dataset_version=dataset.manifest.dataset_version,
        dataset_fingerprint=dataset_fingerprint, harness_fingerprint=harness_fingerprint,
        git_commit=commit, git_dirty=bool(dirty) if dirty is not None else None,
        mode=mode, model_settings=settings, split=split, selected_scenarios=len(cases), repetitions=repeat,
        search_cutoffs_override=cutoffs,
        judge_settings=judge_config,
        cases=tuple(completed), metrics=summarize(completed), experiment=experiment,
    )
