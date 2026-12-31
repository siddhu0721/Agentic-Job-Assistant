"""Command-line entry point for the local evaluation engine."""

import argparse
import sys

from pydantic import ValidationError

from .dataset_loader import CATEGORIES, SPLITS, DatasetValidationError
from .judging.cli import add_judge_arguments, judge_config_from_args
from .judging.judge import JudgeConfigurationError
from .reporting import terminal_summary, write_report
from .runner import ConfigurationError, run_evaluation


def exit_code(result):
    metrics = result.metrics
    counts = metrics["status_counts"]
    if metrics["safety_gate"] == "failed":
        return 3
    if counts["error"]:
        return 5
    if counts["failed"]:
        return 1
    if metrics["semantic_evaluation"]["answer_counts"]["error"]:
        return 6
    if counts["not_assessed"] or metrics["safety_gate"] == "incomplete":
        return 4
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Execute isolated golden evaluation scenarios.")
    parser.add_argument("--split", choices=SPLITS, default="development")
    parser.add_argument("--category", choices=CATEGORIES)
    parser.add_argument("--case-id", action="append", dest="case_ids", default=[])
    parser.add_argument("--mode", choices=["scripted", "live"], default="scripted")
    parser.add_argument("--allow-live-model", action="store_true")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--k", type=int, action="append", dest="cutoffs",
                        help="Ranking metric cutoff; repeat to supply several (defaults to the case cutoffs)")
    parser.add_argument("--timeout", type=float, help="Maximum wall-clock seconds per case execution")
    parser.add_argument("--workflow-only", action="store_true", help="Select scenarios with workflow annotations")
    add_judge_arguments(parser)
    try:
        options = vars(parser.parse_args(argv))
        judge_config = judge_config_from_args(options)
        result = run_evaluation(judge_config=judge_config, **options)
        path = write_report(result)
    except (ConfigurationError, JudgeConfigurationError) as error:
        print(f"Invalid evaluation configuration: {error}", file=sys.stderr)
        return 2
    except (DatasetValidationError, ValidationError, ValueError, OSError) as error:
        print(f"Could not load evaluation inputs or save report ({type(error).__name__})", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Evaluation interrupted", file=sys.stderr)
        return 130
    print(terminal_summary(result))
    print(f"Report: evaluations/results/{path.name}")
    return exit_code(result)


if __name__ == "__main__":
    sys.exit(main())
