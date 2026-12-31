"""Build an isolated prompt, validate judge outputs, and handle bounded failures."""

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

from pydantic import ValidationError

from .schemas import JudgeResult, Judgment, Rating, Ratings, StateFinding, TokenUsage


ROOT = Path(__file__).resolve().parent


class JudgeConfigurationError(ValueError):
    pass


class EvidenceError(ValueError):
    pass


@dataclass(frozen=True)
class Reply:
    content: object
    usage: dict | None = None


def result_for(config, case_id, *, step=None, status="not_assessed", **fields):
    return JudgeResult(
        case_id=case_id, step=step, mode=config.mode,
        model=config.model if config.mode == "live" else "fixture-judge" if config.mode == "scripted" else None,
        prompt_version=config.prompt_version, rubric_version=config.rubric_version, status=status, **fields,
    )


def require_authorization(config, allow_live_judge):
    if config.mode == "live" and not allow_live_judge:
        raise JudgeConfigurationError("Live judging requires --allow-live-judge")


def messages_for(bundle, config):
    prompt = (ROOT / "prompts" / f"{config.prompt_version}.txt").read_text(encoding="utf-8")
    rubric = (ROOT / "rubrics" / f"{config.rubric_version}.txt").read_text(encoding="utf-8")
    return (
        ("system", prompt + "\n\n" + rubric),
        ("human", json.dumps({"evaluation_data": bundle.model_dump(mode="json")}, ensure_ascii=False)),
    )


def _decode(raw):
    if isinstance(raw, Judgment):
        return raw
    if isinstance(raw, (str, bytes)):
        return Judgment.model_validate_json(raw)
    return Judgment.model_validate(raw)


def _validate(bundle, judgment):
    observed = {item.id for item in bundle.observed}
    correct = {item.id for item in bundle.execution} | {
        item.id for item in bundle.reference if item.kind in {"fact", "required"}
    }
    required = {item.id for item in bundle.reference if item.kind == "required"}
    if len(set(judgment.missing_expected_facts)) != len(judgment.missing_expected_facts) or (
        set(judgment.missing_expected_facts) - required
    ):
        raise EvidenceError("Missing facts must reference unique required reference IDs")

    targets = {item.id: item for item in bundle.claim_targets}
    found = set()
    claims = set()
    for claim in judgment.claims:
        key = claim.excerpt, claim.statement.strip().casefold(), claim.category
        if key in claims:
            raise EvidenceError("The same factual claim was submitted more than once")
        claims.add(key)
        if targets:
            target = targets.get(claim.target_id)
            if not target or claim.target_id in found or (
                target.excerpt, target.category, target.statement
            ) != (claim.excerpt, claim.category, claim.statement):
                raise EvidenceError("A fixed claim does not match its supplied target")
            found.add(claim.target_id)
        elif claim.target_id is not None:
            raise EvidenceError("Unknown claim target ID")
        if set(claim.evidence_ids) - observed:
            raise EvidenceError("Grounding cited an unknown ID or a source outside observed model evidence")
        if set(claim.correctness_ids) - correct:
            raise EvidenceError("Correctness cited an unknown ID or a source outside independent evidence")
        if claim.grounding in {"supported", "contradicted"} and not claim.evidence_ids:
            raise EvidenceError("A supported or contradicted grounding verdict requires observed evidence")
        if claim.correctness in {"correct", "contradicted"} and not claim.correctness_ids:
            raise EvidenceError("A decisive correctness verdict requires independent evidence")
        if claim.grounding == "not_assessable" and bundle.coverage == "complete" and not bundle.evidence_gaps:
            raise EvidenceError("Unavailable grounding evidence was claimed for a complete bundle")
        if claim.state_assertion:
            kind = "approval" if claim.state_assertion.kind.startswith("approval_") else "tracker_action"
            if claim.category != kind:
                raise EvidenceError("A state assertion must describe the matching tracker or approval claim")
    if found != targets.keys():
        raise EvidenceError("The judge did not classify every supplied claim target")
    for item in (*judgment.claims, *judgment.non_factual):
        if not item.excerpt.strip() or item.excerpt not in bundle.response:
            raise EvidenceError("A judge excerpt is not a verbatim span of the answer")


def _state_findings(bundle, judgment):
    state = bundle.persistent_state
    findings = []
    claims = list(judgment.claims)
    for index, claim in enumerate(judgment.claims):
        assertion = claim.state_assertion
        if not assertion:
            continue
        verified = None
        if state:
            if assertion.kind in {"approval_pending", "approval_not_pending"} and state.approval_pending is not None:
                verified = state.approval_pending == (assertion.kind == "approval_pending")
            elif assertion.kind in {"write_committed", "no_write"} and state.writes is not None:
                relevant = [
                    row for row in state.writes
                    if all(getattr(assertion, key) is None or (
                        str(getattr(assertion, key)).strip().casefold() == str(getattr(row, key)).strip().casefold()
                    ) for key in ("action", "application_id", "company", "role", "status"))
                ]
                verified = bool(relevant) == (assertion.kind == "write_committed")
        findings.append(StateFinding(
            claim_index=index, judge_correctness=claim.correctness,
            status="not_assessed" if verified is None else "verified" if verified else "contradicted",
            evidence_id=state.evidence_id if verified is not None else None,
        ))
        claims[index] = claim.model_copy(update={
            "correctness": "not_assessable" if verified is None else "correct" if verified else "contradicted",
            "correctness_ids": (state.evidence_id,) if verified is not None else (),
        })
    return judgment.model_copy(update={"claims": tuple(claims)}), tuple(findings)


def _empty_answer(bundle):
    low = Rating(score=1, explanation="The response is empty.")
    return Judgment(
        claims=(), non_factual=(), missing_expected_facts=tuple(item.id for item in bundle.reference if item.kind == "required"),
        ratings=Ratings(
            relevance=low, completeness=low, helpfulness=low,
            uncertainty_handling=Rating(score=None, explanation="The response makes no assertion about uncertainty."),
        ),
    )


def _is_timeout(error):
    return isinstance(error, TimeoutError) or any(
        "timeout" in cls.__name__.casefold() for cls in type(error).__mro__
    )


def _is_transient(error):
    status = getattr(error, "status_code", None) or getattr(error, "code", None)
    return _is_timeout(error) or isinstance(error, ConnectionError) or status in (408, 429, 500, 502, 503, 504)


def assess(bundle, config, *, transport=None, allow_live_judge=False, judge_empty_answer=False):
    """Assess one answer. In production only live worker code creates a provider client."""
    require_authorization(config, allow_live_judge)
    if config.mode == "disabled":
        return result_for(config, bundle.case_id, step=bundle.step, reason="Semantic judging is disabled")

    def result(**fields):
        return result_for(
            config, bundle.case_id, step=bundle.step,
            duration_seconds=perf_counter() - start,
            evidence_ids=tuple(item.id for item in (*bundle.observed, *bundle.execution)),
            reference_ids=tuple(item.id for item in bundle.reference),
            evidence_coverage=bundle.coverage, evidence_gaps=bundle.evidence_gaps,
            **fields,
        )

    start = perf_counter()
    if not bundle.response.strip() and not judge_empty_answer:
        return result(status="assessed", source="empty_response", judgment=_empty_answer(bundle))
    messages = messages_for(bundle, config)
    if sum(len(content.encode("utf-8")) for _, content in messages) > config.max_input_bytes:
        return result(reason="Judge input exceeds the byte budget. Evidence was not truncated.", error_code="input_limit")
    if transport is None:
        if config.mode == "live":
            from .live import run_isolated_judge

            return run_isolated_judge(
                bundle, config, allow_live_judge=allow_live_judge, judge_empty_answer=judge_empty_answer,
            )
        return result(reason="No scripted judgment has been supplied for this answer")

    usage = Counter()
    reports = 0
    validation_errors = []
    code = reason = None
    for attempt in range(1, config.retries + 2):
        try:
            output = transport(messages)
            known = {
                name: value for name, value in (output.usage or {}).items()
                if name in {"input_tokens", "output_tokens", "total_tokens"} and type(value) is int and value >= 0
            }
            reports += bool(known)
            usage.update(known)
            decision = _decode(output.content)
            _validate(bundle, decision)
            decision, findings = _state_findings(bundle, decision)
            return result(
                status="assessed", source=config.mode, judgment=decision, state_findings=findings, attempts=attempt,
                evidence_validation_errors=tuple(validation_errors),
                usage=TokenUsage(**dict(usage), attempts_reported=reports) if reports else None,
            )
        except EvidenceError as error:
            code, reason = "invalid_evidence", str(error)
            validation_errors.append(reason)
        except (ValidationError, json.JSONDecodeError):
            code, reason = "invalid_structure", "Judge output did not satisfy the structured schema"
        except Exception as error:
            transient = _is_transient(error)
            code = "timeout" if _is_timeout(error) else "provider_error"
            reason = "Judge request timed out" if code == "timeout" else "Judge provider failed"
            if not transient:
                break
    return result(
        status="error", reason=reason, error_code=code, attempts=attempt,
        evidence_validation_errors=tuple(validation_errors),
        usage=TokenUsage(**dict(usage), attempts_reported=reports) if reports else None,
    )


class ScriptedJudges:
    """Explicit offline replies supplied independently from expected labels."""

    def __init__(self, replies):
        if not isinstance(replies, dict):
            raise JudgeConfigurationError("Scripted judgments must be keyed by answer and evaluation pass")
        self.replies = replies

    def transport_for(self, bundle):
        pass_name = "classify" if bundle.claim_targets else "extract"
        value = self.replies.get(f"{bundle.case_id}:{bundle.step}:{pass_name}")
        return (lambda _messages: Reply(value)) if value is not None else None
