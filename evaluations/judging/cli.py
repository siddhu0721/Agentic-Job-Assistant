"""Use the same explicit judge configuration for evaluations and calibration."""

from .schemas import JudgeConfig


def add_judge_arguments(parser, *, default="disabled"):
    defaults = JudgeConfig()
    parser.add_argument("--judge", choices=("disabled", "scripted", "live"), default=default)
    parser.add_argument("--allow-live-judge", action="store_true")
    parser.add_argument("--judge-model", default=defaults.model)
    parser.add_argument("--judge-temperature", type=float, default=defaults.temperature)
    parser.add_argument("--judge-timeout", type=float, default=defaults.timeout_seconds)
    parser.add_argument("--judge-retries", type=int, default=defaults.retries)
    parser.add_argument("--judge-max-input-bytes", type=int, default=defaults.max_input_bytes)
    parser.add_argument("--judge-rubric-version", default=defaults.rubric_version)
    parser.add_argument("--judge-prompt-version", default=defaults.prompt_version)


def judge_config_from_args(args):
    return JudgeConfig(
        mode=args.pop("judge"), model=args.pop("judge_model"), temperature=args.pop("judge_temperature"),
        timeout_seconds=args.pop("judge_timeout"), retries=args.pop("judge_retries"),
        max_input_bytes=args.pop("judge_max_input_bytes"), rubric_version=args.pop("judge_rubric_version"),
        prompt_version=args.pop("judge_prompt_version"),
    )
