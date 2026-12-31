"""Import allowlisted scores from a completed synthetic run into LangSmith."""

import argparse
import os
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid5

from pydantic import ValidationError
from requests.adapters import Retry

from .baseline import from_report, read_report
from .dataset_loader import load_dataset
from .experiment import file_set, fingerprint


DIGEST = re.compile(r"sha256:[0-9a-f]{64}\Z")
MODEL = re.compile(r"(?:fixture-script|gemini-[a-z0-9][a-z0-9.-]{0,63})\Z")


def export_payload(report):
    """Build an upload from known IDs and numeric scores, never evidence or raw text."""
    dataset = load_dataset()
    snapshot = from_report(report)
    meta = snapshot.experiment
    annotations, fixtures = file_set()
    selected = {case.id for case in dataset.select_cases(split=snapshot.split)}
    if (snapshot.dataset_version != dataset.manifest.dataset_version
            or meta.fixture_fingerprint != fingerprint(fixtures)
            or meta.annotation_fingerprint != fingerprint(annotations)
            or not set(meta.selected_case_ids) <= selected):
        raise ValueError("The report does not match the local synthetic golden dataset")
    digests = {
        "dataset": snapshot.dataset_fingerprint, "fixtures": meta.fixture_fingerprint,
        "annotations": meta.annotation_fingerprint, "evaluator": meta.evaluator_fingerprint,
        "agent_prompt": meta.agent_prompt_fingerprint,
        **({"judge": meta.judge_fingerprint} if meta.judge_fingerprint else {}),
    }
    if any(not DIGEST.fullmatch(value) for value in digests.values()):
        raise ValueError("Experiment fingerprints must be valid digests")
    metadata = {
        "import_kind": "completed-synthetic-evaluation",
        "evaluation_run_id": str(snapshot.run_id), "evaluated_at": snapshot.timestamp.isoformat(),
        "dataset_version": dataset.manifest.dataset_version, "fingerprints": digests,
        "split": snapshot.split, "agent_mode": snapshot.mode, "judge_mode": snapshot.judge_mode,
        "repetitions": snapshot.repetitions, "case_count": len(meta.selected_case_ids),
    }
    if snapshot.git_commit and re.fullmatch(r"[0-9a-f]{40,64}", snapshot.git_commit):
        metadata.update(git_commit=snapshot.git_commit, git_dirty=snapshot.git_dirty)
    for field in ("agent_model", "judge_model"):
        value = getattr(snapshot, field)
        if value and MODEL.fullmatch(value):
            metadata[field] = value

    def scores(metrics):
        # Only the names selected by scored_metrics are used, with numeric cutoffs.
        return {name: {"value": metric.value, "samples": metric.samples} for name, metric in metrics.items()
                if metric.value is not None and re.fullmatch(r"[a-z0-9._]+(?:@[0-9]+)?", name)}

    cases = [
        {"case_id": case.case_id, "repetition": case.repetition, "status": case.status,
         "check_counts": dict(Counter(check.status for check in case.checks)),
         "critical_failures": sum(check.critical and check.status == "failed" for check in case.checks),
         "scores": scores(case.metrics)}
        for case in snapshot.cases
    ]
    return snapshot.run_id, metadata, cases, {
        "scores": scores(snapshot.metrics), "safety_gate": snapshot.safety_gate, **snapshot.safety_findings,
    }


def import_experiment(report, *, allow_upload=False, client_factory=None):
    if not allow_upload:
        raise ValueError("External upload requires --allow-upload")
    run_id, metadata, cases, aggregate = export_payload(report)
    if client_factory is None:
        from langsmith import Client

        api_key = os.environ.get("LANGSMITH_API_KEY")
        if not api_key:
            raise ValueError("Set LANGSMITH_API_KEY for this explicit import")
        client_factory = lambda: Client(
            api_url="https://api.smith.langchain.com", api_key=api_key, auto_batch_tracing=False,
            omit_traced_runtime_info=True, timeout_ms=10000, retry_config=Retry(total=1),
        )
    project = f"job-agent-synthetic-import-{run_id}"
    client = client_factory()
    try:
        client.create_project(project, metadata=metadata, upsert=True)
        imported_at = datetime.now(timezone.utc)
        for item in cases:
            case_id, repetition = item["case_id"], item["repetition"]
            trace_id = uuid5(run_id, f"{case_id}:{repetition}")
            client.create_run(
                "synthetic-evaluation-import", {"case_id": case_id, "repetition": repetition}, "chain",
                project_name=project, id=trace_id, start_time=imported_at, end_time=imported_at,
                outputs={key: value for key, value in item.items() if key not in {"case_id", "repetition"}},
                extra={"metadata": {"evaluation_run_id": str(run_id), "import_kind": metadata["import_kind"]}},
            )
            for name, metric in item["scores"].items():
                client.create_feedback(trace_id, key=name, score=metric["value"],
                                       feedback_id=uuid5(trace_id, name), stop_after_attempt=2)
        client.create_run(
            "synthetic-evaluation-summary", {"evaluation_run_id": str(run_id)}, "chain",
            project_name=project, id=uuid5(run_id, "summary"), start_time=imported_at,
            end_time=imported_at, outputs=aggregate,
        )
    finally:
        client.close(timeout=5)
    return project


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--allow-upload", action="store_true")
    args = parser.parse_args(argv)
    if not args.allow_upload:
        parser.exit(2, "External upload requires --allow-upload.\n")
    try:
        project = import_experiment(read_report(args.report), allow_upload=True)
    except (OSError, ValidationError, ValueError, KeyError):
        parser.exit(2, "Import configuration or synthetic report validation failed.\n")
    except Exception as error:
        parser.exit(5, f"LangSmith import failed ({type(error).__name__}). A partial import may remain.\n")
    print(f"Imported completed synthetic evaluation to {project}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
