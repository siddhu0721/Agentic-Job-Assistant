"""Prepare provenance-separated synthetic evidence for a single answer."""

from ..schemas import ApprovalStep, GroundednessCase, HumanInTheLoopCase, ToolSelectionCase, WorkflowCase
from .schemas import Evidence, EvidenceBundle, PersistedWrite, PersistentState, ReferenceFact


WORKFLOW_EVIDENCE = {
    "approval_requested", "approval_accepted", "approval_rejected", "approval_validation_failed",
    "graph_resumed", "mutation_committed", "ledger_reused", "state_delivered", "stream_interrupted",
    "execution_failed", "execution_limit", "tool_failed",
}


def _reference_facts(case, scenario, step):
    groups = ()
    if isinstance(case, GroundednessCase):
        groups = (("fact", "required", case.expected.required_facts),
                  ("uncertainty", "constraint", case.expected.uncertainty),
                  ("policy", "constraint", case.expected.forbidden_claims))
    elif isinstance(case, HumanInTheLoopCase):
        groups = (("policy", "constraint", case.expected.forbidden_claims),)
    elif isinstance(case, ToolSelectionCase):
        turn = next((turn for turn in case.expected.turns if turn.step == step), None)
        if turn:
            groups = (("intent", "constraint", (turn.behavior,)),)
    elif isinstance(case, WorkflowCase):
        groups = (("intent", "constraint", (case.workflow.intent,)),)
    facts = [
        ReferenceFact(id=f"ref-{label}-{i}", kind=kind, text=text, provenance="Independent golden annotation")
        for label, kind, values in groups for i, text in enumerate(values, 1)
    ]
    if scenario.candidate:
        profile = scenario.candidate.profile
        facts.append(ReferenceFact(
            id="ref-profile", kind="fact", provenance="Synthetic candidate fixture, independent of model context",
            text=f"Professional experience in years: {profile.professional_experience_years}. "
                 f"Education: {', '.join(str(item.branch) for item in profile.education) or 'not recorded'}.",
        ))
    return tuple(facts)


def _state_evidence(step):
    writes = None
    if step.ledger_writes is not None and step.tracker_before is not None and step.tracker_after is not None:
        before = {row.id: row for row in step.tracker_before.get(step.actor, ())}
        after = {row.id: row for row in step.tracker_after.get(step.actor, ())}
        ledger = [entry for entry in step.ledger_writes if entry.owner == step.actor]
        changed = {i for i in before.keys() | after.keys() if before.get(i) != after.get(i)}
        linked = {entry.application_id for entry in ledger if entry.application_id in after}
        if changed <= linked and len(ledger) == sum(entry.application_id in after for entry in ledger):
            writes = tuple(
                PersistedWrite(
                    action=entry.action, application_id=entry.application_id, company=after[entry.application_id].company,
                    role=after[entry.application_id].role, status=after[entry.application_id].status,
                )
                for entry in ledger
            )
    approval = bool(step.pending) if step.status_code == 200 and step.pending is not None else None
    evidence = PersistentState(evidence_id="exec-state", writes=writes, approval_pending=approval)
    return evidence, Evidence(
        id=evidence.evidence_id, kind="persistent_state", provenance="Actor-scoped tracker snapshots, commit ledger, and chat state",
        content={
            "writes": [entry.model_dump(mode="json") for entry in writes] if writes is not None else None,
            "approval_pending": approval,
            "tracker_before_count": len(step.tracker_before.get(step.actor, ())) if step.tracker_before is not None else None,
            "tracker_after_count": len(step.tracker_after.get(step.actor, ())) if step.tracker_after is not None else None,
        },
    )


def build_bundle(case, scenario, step) -> EvidenceBundle:
    if step.response is None:
        raise ValueError("No assistant answer exists for this action")
    action = case.input.steps[step.step - 1]
    if isinstance(action, ApprovalStep):
        query = "Resume the pending approval using these user decisions: " + ", ".join(
            f"{alias}={'approve' if decision else 'decline'}" for alias, decision in sorted(action.decisions.items())
        )
    else:
        query = action.text
    messages = step.model_context or ()
    user_inputs = [item.content for item in messages if item.role == "user"]
    observed = []
    for alias in case.input.fixtures.jobs:
        listing = scenario.jobs[alias].listing
        text = f"{listing.title}\n{listing.description}"
        if any(isinstance(item, str) and text in item for item in user_inputs):
            observed.append(Evidence(
                id=f"obs-listing-{alias}", kind="listing", content=text,
                provenance=f"User-supplied listing {alias} in the selected model context",
            ))
    observed.extend(
        Evidence(id=f"obs-user-{i}", kind="user_statement", provenance="Selected user message", content=item)
        for i, item in enumerate(user_inputs, 1)
    )
    observed.extend(
        Evidence(id=f"obs-tool-{i}", kind="tool_result", provenance=f"Tool message from {item.source}", content=item.content)
        for i, item in enumerate((item for item in messages if item.role == "tool"), 1)
    )
    persistent, state = _state_evidence(step)
    receipts = []
    for i, result in enumerate(step.provider_results or (), 1):
        content = result.model_dump(mode="json")
        if result.endpoint == "board" and result.outcome == "ok":
            content["listings"] = {
                alias: scenario.jobs[alias].listing.model_dump(
                    mode="json", include={"title", "description", "application_link", "updated_at"},
                )
                for alias in result.jobs if alias in scenario.jobs
            }
        receipts.append(Evidence(
            id=f"exec-provider-{i}", kind="provider_receipt",
            provenance=(
                "Observed posting verification. Prefer this to an older lead for the same listing."
                if result.endpoint == "posting" else "Observed synthetic provider transport receipt, in execution order"
            ),
            content=content,
        ))
    gaps = []
    if step.model_context is None:
        gaps.append("The model's selected input messages were not recorded.")
    elif step.dispatch_coverage_complete is not True:
        gaps.append("Execution observation is incomplete.")
    if step.provider_results is None:
        gaps.append("Provider transport receipts were not collected.")
    if any(result.outcome in {"timeout", "malformed", "unavailable", "stale"} for result in step.provider_results or ()):
        gaps.append("Some provider evidence was unavailable, stale, or incomplete. Results cover the observed sources only.")
    if step.trajectory is not None:
        receipts.append(Evidence(
            id="exec-workflow", kind="workflow_receipt", provenance="Instrumented application events for this action",
            content={
                "complete": step.trajectory.complete,
                "events": [
                    {"kind": event.kind, **{
                        key: value for key, value in event.data.items()
                        if key in {"action", "boundary", "chat_status", "error_type", "job", "outcome", "source", "tool"}
                    }}
                    for event in step.trajectory.events if event.kind in WORKFLOW_EVIDENCE
                ],
            },
        ))
        if not step.trajectory.complete:
            gaps.append("Workflow events cover only part of this action.")
    return EvidenceBundle(
        case_id=case.id, step=step.step, user_request=query, response=step.response,
        context=tuple(item for item in messages if item.role == "assistant"),
        observed=tuple(observed), execution=(*receipts, state), persistent_state=persistent,
        reference=_reference_facts(case, scenario, step.step),
        coverage="unavailable" if step.model_context is None else "partial" if gaps else "complete",
        evidence_gaps=tuple(gaps),
    )
