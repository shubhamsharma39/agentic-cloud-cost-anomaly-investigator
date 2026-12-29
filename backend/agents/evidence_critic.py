"""Evidence Critic: checks an explanation against the evidence before anyone sees it.

The checks are ordinary code, not another model. An explanation from Gemini that fails is sent back once
with the reasons. If it fails again, it is discarded and the rules' explanation is used.
"""

import re

from backend.agents.base import AgentResult
from backend.agents.hypotheses import kinds_that_show
from backend.agents.tools import identifiers
from backend.domain import Critique, CritiqueCheck, PaymentEvent, ReasoningSource, RootCause, RootCauseCode
from backend.services.telemetry import LLM_CALLS
from backend.text import plural
from backend.workflows.state import InvestigationContext, InvestigationState

MAX_REVISIONS = 1

IDENTIFIER = re.compile(r"\b(?:(?:TXN|PR|PG|INC|BATCH|ORPHAN)-[A-Z0-9][A-Z0-9-]*|(?:evt|imp|idem|tr)_[A-Za-z0-9_]+)\b")


async def review_root_cause(state: InvestigationState, context: InvestigationContext) -> AgentResult:
    cause, rejected = state["root_cause"], state.get("rejected_answers", 0)
    checks = examine(cause, state)
    failed = [check for check in checks if not check.passed]

    if failed and cause.source is ReasoningSource.GEMINI:
        rejected += 1
        LLM_CALLS.labels("root_cause_analysis", "rejected").inc()
        reasons = " ".join(check.detail for check in failed)
        if rejected <= MAX_REVISIONS:
            critique = Critique(approved=False, checks=checks, rejected_answers=rejected)
            return AgentResult(
                {"critique": critique, "rejected_answers": rejected}, f"Sent the explanation back. {reasons}"
            )
        cause = state["rule_cause"]
        critique = Critique(approved=True, checks=examine(cause, state), rejected_answers=rejected)
        return AgentResult(
            {"root_cause": cause, "critique": critique, "rejected_answers": rejected},
            f"Discarded Gemini's explanation and used the rules instead. {reasons}",
            cause.evidence_event_ids,
        )

    critique = Critique(approved=not failed, checks=checks, rejected_answers=rejected)
    summary = (
        f"Approved: {len(checks)} of {len(checks)} checks passed, with {plural(len(cause.evidence_event_ids), 'event')} cited."
        if not failed
        else f"Kept with a warning. {' '.join(check.detail for check in failed)}"
    )
    return AgentResult({"critique": critique}, summary, cause.evidence_event_ids)


def needs_revision(state: InvestigationState) -> bool:
    return not state["critique"].approved and state["root_cause"].source is ReasoningSource.GEMINI


def examine(cause: RootCause, state: InvestigationState) -> list[CritiqueCheck]:
    pool = {event.event_id: event for event in evidence_pool(state)}
    cited = [pool[i] for i in cause.evidence_event_ids if i in pool]
    invented = [i for i in cause.evidence_event_ids if i not in pool]
    checks = [
        _check(
            "Cited events exist", not invented and bool(cited),
            f"All {len(cited)} cited events are in the log.",
            f"{', '.join(invented[:3]) or 'No event'} {'is' if len(invented) == 1 else 'are'} not in the evidence.",
        )
    ]

    unknown = unknown_identifiers(cause.summary, state)
    checks.append(
        _check(
            "Nothing invented", not unknown,
            "Every ID in the explanation appears in the evidence.", f"The explanation mentions {', '.join(unknown)}, which the evidence does not.",
        )
    )

    kinds = kinds_that_show(cause.code)
    showing = [event for event in cited if event.event_type in kinds]
    relevant = bool(showing) or cause.code is RootCauseCode.UNKNOWN
    checks.append(
        _check(
            "Citations show this cause", relevant,
            "The cited events are the kind this cause leaves behind.", "None of the cited events show this cause.",
        )
    )

    hypothesis = next((h for h in state["hypotheses"] if h.code is cause.code), None)
    ruled_out = hypothesis is not None and hypothesis.verdict == "ruled_out"
    checks.append(
        _check(
            "Not ruled out", not ruled_out,
            "The evidence does not contradict this cause.", f"The evidence rules this cause out. {hypothesis.reason if hypothesis else ''}",
        )
    )

    # A ruled-out cause already fails above, and UNKNOWN has no scope to compare.
    wrong_scope = hypothesis is not None and not ruled_out and cause.scope != hypothesis.scope
    checks.append(
        _check(
            "Scope fits", not wrong_scope,
            "It is right about whether other payments are affected.",
            "This is a shared infrastructure problem, not one payment's."
            if cause.scope == "transaction"
            else "This problem belongs to this payment, not to shared infrastructure.",
        )
    )

    last = state["transaction"].events[-1].timestamp
    checks.append(
        _check(
            "Timing fits", not showing or min(event.timestamp for event in showing) <= last,
            "The cause came before its effect.", "Every cited event happened after the payment had already failed.",
        )
    )
    return checks


def evidence_pool(state: InvestigationState) -> list[PaymentEvent]:
    """Everything an agent may cite about this payment."""
    return [*state["transaction"].events, *state["infrastructure_events"], *state.get("found_events", [])]


def unknown_identifiers(text: str, state: InvestigationState) -> list[str]:
    """Identifiers in the text that appear nowhere in the evidence."""
    incident = state.get("incident")
    known = {state["case_id"], *state["suspected_duplicate_ids"], *([incident.incident_id] if incident else [])}
    for event in evidence_pool(state):
        known |= identifiers(event) | {event.event_id}
    return [value for value in dict.fromkeys(IDENTIFIER.findall(text)) if value not in known]


def _check(label: str, passed: bool, good: str, bad: str) -> CritiqueCheck:
    return CritiqueCheck(label=label, passed=passed, detail=good if passed else bad.strip())
