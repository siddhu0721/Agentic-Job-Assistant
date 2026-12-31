"""Run the full scripted development benchmark and enforce its offline gate."""

from .baseline import APPROVED, from_report, load_baseline
from .gate import DEFAULT_POLICY, GatePolicy, apply_policy
from .reporting import terminal_summary, write_report
from .runner import run_evaluation


def main():
    report = run_evaluation(timeout=90)
    path = write_report(report)
    print(terminal_summary(report), flush=True)
    print(f"Saved local synthetic report evaluations/results/{path.name}", flush=True)
    policy = GatePolicy.model_validate_json(DEFAULT_POLICY.read_bytes())
    baseline = load_baseline(APPROVED).snapshot if APPROVED.exists() else None
    gate = apply_policy(from_report(report), baseline, policy)
    print(gate.model_dump_json(indent=2))
    return gate.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
