from datetime import timedelta

from backend.assessment import assess
from backend.correlation.engine import correlate, flag_suspected_duplicates
from backend.correlation.timeline import reconstruct
from backend.domain import IncidentKind
from tests.conftest import NOW


def test_joins_services_that_share_no_common_identifier(log):
    log.start("T1", 0)
    log.add("PROCESSOR_ACCEPTED", 1, trace_id="tr1", processor_ref="PR1")
    log.add("SETTLEMENT_SETTLED", 60, processor_ref="PR1")  # Knows neither the transaction nor the trace.

    [transaction] = correlate(log.events)

    assert transaction.case_id == "T1"
    assert [e.event_id for e in transaction.events] == ["e1", "e2", "e3"]
    assert {link.key for link in transaction.links} == {"trace_id", "processor_ref"}


def test_retry_with_a_new_trace_stays_in_the_same_case(log):
    log.start("T1", 0)
    log.add("RETRY_ATTEMPTED", 30, transaction_id="T1", trace_id="tr2", idempotency_key="k1", attempt=2)
    log.add("PROCESSOR_ACCEPTED", 31, trace_id="tr2", processor_ref="PR1")
    assert len(correlate(log.events)) == 1


def test_one_trace_for_a_whole_batch_does_not_fuse_its_payments(log):
    log.start("T1", 0, key="k1", trace="batch-trace")
    log.start("T2", 1, key="k2", trace="batch-trace")
    assert [t.case_id for t in correlate(log.events)] == ["T1", "T2"]


def test_sharing_a_batch_does_not_merge_payments(log):
    log.start("T1", 0, key="k1", trace="tr1", batch_id="B1")
    log.start("T2", 1, key="k2", trace="tr2", batch_id="B1")
    assert len(correlate(log.events)) == 2


def test_unmatched_settlement_becomes_its_own_stable_case(log):
    log.add("SETTLEMENT_SETTLED", 0, processor_ref="PR9", amount_minor=100, currency="INR")
    [first], [second] = correlate(log.events), correlate(log.events)
    assert first.case_id.startswith("ORPHAN-")
    assert first.case_id == second.case_id


def test_same_purchase_with_a_new_key_is_flagged_both_ways(log):
    who = {"merchant_id": "m", "customer_id": "c"}
    log.start("T1", 0, key="k1", trace="tr1", **who)
    log.start("T2", 120, key="k2", trace="tr2", **who)
    log.start("T3", 7200, key="k3", trace="tr3", **who)  # Two hours later: a separate purchase.
    suspects = flag_suspected_duplicates(correlate(log.events), timedelta(minutes=30))
    assert suspects == {"T1": ["T2"], "T2": ["T1"]}


def test_timeline_marks_infrastructure_events_and_keeps_offsets_relative_to_the_payment(log):
    outage = log.add("DB_POOL_EXHAUSTED", 0, resource="db")
    log.start("T1", 10)
    log.add("DB_CONNECTION_ERROR", 12, trace_id="tr1", resource="db")
    timeline = reconstruct(log.events[1:], [outage])
    assert [(entry.offset_ms, entry.context) for entry in timeline] == [(-10_000, True), (0, False), (2_000, False)]


def _refused(log, count, resource="gw", start=0.0, spacing=1.0):
    for i in range(count):
        name = f"{resource}{start:g}-{i}"
        log.start(name, start + i * spacing, key=name, trace=name)
        log.add("PROCESSOR_UNREACHABLE", start + i * spacing + 0.1, trace_id=name, resource=resource,
                reason_code="connection_refused")


def test_an_outage_groups_only_payments_on_its_resource_and_in_its_window(log, policy):
    log.add("PROCESSOR_OUTAGE_STARTED", 0, resource="gw")
    log.add("PROCESSOR_OUTAGE_ENDED", 100, resource="gw")
    _refused(log, 2, "gw", start=10)
    _refused(log, 1, "gw", start=1000)
    _refused(log, 1, "other", start=20)

    [incident] = assess(log.events, policy, NOW).incidents

    assert incident.kind is IncidentKind.GATEWAY_OUTAGE
    assert incident.case_ids == ["gw10-0", "gw10-1"]
    assert incident.amounts_minor == {"INR": 100_000}
    assert not incident.is_open


def test_repeated_alerts_for_one_outage_are_one_incident(log, policy):
    log.add("PROCESSOR_OUTAGE_STARTED", 0, resource="gw")
    log.add("PROCESSOR_OUTAGE_STARTED", 30, resource="gw")
    log.add("PROCESSOR_OUTAGE_ENDED", 100, resource="gw")
    assert len(assess(log.events, policy, NOW).incidents) == 1


def test_a_burst_of_failures_is_an_incident_even_without_an_infrastructure_alert(log, policy):
    _refused(log, 3)
    [incident] = assess(log.events, policy, NOW).incidents
    assert incident.kind is IncidentKind.SHARED_FAILURE
    assert len(incident.case_ids) == 3


def test_scattered_failures_are_not_an_incident(log, policy):
    _refused(log, 3, spacing=900)
    assert assess(log.events, policy, NOW).incidents == []


def test_totals_are_kept_apart_by_currency(log, policy):
    log.add("PROCESSOR_OUTAGE_STARTED", 0, resource="gw")
    for name, currency in (("a", "INR"), ("b", "USD")):
        log.start(name, 1, key=name, trace=name, currency=currency)
        log.add("PROCESSOR_UNREACHABLE", 2, trace_id=name, resource="gw")
    [incident] = assess(log.events, policy, NOW).incidents
    assert incident.amounts_minor == {"INR": 50_000, "USD": 50_000}


def test_fifty_pool_exhaustion_failures_are_one_incident(assessed):
    [incident] = [i for i in assessed.incidents if i.kind is IncidentKind.DB_POOL_EXHAUSTION]
    assert len(incident.case_ids) == 50
