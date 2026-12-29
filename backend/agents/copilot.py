"""Copilot: answers an operator's questions about the live data, with a source for every claim.

With Gemini, the model picks read-only lookups and writes the answer. The answer is discarded if it names
anything the lookups did not return. Without Gemini, or when its answer is discarded, rules answer the
common questions from the same lookups. Either way the safety verdicts shown beside an answer come from
the engine, never from the text.
"""

import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.agents.base import evidence_for_model
from backend.agents.evidence_critic import IDENTIFIER
from backend.agents.tools import Tool, identifiers
from backend.domain import Case, CaseStatus, Incident, ReasoningSource, RecoveryAction, RootCauseCode, ToolCall
from backend.safety.policy import RecoveryPolicy
from backend.services.llm import LLMError, Reasoner
from backend.services.repository import CaseFilter, Order, Repository
from backend.services.telemetry import LLM_CALLS, TOOL_CALLS
from backend.text import action_words, money, plural, totals, words

logger = logging.getLogger(__name__)

MAX_LOOKUPS = 6
_SHOWN = 8

_TASK = (
    "Answer the operator's `question` about payments using your tools. Look things up before answering, and name the "
    "payments, incidents or events you rely on by ID. Answer in at most five short sentences, or a short list. If the "
    "tools do not settle the question, say what is missing. If you are asked to retry, refund or post something, say "
    "that this platform cannot move money, and give the safety verdict instead."
)


class Turn(BaseModel):
    role: Literal["operator", "copilot"]
    text: str = Field(max_length=4000)


class Citation(BaseModel):
    kind: Literal["payment", "incident", "batch"]
    id: str
    #: The safety engine's decision for a payment, or a short description of anything else.
    label: str
    actions: list[RecoveryAction] = []


class CopilotAnswer(BaseModel):
    answer: str
    citations: list[Citation]
    lookups: list[ToolCall]
    source: ReasoningSource
    note: str | None = None
    suggestions: list[str] = []


@dataclass(frozen=True)
class _Found:
    text: str
    data: object = None
    cites: list[Citation] = field(default_factory=list)
    #: Identifiers an answer may mention because this lookup returned them.
    names: set[str] = field(default_factory=set)


class _Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FindPayments(_Arguments):
    action: RecoveryAction | None = Field(default=None, description="Only payments with this safety verdict")
    status: CaseStatus | None = None
    cause: RootCauseCode | None = None
    incident_id: str | None = Field(default=None, max_length=64)
    batch_id: str | None = Field(default=None, max_length=64)
    needs_attention: bool | None = None
    order: Order = "priority"


class ById(_Arguments):
    id: str = Field(max_length=128)


class Nothing(_Arguments):
    pass


class CopilotTools:
    """Read-only lookups over the live data."""

    def __init__(self, repository: Repository, policy: RecoveryPolicy) -> None:
        self._repository, self._policy = repository, policy
        self.calls: list[ToolCall] = []
        self.cites: dict[str, Citation] = {}
        self.names: set[str] = set()
        self.tools: dict[str, Tool] = {
            tool.name: tool
            for tool in (
                Tool("summarise", "Totals for the whole dataset: payments, exceptions, verdicts and incidents.", Nothing, self.summarise),
                Tool("find_payments", "List payments that match every filter given, most urgent first.", FindPayments, self.find_payments),
                Tool("read_payment", "One payment in full: state of every system, cause, safety checks and events.", ById, self.read_payment),
                Tool("read_incident", "One infrastructure incident and what it affected.", ById, self.read_incident),
                Tool("trace_identifier", "Find which payment a trace ID, idempotency key or processor reference belongs to.", ById, self.trace_identifier),
                Tool("read_policy", "The recovery policy that the safety engine enforces.", Nothing, self.read_policy),
            )
        }

    async def call(self, name: str, arguments: dict | None = None, *, by: ReasoningSource = ReasoningSource.RULES) -> _Found:
        tool = self.tools.get(name)
        if tool is None:
            return _Found(f"There is no tool called {name}.")
        try:
            values = tool.arguments.model_validate(arguments or {}).model_dump(exclude_none=True)
        except ValidationError as error:
            return _Found(f"Those arguments are not valid: {error.errors(include_url=False)[0]['msg']}.")
        run: Callable[..., Awaitable[_Found]] = tool.run
        found = await run(**values)
        TOOL_CALLS.labels(name, by).inc()
        self.calls.append(
            ToolCall(tool=name, arguments={k: str(v) for k, v in values.items()}, finding=found.text, requested_by=by)
        )
        self.cites |= {cite.id: cite for cite in found.cites}
        self.names |= found.names | {cite.id for cite in found.cites}
        return found

    async def call_for_model(self, name: str, arguments: dict) -> dict:
        found = await self.call(name, arguments, by=ReasoningSource.GEMINI)
        return {"finding": found.text, "data": found.data}

    # --- Lookups -----------------------------------------------------------------------------

    async def summarise(self) -> _Found:
        rows = await self._repository.case_facts()
        attention = [row for row in rows if row.needs_attention]
        amounts: dict[str, int] = {}
        verdicts: dict[str, int] = {}
        for row in attention:
            verdicts[row.actions.strip(",")] = verdicts.get(row.actions.strip(","), 0) + 1
            if row.currency and row.amount_minor:
                amounts[row.currency] = amounts.get(row.currency, 0) + row.amount_minor
        incidents = await self._repository.list_incidents()
        shared = sum(row.incident_id is not None for row in attention)
        high = sum(row.priority == "high" for row in attention)
        split = ", ".join(
            f"{count} to {action_words(actions.split(','))}" for actions, count in sorted(verdicts.items(), key=lambda v: -v[1])
        )
        text = (
            f"{len(attention)} of {len(rows)} payments need attention, worth {totals(amounts)}. {high} are high priority. "
            f"{shared} belong to {plural(len(incidents), 'infrastructure incident')} and {len(attention) - shared} failed on their own."
            + (f" Verdicts: {split}." if split else "")
        )
        return _Found(text, {"verdicts": verdicts}, [_cite_incident(incident) for incident in incidents])

    async def find_payments(self, **filters) -> _Found:
        order: Order = filters.pop("order", "priority")
        cases, total = await self._repository.list_cases(CaseFilter(**filters), limit=_SHOWN, offset=0, order=order)
        shown = f" The {'most urgent' if order == 'priority' else 'first'} {len(cases)} are listed." if total > len(cases) else ""
        return _Found(
            f"{plural(total, 'payment')} matched.{shown}" if total else "No payment matches that.",
            [_brief(case) for case in cases],
            [_cite_payment(case) for case in cases],
        )

    async def read_payment(self, id: str) -> _Found:
        case = await self._repository.get_case(id)
        if case is None:
            return _Found(f"There is no payment {id}.")
        events = await self._repository.events_by_id(case.event_ids)
        names = {name for event in events for name in identifiers(event) | {event.event_id}} | set(case.suspected_duplicate_ids)
        if case.incident_id:
            names.add(case.incident_id)
        return _Found(
            f"{id} {_STATUS_WORDS[case.status]}. The verdict is: {action_words(case.verdict.actions)}. {case.verdict.reason}",
            {**_brief(case), "checks": [c.model_dump(include={"label", "passed", "detail"}) for c in case.verdict.checks],
             "discrepancies": [d.detail for d in case.reconciliation.discrepancies], "events": evidence_for_model(events)},
            [_cite_payment(case)],
            names,
        )

    async def read_incident(self, id: str) -> _Found:
        incident = await self._repository.get_incident(id)
        if incident is None:
            return _Found(f"There is no incident {id}.")
        return _Found(_describe(incident), incident.model_dump(mode="json", exclude={"case_ids"}), [_cite_incident(incident)], {incident.resource})

    async def trace_identifier(self, id: str) -> _Found:
        events = await self._repository.events_with_identifier(id)
        if not events:
            return _Found(f"Nothing in the log carries {id}.")
        event_ids = {event.event_id for event in events}
        cases, _ = await self._repository.list_cases(CaseFilter(query=id), limit=_SHOWN, offset=0)
        if not cases:
            candidates = {event.transaction_id for event in events if event.transaction_id}
            cases = [case for name in sorted(candidates)[:_SHOWN] if (case := await self._repository.get_case(name))]
        cases = [case for case in cases if event_ids & set(case.event_ids)] or cases
        owner = f" It belongs to {', '.join(case.case_id for case in cases[:3])}." if cases else ""
        return _Found(f"{plural(len(events), 'event')} carry {id}.{owner}", evidence_for_model(events[:20]), [_cite_payment(c) for c in cases[:3]], {id})

    async def read_policy(self) -> _Found:
        policy = self._policy
        ceilings = ", ".join(money(amount, currency) for currency, amount in policy.retry_amount_ceiling_minor.items())
        return _Found(
            f"Policy {policy.version} allows at most {policy.max_attempts} attempts, up to {ceilings}, and only after: "
            f"{', '.join(words(code) for code in sorted(policy.retryable_reason_codes))}. A payment is retried only if "
            "all seven safety checks pass.",
            policy.model_dump(mode="json"),
        )


async def ask(
    question: str, history: list[Turn], repository: Repository, policy: RecoveryPolicy, reasoner: Reasoner | None
) -> CopilotAnswer:
    note = None
    if reasoner:
        tools = CopilotTools(repository, policy)
        try:
            answer = await _ask_model(question, history, tools, reasoner)
            LLM_CALLS.labels("copilot", "used").inc()
            return _reply(question, answer, tools, ReasoningSource.GEMINI)
        except LLMError as error:
            LLM_CALLS.labels("copilot", "failed").inc()
            logger.warning("Copilot fell back to rules: %s", error)
            note = f"Answered by rules, because Gemini could not be used: {error}."
    tools = CopilotTools(repository, policy)
    return _reply(question, await _answer_by_rules(question, history, tools), tools, ReasoningSource.RULES, note)


async def _ask_model(question: str, history: list[Turn], tools: CopilotTools, reasoner: Reasoner) -> str:
    summary = await tools.call("summarise")
    evidence = {
        "question": question,
        "conversation": [turn.model_dump() for turn in history[-6:]],
        "summary": summary.text,
    }
    answer = (await reasoner.use_tools(_TASK, evidence, list(tools.tools.values()), tools.call_for_model, max_calls=MAX_LOOKUPS)).strip()
    if not answer:
        raise LLMError("it gave an empty answer")
    # An ID may appear only if a lookup returned it or the operator typed it.
    allowed = tools.names | _ids_in(question) | {name for turn in history if turn.role == "operator" for name in _ids_in(turn.text)}
    if invented := [name for name in IDENTIFIER.findall(answer) if name not in allowed]:
        raise LLMError(f"it mentioned {', '.join(sorted(set(invented))[:3])}, which no lookup returned")
    return answer


def _reply(question: str, answer: str, tools: CopilotTools, source: ReasoningSource, note: str | None = None) -> CopilotAnswer:
    named = [cite for cite in tools.cites.values() if cite.id in answer]
    return CopilotAnswer(
        answer=answer,
        citations=(named or list(tools.cites.values()))[:_SHOWN],
        lookups=tools.calls,
        source=source,
        note=note,
        suggestions=_suggest(question, named),
    )


# --- Answers by rule --------------------------------------------------------------------------------

_STATUS_WORDS = {
    CaseStatus.COMPLETED: "is complete",
    CaseStatus.IN_FLIGHT: "is still in progress",
    CaseStatus.DECLINED: "was declined",
    CaseStatus.FAILED: "failed before any charge",
    CaseStatus.UNCERTAIN: "has an unknown outcome",
    CaseStatus.INCONSISTENT: "has records that disagree",
    CaseStatus.DUPLICATE: "was charged more than once",
    CaseStatus.CONFLICTING: "has conflicting answers from the processor",
}
_MOVES_MONEY = re.compile(r"^\W*(please\s+|can you\s+|could you\s+|go\s+)*(retry|refund|reverse|resend|post|charge|cancel|pay)\b", re.I)
_REFERS_BACK = re.compile(r"\b(it|its|this|that|why)\b", re.I)
_HELP = (
    "I can't answer that from the payment logs. Ask me about a payment by its ID, what to look at first, what is safe "
    "to retry, incidents, duplicates, or the recovery policy."
)

#: Checked in order. The first pattern that matches the question decides which lookup answers it.
_TOPICS: tuple[tuple[str, str, dict], ...] = (
    (r"\bpolic(y|ies)\b|\brules?\b|\blimits?\b", "read_policy", {}),
    (r"\bduplicat|\btwice\b|\bdouble\b", "find_payments", {"status": "DUPLICATE"}),
    (r"\bconflict|\bcontradict", "find_payments", {"status": "CONFLICTING"}),
    (r"\bescalat", "find_payments", {"action": "ESCALATE"}),
    (r"\bhold|\bheld\b|\bunknown\b|\bverif|\buncertain", "find_payments", {"action": "HOLD_FOR_VERIFICATION"}),
    (r"\bsettle", "find_payments", {"cause": "SETTLEMENT_DELAY"}),
    (r"\breconcil|\bmismatch|\bledger\b", "find_payments", {"action": "RECONCILE"}),
    (r"\bretr(y|ied|ies|ying)\b|\bsafe\b", "find_payments", {"action": "RETRY"}),
    (r"\bdeclin", "find_payments", {"status": "DECLINED", "order": "newest"}),
    (r"\bfirst\b|\burgent|\bpriorit|\bnext\b|\bimportant|\bworst\b|\bstart\b", "find_payments", {"needs_attention": True}),
    (r"\bbiggest\b|\blargest\b|\bhighest\b|\bmost money\b", "find_payments", {"needs_attention": True, "order": "amount"}),
)


async def _answer_by_rules(question: str, history: list[Turn], tools: CopilotTools) -> str:
    named = _ids_in(question)
    if not named and _REFERS_BACK.search(question) and len(question.split()) <= 12:
        # "Why?" and "Can I retry it?" are about whatever was named last.
        recent = [name for turn in reversed(history) for name in IDENTIFIER.findall(turn.text)]
        named = set(recent[:1])
    warning = "I can't move money, so I haven't done anything. " if _MOVES_MONEY.match(question) else ""
    if named:
        return warning + " ".join([await _about(name, question, tools) for name in sorted(named)[:3]])

    if re.search(r"\bincident|\boutage|\bdown\b|\binfrastructure\b|\bdatabase\b|\bgateway\b", question, re.I):
        found = await tools.call("summarise")
        lines = [(await tools.call("read_incident", {"id": cite.id})).text for cite in found.cites[:4]]
        return "\n".join(f"- {line}" for line in lines) if lines else "No infrastructure incident was found."
    for pattern, tool, arguments in _TOPICS:
        if re.search(pattern, question, re.I):
            found = await tools.call(tool, arguments)
            listed = [f"- {item['payment']}, {item['amount']}: {item['why']}" for item in found.data[:5]] if isinstance(found.data, list) else []
            return warning + "\n".join([found.text.replace(f"first {_SHOWN}", "first 5").replace(f"urgent {_SHOWN}", "urgent 5"), *listed])
    if re.search(r"\bhow many\b|\bsummar|\boverview\b|\bstatus\b|\bhappen|\btoday\b|\bgoing on\b|\battention\b|\bfail", question, re.I):
        return (await tools.call("summarise")).text
    return _HELP


async def _about(name: str, question: str, tools: CopilotTools) -> str:
    if name.startswith("INC-"):
        return (await tools.call("read_incident", {"id": name})).text
    if name.startswith("BATCH-"):
        found = await tools.call("find_payments", {"batch_id": name, "needs_attention": True})
        return f"In {name}, {found.text[0].lower()}{found.text[1:]}" if found.data else f"Nothing in {name} needs attention."
    found = await tools.call("read_payment", {"id": name})
    if not found.cites:
        traced = await tools.call("trace_identifier", {"id": name})
        return traced.text if traced.cites or traced.data else found.text
    details, text = found.data, found.text
    if re.search(r"\bretr(y|ied|ying)\b", question, re.I):
        allowed = found.cites[0].actions == [RecoveryAction.RETRY]
        failed = [check["detail"] for check in details["checks"] if not check["passed"]]
        return f"Yes, {name} can be retried. {details['why']}" if allowed else f"No, do not retry {name}. {details['why']} {' '.join(failed[:2])}"
    if details["cause"] != "no failure":
        text += f" Likely cause: {details['cause']}."
    return text


def _suggest(question: str, named: list[Citation]) -> list[str]:
    """The next questions worth asking, without the one just asked."""
    payment = next((cite for cite in named if cite.kind == "payment"), None)
    ideas = [f"Can I retry {payment.id}?"] if payment else []
    ideas += ["What should I look at first?", "What is safe to retry?", "Which payments were charged twice?", "Which incidents are open?"]
    return [idea for idea in ideas if idea.lower() != question.strip().lower()][:3]


def _ids_in(text: str) -> set[str]:
    """IDs the operator typed, forgiving lower case for the ones that are always upper case."""
    upper = re.sub(r"\b(txn|pr|pg|inc|batch|orphan)-[a-z0-9-]+", lambda match: match.group().upper(), text, flags=re.I)
    return set(IDENTIFIER.findall(upper))


def _brief(case: Case) -> dict:
    snapshot = case.snapshot
    known = snapshot.amount_minor is not None and snapshot.currency
    return {
        "payment": case.case_id,
        "amount": money(snapshot.amount_minor, snapshot.currency) if known else "amount unknown",
        "status": words(case.status),
        "cause": words(case.cause),
        "priority": case.priority.level,
        "verdict": action_words(case.verdict.actions),
        "why": case.verdict.reason,
        "incident": case.incident_id,
        "batch": case.batch_id,
    }


def _describe(incident: Incident) -> str:
    state = "is still open" if incident.is_open else f"lasted {_minutes(incident)}"
    return (
        f"{incident.incident_id}: {incident.title.lower()} on {incident.resource} {state} and affected "
        f"{plural(len(incident.case_ids), 'payment')} worth {totals(incident.amounts_minor)}."
    )


def _minutes(incident: Incident) -> str:
    return plural(max(1, round((incident.ended_at - incident.started_at).total_seconds() / 60)), "minute")


def _cite_payment(case: Case) -> Citation:
    return Citation(kind="payment", id=case.case_id, label=action_words(case.verdict.actions), actions=case.verdict.actions)


def _cite_incident(incident: Incident) -> Citation:
    return Citation(kind="incident", id=incident.incident_id, label=incident.title)
