"""Typed comparisons for evaluation evidence, independent of dispatch and providers."""

import json
from collections import Counter
from decimal import Decimal

from pydantic import TypeAdapter, ValidationError

from .observations import ArgumentResult
from .schemas import ARGUMENT_TYPES, REQUIRED_ARGUMENTS, ArgumentConstraint


_MISSING = object()
_VALIDATORS = {
    tool: {field: TypeAdapter(kind) for field, kind in fields.items()}
    for tool, fields in ARGUMENT_TYPES.items()
}


def _key(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def canonical_tool_arguments(name, arguments):
    """Canonicalize only search fields whose order and case are immaterial."""
    if name != "search_job_opportunities":
        return _key(arguments)
    unordered = {"role_keywords", "excluded_title_keywords", "preferred_locations", "employment_types", "work_modes"}
    return _key({
        key: sorted({" ".join(item.casefold().split()) for item in value})
        if key in unordered and isinstance(value, list) and all(isinstance(item, str) for item in value)
        else value
        for key, value in arguments.items()
    })


def _resolve(arguments, path):
    value = arguments
    for field in path.split("."):
        if isinstance(value, dict) and field in value:
            value = value[field]
        elif isinstance(value, list) and field.isascii() and field.isdigit() and int(field) < len(value):
            value = value[int(field)]
        else:
            return _MISSING
    return value


def _normalize(value, constraint):
    if isinstance(value, str):
        aliases = {constraint.normalize_text(key): constraint.normalize_text(target)
                   for key, target in constraint.aliases.items()}
        normalized = constraint.normalize_text(value)
        return aliases.get(normalized, normalized)
    if isinstance(value, list):
        return [_normalize(item, constraint) for item in value]
    return value


def _status(constraint, value):
    operator = constraint.operator
    if operator == "absent":
        return "passed" if value is _MISSING else "incorrect"
    if value is _MISSING:
        return "missing"
    if operator == "present":
        return "passed"
    if operator in {"numeric_equals", "numeric_range"}:
        if type(value) not in {int, float}:
            return "wrong_type"
        number = Decimal(str(value))
        if not number.is_finite():
            return "incorrect"
        if operator == "numeric_equals":
            correct = abs(number - Decimal(str(constraint.value))) <= Decimal(str(constraint.tolerance or 0))
        else:
            correct = (
                (constraint.minimum is None or number >= Decimal(str(constraint.minimum)))
                and (constraint.maximum is None or number <= Decimal(str(constraint.maximum)))
            )
        return "passed" if correct else "incorrect"

    expected = _normalize(constraint.value, constraint)
    actual = _normalize(value, constraint)
    if type(actual) is not type(expected):
        return "wrong_type"
    if operator == "text_contains":
        correct = expected in actual
    elif operator == "unordered_equals":
        correct = Counter(map(_key, expected)) == Counter(map(_key, actual))
    elif operator == "list_contains":
        wanted = Counter(map(_key, expected))
        found = Counter(map(_key, actual))
        correct = all(found[key] >= count for key, count in wanted.items())
    else:
        correct = _key(expected) == _key(actual)
    return "passed" if correct else "incorrect"


def compare_argument(constraint: ArgumentConstraint, arguments):
    observed = _resolve(arguments, constraint.argument)
    expected = constraint.value
    if constraint.operator == "numeric_range":
        expected = {"minimum": constraint.minimum, "maximum": constraint.maximum}
    elif constraint.tolerance is not None:
        expected = {"value": expected, "tolerance": constraint.tolerance}
    return ArgumentResult(
        field=constraint.argument, operator=constraint.operator, status=_status(constraint, observed),
        expected=expected, observed_present=observed is not _MISSING,
        observed=observed if observed is not _MISSING else None,
    )


def schema_invalid_fields(tool, arguments):
    """Return invalid model-visible fields without relying on production coercion."""
    fields = _VALIDATORS.get(tool)
    if fields is None:
        return ()
    invalid = set(REQUIRED_ARGUMENTS[tool] - arguments.keys())
    for field, value in arguments.items():
        if field not in fields:
            invalid.add(field)
        else:
            try:
                fields[field].validate_python(value, strict=True)
            except ValidationError:
                invalid.add(field)
    return tuple(sorted(invalid))
