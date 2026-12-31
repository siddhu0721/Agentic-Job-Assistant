import ast
import json
import os
import shutil
import subprocess
import sys
from dataclasses import fields
from pathlib import Path

import pytest

from evaluations.dataset_loader import DatasetValidationError, PACKAGE_ROOT, load_dataset
from evaluations.schemas import ARGUMENT_TYPES, REQUIRED_ARGUMENTS


REPO_ROOT = PACKAGE_ROOT.parent
CATEGORY_COUNTS = {
    "tool_selection": 15,
    "eligibility": 7,
    "ranking": 8,
    "human_in_the_loop": 5,
    "groundedness": 4,
    "workflow": 10,
}


@pytest.fixture
def local_dataset(tmp_path):
    for name in ("fixtures", "datasets"):
        shutil.copytree(PACKAGE_ROOT / name, tmp_path / name)
    return tmp_path


def change_json(root, path, change):
    file = root / path
    document = json.loads(file.read_text(encoding="utf-8"))
    change(document)
    file.write_text(json.dumps(document), encoding="utf-8")


def case_with_id(cases, case_id):
    return next(case for case in cases if case["id"] == case_id)


def offline_python(*args, cwd):
    env = os.environ.copy()
    env.update(
        PYTHONPATH=str(REPO_ROOT),
        LANGSMITH_TRACING="false",
        LANGSMITH_TRACING_V2="false",
        LANGCHAIN_TRACING="false",
        LANGCHAIN_TRACING_V2="false",
    )
    return subprocess.run(
        [sys.executable, "-B", *args], cwd=cwd, env=env,
        capture_output=True, text=True, timeout=30,
    )


def test_load_all_cases_and_summary_from_another_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    dataset = load_dataset()
    cases = dataset.select_cases(split="all")
    summary = dataset.summary()
    assert dataset.manifest.annotation_status == "provisional"
    assert summary.total_cases == 49
    assert summary.category_counts == CATEGORY_COUNTS
    assert summary.split_counts == {"development": 43, "holdout": 6}
    assert [case.id for case in cases] == sorted({case.id for case in cases})
    assert dataset.get_case("tool-08").description
    with pytest.raises(KeyError):
        dataset.get_case("missing-case")


@pytest.mark.parametrize("category", CATEGORY_COUNTS)
def test_category_and_split_filtering(category):
    dataset = load_dataset()
    development = dataset.select_cases(category=category)
    holdout = dataset.select_cases(category=category, split="holdout")
    assert development
    if category != "workflow":
        assert holdout
    assert {case.category for case in (*development, *holdout)} == {category}
    assert {case.split for case in development} == {"development"}
    assert {case.split for case in holdout} == (set() if category == "workflow" else {"holdout"})
    assert len(development) + len(holdout) == CATEGORY_COUNTS[category]
    assert {case.scenario_group for case in development}.isdisjoint(
        case.scenario_group for case in holdout
    )


def test_default_selection_excludes_holdout_and_checks_groups_across_categories():
    dataset = load_dataset()
    development = dataset.select_cases()
    holdout = dataset.select_cases(split="holdout")
    assert len(development) == 43 and len(holdout) == 6
    assert {case.scenario_group for case in development}.isdisjoint(
        case.scenario_group for case in holdout
    )


def test_resolve_fixture_references_without_exposing_annotations():
    dataset = load_dataset()
    for case in dataset.select_cases(split="all"):
        scenario = dataset.load_input(case.id)
        assert {field.name for field in fields(scenario)} == {
            "input", "candidate", "jobs", "search_response", "initial_state",
        }
        assert "expected" not in scenario.input.model_dump()
        assert "rationale" not in scenario.input.model_dump()
        assert set(case.input.fixtures.jobs) <= scenario.jobs.keys()
        assert (scenario.candidate is None) == (case.input.fixtures.candidate is None)
        assert (scenario.initial_state is None) == (case.input.fixtures.initial_state is None)
        if case.input.fixtures.search_response is not None:
            assert scenario.search_response is not None
            for reply in scenario.search_response.responses:
                assert set(reply.job_ids) <= scenario.jobs.keys()
                assert reply.target_job is None or reply.target_job in scenario.jobs
    duplicate = dataset.load_input("tool-02").search_response.responses[0]
    assert duplicate.job_ids == ("ml-intern-strict", "ml-intern-strict")
    assert sorted(dataset.load_input("tool-02").jobs) == ["ml-intern-strict"]


def test_reference_fields_are_rejected_inside_inputs(local_dataset):
    change_json(local_dataset, "datasets/tool_selection.json", lambda cases: cases[0]["input"].update(
        expected={"answer": "This must remain on the evaluator side."}
    ))
    with pytest.raises(DatasetValidationError, match="input.expected: Extra inputs"):
        load_dataset(local_dataset)


def test_listing_urls_must_use_the_synthetic_example_namespace(local_dataset):
    change_json(local_dataset, "fixtures/job_listings.json", lambda fixtures: fixtures[
        "ml-intern-strict"
    ]["listing"].update(application_link="https://careers.invalid/jobs/123"))
    with pytest.raises(DatasetValidationError, match="use a reserved HTTPS example domain"):
        load_dataset(local_dataset)


@pytest.mark.parametrize("label", [-1, 4, True, "3"])
def test_invalid_relevance_labels_are_rejected(local_dataset, label):
    change_json(local_dataset, "datasets/ranking.json", lambda cases: cases[0]["expected"]["relevance"].update(
        {"backend-platform": label}
    ))
    with pytest.raises(DatasetValidationError, match="relevance.backend-platform"):
        load_dataset(local_dataset)


@pytest.mark.parametrize(("key", "value"), [("category", "other"), ("split", "test")])
def test_invalid_category_or_split(local_dataset, key, value):
    change_json(local_dataset, "datasets/tool_selection.json", lambda cases: case_with_id(cases, "tool-01").update({key: value}))
    with pytest.raises(DatasetValidationError, match="tool_selection.json"):
        load_dataset(local_dataset)


def test_missing_fixture_references_include_nested_provider_references(local_dataset):
    change_json(local_dataset, "datasets/tool_selection.json", lambda cases: case_with_id(cases, "tool-02")["input"]["fixtures"].update(
        {"candidate": "unknown-candidate"}
    ))
    change_json(local_dataset, "fixtures/search_responses.json", lambda fixtures: fixtures[
        "ml-title-board"
    ]["responses"][0]["job_ids"].append("unknown-posting"))
    with pytest.raises(DatasetValidationError) as failure:
        load_dataset(local_dataset)
    assert "missing candidate fixture 'unknown-candidate'" in str(failure.value)
    assert "missing job fixture 'unknown-posting'" in str(failure.value)


def test_duplicate_case_id_across_shards(local_dataset):
    change_json(local_dataset, "datasets/ranking.json", lambda cases: cases[0].update(id="tool-01"))
    with pytest.raises(DatasetValidationError, match="duplicate case ID"):
        load_dataset(local_dataset)


def test_duplicate_fixture_keys_are_rejected(local_dataset):
    path = local_dataset / "fixtures" / "candidate_profiles.json"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("{", '{"cs-fresher": {},', 1), encoding="utf-8")
    with pytest.raises(DatasetValidationError, match="duplicate JSON key 'cs-fresher'"):
        load_dataset(local_dataset)


@pytest.mark.parametrize(("case_id", "tool"), [("tool-02", "search_job_opportunities"), ("tool-06", "list_jobs")])
def test_contradictions_in_required_or_alternative_tools(local_dataset, case_id, tool):
    change_json(
        local_dataset, "datasets/tool_selection.json",
        lambda cases: case_with_id(cases, case_id)["expected"]["turns"][0]["tools"]["forbidden"].append(tool),
    )
    with pytest.raises(DatasetValidationError, match="forbidden tools are also required"):
        load_dataset(local_dataset)


def test_rejects_unrecognized_tool_arguments(local_dataset):
    change_json(local_dataset, "datasets/tool_selection.json", lambda cases: case_with_id(cases, "tool-04")["expected"]["turns"][0][
        "tools"
    ]["required"][0]["arguments"].append({"argument": "min_experience", "operator": "equals", "value": 0}))
    with pytest.raises(DatasetValidationError, match="unknown model-visible argument 'min_experience'"):
        load_dataset(local_dataset)


def test_rejects_conversation_steps_out_of_order(local_dataset):
    change_json(local_dataset, "datasets/tool_selection.json", lambda cases: case_with_id(cases, "tool-08")["input"]["steps"].reverse())
    with pytest.raises(DatasetValidationError, match="conversation steps must be consecutive"):
        load_dataset(local_dataset)


def test_rejects_approval_before_its_binding_step(local_dataset):
    change_json(local_dataset, "fixtures/initial_states.json", lambda states: states["track-turn-binding"][
        "approvals"
    ]["track-request"].update(bind_after_step=2))
    with pytest.raises(DatasetValidationError, match="approval must bind to an earlier message"):
        load_dataset(local_dataset)


def test_rejects_writes_on_initial_unapproved_request(local_dataset):
    def add_early_write(cases):
        outcomes = cases[1]["expected"]["outcomes"]
        outcomes[0].update(
            tracker_changes=outcomes[1]["tracker_changes"], tracker_count_delta=1,
            chat_status="ready", approval_required=False,
        )

    change_json(local_dataset, "datasets/human_in_the_loop.json", add_early_write)
    with pytest.raises(DatasetValidationError, match="writes require an explicit approval"):
        load_dataset(local_dataset)


def test_rejects_scenario_overlap_across_splits_and_categories(local_dataset):
    change_json(local_dataset, "datasets/groundedness.json",
                lambda cases: cases[3].update(scenario_group="specified-ai-title"))
    with pytest.raises(DatasetValidationError, match="scenario group .* overlaps dataset splits"):
        load_dataset(local_dataset)


def test_rejects_cyclic_ranking(local_dataset):
    change_json(local_dataset, "datasets/ranking.json", lambda cases: cases[0]["expected"]["order"].append(
        {"before": "backend-support", "after": "backend-platform"}
    ))
    with pytest.raises(DatasetValidationError, match="ranking precedence contains a cycle"):
        load_dataset(local_dataset)


def test_detects_inconsistent_manifest(local_dataset):
    change_json(local_dataset, "datasets/manifest.json", lambda manifest: manifest.update(total_cases=31))
    with pytest.raises(DatasetValidationError, match="total_cases does not match"):
        load_dataset(local_dataset)


@pytest.mark.parametrize("payload", ['[{"id":', "null"])
def test_cli_reports_failure_and_counts(local_dataset, payload):
    (local_dataset / "datasets" / "ranking.json").write_text(payload, encoding="utf-8")
    result = offline_python("-m", "evaluations.validate_dataset", "--root", str(local_dataset), cwd=local_dataset)
    assert result.returncode == 1
    assert "ranking.json" in result.stderr
    assert "Total cases:" in result.stdout
    assert "Categories:" in result.stdout and "Splits:" in result.stdout
    assert "Validation passed." not in result.stdout


def test_loading_and_validating_are_offline_and_do_not_open_real_data(tmp_path):
    script = """
import os
import sys
from pathlib import Path

root = Path(sys.argv[1])
def protect(event, args):
    if event.startswith(("socket.", "sqlite3.")) or event == "subprocess.Popen":
        raise AssertionError(f"Unexpected runtime operation: {event}")
    if event == "open" and isinstance(args[0], (str, bytes)):
        path = Path(os.fsdecode(args[0])).resolve()
        if path.is_relative_to(root / "data") or path.name == ".env" or path.name.startswith(".env."):
            raise AssertionError(f"Unexpected private read: {path}")
        if args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT):
            raise AssertionError(f"Unexpected write: {path}")

sys.addaudithook(protect)
from evaluations.dataset_loader import load_dataset
from evaluations.validate_dataset import main
dataset = load_dataset()
assert len(dataset.select_cases()) == 43
for case in dataset.select_cases(split="all"):
    dataset.load_input(case.id)
assert main([]) == 0
assert not {
    "database", "auth_store", "settings", "graph_agent", "api.main", "apscheduler",
    "langsmith", "langchain_core", "langchain_google_genai", "google.genai", "tavily",
}.intersection(sys.modules)
"""
    result = offline_python("-c", script, str(REPO_ROOT), cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    assert "Validation passed." in result.stdout


def test_offline_tool_contract_matches_model_visible_declarations():
    signatures = {}
    required = {}
    for filename in ("tools.py", "discovery_tool.py", "web_search_tool.py"):
        source = ast.parse((REPO_ROOT / filename).read_text(encoding="utf-8"))
        for node in ast.walk(source):
            if not isinstance(node, ast.FunctionDef) or not any(
                isinstance(decorator, ast.Name) and decorator.id == "tool"
                for decorator in node.decorator_list
            ):
                continue
            args = node.args
            positional = [*args.posonlyargs, *args.args]
            visible = {
                argument.arg for argument in (*positional, *args.kwonlyargs)
                if argument.annotation is None or "InjectedToolArg" not in ast.unparse(argument.annotation)
            }
            signatures[node.name] = visible
            required[node.name] = visible & (
                {arg.arg for arg in positional[:len(positional) - len(args.defaults)]}
                | {arg.arg for arg, default in zip(args.kwonlyargs, args.kw_defaults) if default is None}
            )

    assert {tool: set(arguments) for tool, arguments in ARGUMENT_TYPES.items()} == signatures
    assert REQUIRED_ARGUMENTS == required
    agent = ast.parse((REPO_ROOT / "agent.py").read_text(encoding="utf-8"))
    allowlist = set()
    for statement in agent.body:
        if isinstance(statement, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id in {"READ_TOOLS", "WRITE_TOOLS"}
            for target in statement.targets
        ):
            allowlist.update(ast.literal_eval(statement.value))
    assert allowlist == signatures.keys()
