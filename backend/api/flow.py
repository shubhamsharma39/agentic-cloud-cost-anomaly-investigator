"""Places every payment on the route from merchant to settlement, and says where it left that route."""

from backend.api.schemas import Flow, FlowPayment, FlowStage
from backend.domain import Case, CaseStatus, LedgerState, PaymentEvent, ProcessorState, Service, SettlementState
from backend.services.repository import CaseFilter, Repository

#: Enough to draw. The page says so when there are more.
FLOW_LIMIT = 2000

_BEFORE_THE_LEDGER: dict[ProcessorState, FlowStage] = {
    ProcessorState.NOT_SENT: "never_sent",
    ProcessorState.UNREACHABLE: "unreachable",
    ProcessorState.REJECTED: "declined",
    ProcessorState.NO_ACK: "no_clear_answer",
    ProcessorState.CONFLICTING: "no_clear_answer",
    ProcessorState.ACCEPTED: "not_in_ledger",
}


async def build_flow(repository: Repository) -> Flow:
    cases, total = await repository.list_cases(CaseFilter(), limit=FLOW_LIMIT, offset=0)
    gateways = _gateways(await repository.processor_events())
    return Flow(
        total=total,
        payments=[
            FlowPayment(
                case_id=case.case_id,
                started_at=case.snapshot.first_event_at,
                amount_minor=case.snapshot.amount_minor,
                currency=case.snapshot.currency,
                merchant_id=case.merchant_id,
                gateway=next((gateways[name] for name in reversed(case.event_ids) if name in gateways), None),
                stage=stage_of(case),
                posted=_posted(case),
                attempts=len(case.snapshot.attempts),
                needs_attention=case.needs_attention,
            )
            for case in reversed(cases)
        ],
    )


def stage_of(case: Case) -> FlowStage:
    """Where the payment is now. One that needs attention never counts as having arrived."""
    snapshot = case.snapshot
    if case.status is CaseStatus.DUPLICATE or case.suspected_duplicate_ids:
        return "double_charge"
    if _posted(case):
        if case.needs_attention:
            return "records_disagree"
        return "settled" if snapshot.settlement_state is SettlementState.SETTLED else "awaiting_settlement"
    if case.status is CaseStatus.IN_FLIGHT:
        return "in_progress"
    # Settlement knows about the money, so it moved even if the acknowledgement was lost.
    if snapshot.settlement_state is not SettlementState.NONE and snapshot.processor_state is ProcessorState.NO_ACK:
        return "not_in_ledger"
    return _BEFORE_THE_LEDGER[snapshot.processor_state]


def _posted(case: Case) -> bool:
    return case.snapshot.ledger_state in (LedgerState.POSTED, LedgerState.POSTED_TWICE)


def _gateways(events: list[PaymentEvent]) -> dict[str, str]:
    """The gateway each processor event names, by event ID."""
    return {event.event_id: event.resource for event in events if event.service is Service.PROCESSOR and event.resource}
