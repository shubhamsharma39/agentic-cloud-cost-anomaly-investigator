from datetime import timedelta

import pytest

from backend.domain import AttemptOutcome, CaseStatus, DiscrepancyCode, IdempotencyState, ProcessorState
from tests.conftest import NOW


def _accepted(log, ref="PR1", at=1.0, trace="tr1"):
    log.add("PROCESSOR_REQUEST_SENT", at - 0.5, trace_id=trace)
    log.add("PROCESSOR_ACCEPTED", at, trace_id=trace, processor_ref=ref)


def _codes(case):
    return [d.code for d in case.reconciliation.discrepancies]


def test_healthy_payment_is_completed(log, assess_one):
    log.start()
    _accepted(log)
    log.add("LEDGER_POSTED", 2, processor_ref="PR1", amount_minor=50_000)
    log.add("SETTLEMENT_SETTLED", 60, processor_ref="PR1", amount_minor=50_000)
    case = assess_one(log)
    assert (case.status, _codes(case), case.needs_attention) == (CaseStatus.COMPLETED, [], False)


def test_timeout_after_acceptance_is_inconsistent_not_failed(log, assess_one):
    log.start()
    _accepted(log)
    log.add("PAYMENT_TIMEOUT", 30, transaction_id="T1", trace_id="tr1")
    case = assess_one(log)
    assert case.status is CaseStatus.INCONSISTENT
    assert _codes(case) == [DiscrepancyCode.ACCEPTED_NOT_POSTED]


def test_ledger_gets_a_grace_period_after_acceptance(log, assess_one):
    log.start()
    _accepted(log)
    just_after = log.events[-1].timestamp + timedelta(seconds=30)
    assert assess_one(log, just_after).status is CaseStatus.IN_FLIGHT


def test_a_request_that_was_just_sent_is_not_yet_uncertain(log, assess_one):
    log.start()
    log.add("PROCESSOR_REQUEST_SENT", 0.2, trace_id="tr1")
    started = log.events[0].timestamp
    assert assess_one(log, started + timedelta(seconds=10)).status is CaseStatus.IN_FLIGHT
    assert assess_one(log, started + timedelta(seconds=90)).status is CaseStatus.UNCERTAIN


def test_later_decline_does_not_resolve_an_earlier_unanswered_attempt(log, assess_one):
    log.start()
    log.add("PROCESSOR_REQUEST_SENT", 1, trace_id="tr1")
    log.add("RETRY_ATTEMPTED", 30, transaction_id="T1", trace_id="tr2", idempotency_key="k1", attempt=2)
    log.add("PROCESSOR_REQUEST_SENT", 31, trace_id="tr2")
    log.add("PROCESSOR_REJECTED", 32, trace_id="tr2", reason_code="issuer_unavailable")
    case = assess_one(log)
    assert [a.outcome for a in case.snapshot.attempts] == [AttemptOutcome.NO_ACK, AttemptOutcome.REJECTED]
    assert case.status is CaseStatus.UNCERTAIN


def test_attempts_sharing_one_trace_still_leave_the_unanswered_request_unknown(log, assess_one):
    log.start(trace="shared")
    log.add("PROCESSOR_REQUEST_SENT", 1, trace_id="shared")
    log.add("RETRY_ATTEMPTED", 30, transaction_id="T1", trace_id="shared", idempotency_key="k1", attempt=2)
    log.add("PROCESSOR_REQUEST_SENT", 31, trace_id="shared")
    log.add("PROCESSOR_REJECTED", 32, trace_id="shared", reason_code="issuer_unavailable")
    assert assess_one(log).status is CaseStatus.UNCERTAIN


def test_two_payments_under_one_key_keep_separate_attempts(log, assess_one):
    log.start("T1", 0, trace="tr1")
    log.add("PROCESSOR_REQUEST_SENT", 1, trace_id="tr1")
    log.start("T2", 30, trace="tr2")
    log.add("PROCESSOR_REQUEST_SENT", 31, trace_id="tr2")
    log.add("PROCESSOR_REJECTED", 32, trace_id="tr2", reason_code="rate_limited")
    case = assess_one(log)
    assert case.transaction_ids == ["T1", "T2"]
    assert case.snapshot.processor_state is ProcessorState.NO_ACK


def test_processor_replay_is_not_a_second_charge(log, assess_one):
    log.start()
    _accepted(log)
    log.add("RETRY_ATTEMPTED", 30, transaction_id="T1", trace_id="tr2", idempotency_key="k1", attempt=2)
    _accepted(log, at=31, trace="tr2")
    log.add("LEDGER_POSTED", 32, processor_ref="PR1", amount_minor=50_000)
    case = assess_one(log)
    assert case.snapshot.accepted_refs == ["PR1"]
    assert case.status is CaseStatus.IN_FLIGHT


def test_two_references_are_a_duplicate_capture(log, assess_one):
    log.start()
    _accepted(log)
    log.add("RETRY_ATTEMPTED", 30, transaction_id="T1", trace_id="tr2", idempotency_key="k1", attempt=2)
    _accepted(log, ref="PR2", at=31, trace="tr2")
    log.add("LEDGER_POSTED", 32, processor_ref="PR2", amount_minor=50_000)
    case = assess_one(log)
    assert case.status is CaseStatus.DUPLICATE
    assert DiscrepancyCode.DUPLICATE_CAPTURE in _codes(case)


def test_settlement_problems(log, assess_one):
    log.start()
    _accepted(log)
    log.add("LEDGER_POSTED", 2, processor_ref="PR1", amount_minor=50_000)
    assert _codes(assess_one(log, NOW + timedelta(days=2))) == [DiscrepancyCode.SETTLEMENT_OVERDUE]
    log.add("SETTLEMENT_SETTLED", 60, processor_ref="PR1", amount_minor=48_500)
    assert _codes(assess_one(log)) == [DiscrepancyCode.SETTLEMENT_AMOUNT_MISMATCH]


def test_ledger_entry_without_acceptance_is_reported(log, assess_one):
    log.start()
    log.add("PROCESSOR_REJECTED", 1, trace_id="tr1", processor_ref="PR1", reason_code="do_not_honor")
    log.add("LEDGER_POSTED", 2, processor_ref="PR1", amount_minor=50_000)
    assert _codes(assess_one(log)) == [DiscrepancyCode.POSTED_NOT_ACCEPTED]


@pytest.mark.parametrize(
    ("retry_key", "expected"),
    [("k1", IdempotencyState.REUSED), ("k2", IdempotencyState.CHANGED), (None, IdempotencyState.MISSING)],
)
def test_idempotency_key_use(log, assess_one, retry_key, expected):
    log.start()
    log.add("RETRY_ATTEMPTED", 5, transaction_id="T1", trace_id="tr2", idempotency_key=retry_key, attempt=2)
    assert assess_one(log).snapshot.idempotency_state is expected


def test_one_key_for_two_amounts_is_a_mismatch(log, assess_one):
    log.start("T1", 0, trace="tr1")
    log.start("T2", 5, trace="tr2", amount_minor=99_000)
    assert assess_one(log).snapshot.idempotency_state is IdempotencyState.MISMATCHED
