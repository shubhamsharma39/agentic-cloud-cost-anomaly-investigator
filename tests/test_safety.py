"""The guarantees that matter most: a charged or uncertain payment is never offered for retry."""

from itertools import combinations

import pytest

from backend.assessment import assess
from backend.domain import AttemptOutcome, CaseStatus, RecoveryAction, SafetyVerdict
from backend.safety.engine import enforce
from tests.conftest import NOW

RETRY = RecoveryAction.RETRY
DNR = RecoveryAction.DO_NOT_RETRY
HOLD = RecoveryAction.HOLD_FOR_VERIFICATION
RECONCILE = RecoveryAction.RECONCILE
ESCALATE = RecoveryAction.ESCALATE


def _refused(log, attempts=1, **fields):
    log.start(**fields)
    log.add("PROCESSOR_UNREACHABLE", 1, trace_id="tr1", resource="gw", reason_code="connection_refused")
    for n in range(2, attempts + 1):
        log.add("RETRY_ATTEMPTED", n * 10, transaction_id="T1", trace_id=f"tr{n}", idempotency_key="k1", attempt=n)
        log.add("PROCESSOR_UNREACHABLE", n * 10 + 1, trace_id=f"tr{n}", resource="gw", reason_code="connection_refused")


def _failed(case):
    return [check.rule for check in case.verdict.checks if not check.passed]


def test_retry_when_nothing_was_delivered(log, assess_one):
    _refused(log)
    case = assess_one(log)
    assert case.verdict.actions == [RETRY]
    assert _failed(case) == []


def test_retry_limit_escalates(log, assess_one):
    _refused(log, attempts=3)
    case = assess_one(log)
    assert case.verdict.actions == [DNR, ESCALATE]
    assert _failed(case) == ["retry_limit"]


@pytest.mark.parametrize("fields", [{"amount_minor": 10_000_001}, {"currency": "USD"}])
def test_large_or_unlisted_currency_amounts_need_a_person(log, assess_one, fields):
    _refused(log, **fields)
    assert assess_one(log).verdict.actions == [DNR, ESCALATE]


def test_missing_idempotency_key_blocks_retry(log, assess_one):
    _refused(log, key=None)
    case = assess_one(log)
    assert case.verdict.actions == [HOLD]
    assert "idempotency_key" in _failed(case)


def test_open_incident_blocks_retry_until_it_ends(log, policy):
    log.add("PROCESSOR_OUTAGE_STARTED", 0, resource="gw")
    _refused(log)
    [case] = assess(log.events, policy, NOW).cases
    assert case.verdict.actions == [HOLD]
    log.add("PROCESSOR_OUTAGE_ENDED", 60, resource="gw")
    [case] = assess(log.events, policy, NOW).cases
    assert case.verdict.actions == [RETRY]


def test_timeout_without_an_answer_is_held(log, assess_one):
    log.start()
    log.add("PROCESSOR_REQUEST_SENT", 1, trace_id="tr1")
    log.add("PAYMENT_TIMEOUT", 30, transaction_id="T1", trace_id="tr1", reason_code="timeout")
    assert assess_one(log).verdict.actions == [HOLD]


def test_suspected_duplicate_blocks_retry(log, policy):
    who = {"merchant_id": "m", "customer_id": "c"}
    _refused(log, **who)
    log.start("T2", 60, key="k2", trace="other", **who)
    cases = {case.case_id: case for case in assess(log.events, policy, NOW).cases}
    assert cases["T1"].verdict.actions == [HOLD]
    assert _failed(cases["T1"]) == ["duplicate_attempts"]


def test_an_earlier_final_decline_is_not_hidden_by_a_later_connection_failure(log, assess_one):
    log.start()
    log.add("PROCESSOR_REJECTED", 1, trace_id="tr1", reason_code="insufficient_funds")
    log.add("RETRY_ATTEMPTED", 10, transaction_id="T1", trace_id="tr2", idempotency_key="k1", attempt=2)
    log.add("PROCESSOR_UNREACHABLE", 11, trace_id="tr2", reason_code="connection_refused")
    case = assess_one(log)
    assert case.status is CaseStatus.DECLINED
    assert case.verdict.actions == [DNR]


def test_the_processors_reason_wins_over_the_payment_services(log, assess_one):
    log.start()
    log.add("PROCESSOR_REJECTED", 1, trace_id="tr1", reason_code="card_expired")
    log.add("PAYMENT_FAILED", 2, transaction_id="T1", trace_id="tr1", reason_code="gateway_unavailable")
    assert assess_one(log).verdict.actions == [DNR]


def test_acceptance_and_rejection_of_one_charge_is_held_for_a_person(log, assess_one):
    log.start()
    log.add("PROCESSOR_ACCEPTED", 1, trace_id="tr1", processor_ref="PR1")
    log.add("PROCESSOR_REJECTED", 9, trace_id="tr1", processor_ref="PR1")
    case = assess_one(log)
    assert case.verdict.actions == [HOLD, ESCALATE]
    assert "state_transitions" in _failed(case)


def test_small_clock_differences_are_not_violations(log, assess_one):
    log.start()
    log.add("LEDGER_POSTED", 1.0, processor_ref="PR1", amount_minor=50_000)
    log.add("PROCESSOR_ACCEPTED", 1.8, trace_id="tr1", processor_ref="PR1")
    assert "state_transitions" not in _failed(assess_one(log))


def test_posting_long_before_acceptance_is_a_violation(log, assess_one):
    log.start()
    log.add("LEDGER_POSTED", 1, processor_ref="PR1", amount_minor=50_000)
    log.add("PROCESSOR_ACCEPTED", 60, trace_id="tr1", processor_ref="PR1")
    assert "state_transitions" in _failed(assess_one(log))


def test_readme_example(assessed):
    [case] = [c for c in assessed.cases if c.case_id == "TXN-500000"]
    s = case.snapshot
    assert (s.amount_minor, s.payment_state, s.processor_state) == (500_000, "TIMEOUT", "ACCEPTED")
    assert (s.database_state, s.ledger_state, s.settlement_state) == ("CONNECTION_ERROR", "POST_FAILED", "PENDING")
    assert (s.idempotency_state, case.verdict.actions) == ("REUSED", [DNR, RECONCILE])


# --- Properties over the whole dataset ------------------------------------------------------------


def _may_have_charged(case) -> bool:
    open_outcomes = (AttemptOutcome.ACCEPTED, AttemptOutcome.CONFLICTING, AttemptOutcome.NO_ACK)
    return case.snapshot.captured or any(a.outcome in open_outcomes for a in case.snapshot.attempts)


def test_retry_exactly_when_every_check_passes(assessed):
    for case in assessed.cases:
        assert case.verdict.retry_permitted == all(check.passed for check in case.verdict.checks), case.case_id
        assert (RETRY in case.verdict.actions) == case.verdict.retry_permitted, case.case_id


def test_losing_any_one_log_line_never_makes_a_risky_payment_retryable(assessed, dataset, policy):
    by_id = {event.event_id: event for event in dataset}
    risky = [case for case in assessed.cases if case.needs_attention and _may_have_charged(case)]
    assert len(risky) > 80
    for case in risky:
        for missing in case.event_ids:
            remaining = [by_id[event_id] for event_id in case.event_ids if event_id != missing]
            for result in assess(remaining, policy, NOW).cases:
                assert not result.verdict.retry_permitted, f"{case.case_id} without {missing}"


_ALL_PROPOSALS = [list(c) for size in range(1, 6) for c in combinations(RecoveryAction, size)]
_ALL_VERDICTS = [[DNR], [DNR, RECONCILE], [DNR, ESCALATE], [HOLD], [HOLD, ESCALATE]]


@pytest.mark.parametrize("actions", _ALL_VERDICTS, ids="+".join)
def test_no_proposal_can_unlock_a_retry_or_drop_a_required_action(actions):
    verdict = SafetyVerdict(actions=actions, reason="", checks=[], policy_version="t")
    for proposal in _ALL_PROPOSALS:
        final = enforce(proposal, verdict)
        assert RETRY not in final
        assert set(final) >= set(actions)


def test_a_permitted_retry_can_be_declined_but_not_mixed():
    verdict = SafetyVerdict(actions=[RETRY], reason="", checks=[], policy_version="t")
    assert enforce([HOLD], verdict) == [HOLD]
    assert enforce([ESCALATE], verdict) == [ESCALATE]
    assert enforce([RETRY, DNR], verdict) == [RETRY]


@pytest.mark.parametrize(("record", "rule"), [({"retry_allowed": False}, "recovery_policy"), ({"retry_limit": 1}, "retry_limit")])
def test_a_payments_own_policy_can_only_be_stricter(log, assess_one, record, rule):
    log.start()
    log.add("PROCESSOR_UNREACHABLE", 1, transaction_id="T1", trace_id="tr1", reason_code="connection_refused")
    assert assess_one(log).verdict.actions == [RETRY]
    log.add("POLICY_RECORDED", 0, transaction_id="T1", **record)
    case = assess_one(log)
    assert RETRY not in case.verdict.actions
    assert rule in _failed(case)


def test_a_payments_own_policy_cannot_raise_the_limit(log, assess_one):
    log.start()
    _accept_and_time_out = [("PROCESSOR_ACCEPTED", 1, {"processor_ref": "PR1"}), ("PAYMENT_TIMEOUT", 30, {})]
    for kind, at, extra in _accept_and_time_out:
        log.add(kind, at, transaction_id="T1", trace_id="tr1", **extra)
    log.add("POLICY_RECORDED", 0, transaction_id="T1", retry_allowed=True, retry_limit=99)
    assert assess_one(log).verdict.actions == [DNR, RECONCILE]


def test_an_unclaimed_charge_for_the_same_amount_blocks_a_retry(log, policy):
    """The events linking the charge to its payment were lost, but the money still moved."""
    log.start()
    log.add("PROCESSOR_UNREACHABLE", 1, transaction_id="T1", trace_id="tr1", reason_code="connection_refused")
    log.add("PROCESSOR_ACCEPTED", 300, trace_id="tr2", processor_ref="PR2")
    log.add("LEDGER_POSTED", 301, processor_ref="PR2", amount_minor=50_000, currency="INR")
    case = next(c for c in assess(log.events, policy, NOW).cases if c.case_id == "T1")
    assert RETRY not in case.verdict.actions
    assert "duplicate_attempts" in _failed(case)
