"""Compatibility metadata for synthetic evaluation runs."""

import hashlib
import json

from pydantic import BaseModel, ConfigDict

from .dataset_loader import CATEGORIES, PACKAGE_ROOT


CONVENTIONS = {
    "classification": "required-checks-v1",
    "tools": "one-to-one-required-occurrences-v1",
    "retrieval": "fixed-k-unique-exponential-gain-v1",
    "workflow": "observable-goals-v1",
    "semantic": "assessed-claims-and-dimension-means-v1",
    "aggregation": "all-repetitions-macro-unless-micro-labelled-v1",
    "latency": "wall-clock-including-isolated-worker-startup-v1",
}
EVALUATOR_FILES = (
    "dataset_loader.py", "schemas.py", "observations.py", "evaluators.py", "tool_matching.py", "tool_arguments.py",
    "tool_metrics.py", "retrieval_metrics.py", "search_models.py", "search_evaluation.py",
    "search_observer.py", "workflow_types.py", "workflow_evaluation.py", "workflow_observer.py",
    "execution_adapter.py", "simulation.py", "sandbox.py", "worker.py", "reporting.py",
)


class ExperimentMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: int = 1
    fixture_fingerprint: str
    annotation_fingerprint: str
    evaluator_fingerprint: str
    judge_fingerprint: str | None = None
    agent_prompt_fingerprint: str
    conventions: dict[str, str]
    selected_case_ids: tuple[str, ...]
    case_fingerprints: dict[str, str]
    retrieval_contracts: dict[str, str]
    data_scope: str = "synthetic-golden-fixtures"


def digest(value):
    return "sha256:" + hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
    ).hexdigest()


def fingerprint(files, *, root=PACKAGE_ROOT):
    return digest({path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                   for path in sorted(files)})


def file_set():
    annotations = [*(PACKAGE_ROOT / "datasets" / f"{name}.json" for name in (*CATEGORIES, "manifest")),
                   PACKAGE_ROOT / "datasets" / "structured_probes.json"]
    fixtures = [path for path in (PACKAGE_ROOT / "fixtures").glob("*.json") if path.name != "judge_replies.json"]
    return annotations, fixtures


def build_metadata(dataset, cases, catalog, probes, *, mode, cutoffs, judge_config, scripted_judges):
    annotations, fixtures = file_set()
    judge = None
    if judge_config.mode != "disabled":
        judge_sources = [path for path in (PACKAGE_ROOT / "judging").rglob("*")
                         if path.suffix in {".py", ".txt"} and path.name != "calibration.py"]
        judge = digest({
            "sources": fingerprint(judge_sources),
            "settings": judge_config.model_dump(mode="json"),
            "scripted_replies": scripted_judges.replies if judge_config.mode == "scripted" else None,
        })
    case_fingerprints = {}
    search_contracts = {}
    for case in cases:
        worker = catalog.worker_input(case.id, case.category, mode, dataset.load_input(case.id))
        case_fingerprints[case.id] = digest({
            "reference": case.model_dump(mode="json"),
            "fixture_inputs": worker.model_dump(mode="json"),
            "probes": [probe.model_dump(mode="json") for probe in probes.get(case.id, ())],
        })
        if case.category == "ranking":
            search_contracts[case.id] = digest({
                "cutoffs_override": cutoffs, "search": case.input.model_dump(mode="json").get("search"),
                "relevance": case.expected.model_dump(mode="json"),
            })
    return ExperimentMetadata(
        fixture_fingerprint=fingerprint(fixtures),
        annotation_fingerprint=fingerprint(annotations),
        evaluator_fingerprint=fingerprint(PACKAGE_ROOT / name for name in EVALUATOR_FILES),
        judge_fingerprint=judge,
        agent_prompt_fingerprint=fingerprint([PACKAGE_ROOT.parent / "prompts.py"], root=PACKAGE_ROOT.parent),
        conventions=CONVENTIONS,
        selected_case_ids=tuple(case.id for case in cases),
        case_fingerprints=case_fingerprints,
        retrieval_contracts=search_contracts,
    )
