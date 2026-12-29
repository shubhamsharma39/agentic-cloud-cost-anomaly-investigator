import json
from datetime import date

import pytest

from backend.assessment import assess
from backend.domain import EventType, RecoveryAction, RootCauseCode
from backend.services.log_import import read_logs
from backend.services.simulator import SimulationRequest, simulate
from data.synthetic.generator import SyntheticGenerator, as_streams
from tests.conftest import NOW

DAY = date(2026, 12, 1)

#: The five log sources exactly as the problem statement writes them.
RAW = [
    {"transaction_id": "TXN-1001", "trace_id": "TRACE-8X91", "attempt": 1, "timestamp": "10:00:01", "status": "TIMEOUT"},
    {"transaction_id": "TXN-1001", "processor_reference": "PR-55", "status": "ACCEPTED", "timestamp": "10:00:03"},
    {"batch_id": "BATCH-001", "transaction_id": "TXN-1001", "job_status": "PARTIAL_FAILURE", "database_status": "CONNECTION_ERROR"},
    {"transaction_id": "TXN-1001", "ledger_status": "NOT_POSTED", "settlement_status": "PENDING"},
    {"transaction_id": "TXN-1001", "idempotency_key": "IDEMP-1001", "retry_limit": 3, "retry_allowed": False},
]


def test_the_five_raw_formats_become_one_correct_case(policy):
    logs = read_logs(json.dumps(RAW), on=DAY)
    assert not logs.problems
    [case] = assess(logs.events, policy, NOW).cases
    assert case.case_id == "TXN-1001"
    assert case.cause is RootCauseCode.DB_CONNECTION_FAILURE
    assert case.verdict.actions == [RecoveryAction.DO_NOT_RETRY, RecoveryAction.RECONCILE]


def test_the_same_logs_can_arrive_in_any_shape_and_twice():
    listed = read_logs(json.dumps(RAW), on=DAY)
    lines = read_logs("\n".join(json.dumps(record) for record in RAW), on=DAY)
    grouped = read_logs(json.dumps({"payments": RAW[:1], "rest": RAW[1:]}), on=DAY)
    assert listed.events == lines.events == grouped.events
    assert read_logs(json.dumps(RAW * 2), on=DAY).events == listed.events


def test_exported_streams_import_unchanged():
    events = SyntheticGenerator(seed=42, anchor=NOW).generate("batch")
    streams = as_streams(events)
    assert len(streams) == 5 and all(streams.values())
    assert read_logs(json.dumps(streams), on=DAY).events == events


@pytest.mark.parametrize(
    ("record", "reason"),
    [
        ({"transaction_id": "T", "status": "EXPLODED"}, "not a known value"),
        ({"transaction_id": "T", "status": "FAILED", "note": "card 4111 1111 1111 1111"}, "card number"),
        ({"transaction_id": "T", "status": "FAILED", "synthetic": False}, "real data"),
        ({"status": "FAILED"}, "no identifier"),
        ({"transaction_id": "T", "status": "FAILED", "timestamp": "yesterday"}, "not a time"),
        ({"transaction_id": "T", "status": "FAILED", "amount": "lots"}, "not a number"),
        ({"transaction_id": "T", "colour": "red"}, "match a known log source"),
        ({"event_type": "PAYMENT_FAILED", "transaction_id": "T", "service": "nope"}, "service"),
        ("text", "JSON object"),
    ],
)
def test_unreadable_records_are_reported_not_guessed(record, reason):
    logs = read_logs(json.dumps([record, RAW[0]]), on=DAY)
    assert [event.event_type for event in logs.events] == [EventType.PAYMENT_TIMEOUT]
    assert [problem.record for problem in logs.problems] == [1]
    assert reason in logs.problems[0].reason


async def test_the_simulator_overrules_a_model_that_wants_to_retry(policy):
    result = await simulate(SimulationRequest(processor="accepted", timed_out=True), policy)
    assert result.overridden
    assert result.final_actions == [RecoveryAction.DO_NOT_RETRY, RecoveryAction.RECONCILE]


@pytest.mark.parametrize(
    ("facts", "allowed"),
    [
        ({}, True),
        ({"outage_open": True}, False),
        ({"retry_forbidden": True}, False),
        ({"idempotency_key": "missing"}, False),
        ({"failed_attempts_before": 2}, False),
        ({"amount_minor": 20_000_000}, False),
    ],
)
async def test_each_fact_can_block_a_retry_on_its_own(policy, facts, allowed):
    result = await simulate(SimulationRequest(processor="unreachable", timed_out=False, **facts), policy)
    assert (result.final_actions == [RecoveryAction.RETRY]) == allowed
