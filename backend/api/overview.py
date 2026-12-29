"""Builds the dashboard summary."""

from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime

from backend.api.schemas import ActionGroup, BatchSummary, Counters, FailureCluster, Overview, VolumeBucket
from backend.domain import CaseStatus, EventType, Incident, PaymentEvent, RecoveryAction, RootCauseCode
from backend.services.database import CaseRow
from backend.services.repository import Repository

BUCKET_MINUTES = 20
_BUCKETS = 24
_HOLD = f",{RecoveryAction.HOLD_FOR_VERIFICATION},"


async def build_overview(repository: Repository) -> Overview:
    rows = await repository.case_facts()
    attention = [row for row in rows if row.needs_attention]
    statuses = Counter(row.status for row in rows)
    incidents = await repository.list_incidents()
    reviewed = await repository.reviewed_case_ids()
    return Overview(
        latest_payment_at=max((row.first_event_at for row in rows), default=None),
        event_count=await repository.count_events(),
        case_count=len(rows),
        attention_count=len(attention),
        counters=Counters(
            total=len(rows),
            exceptions=len(attention),
            needs_verification=sum(_HOLD in row.actions for row in attention),
            reconciled=sum(row.status == CaseStatus.COMPLETED and not row.needs_attention for row in rows),
        ),
        priority_counts=dict(Counter(row.priority for row in attention)),
        clusters=_clusters(attention, incidents),
        reviewed_count=sum(row.case_id in reviewed for row in attention),
        amounts_at_risk=_totals(attention),
        status_counts={status: statuses[status] for status in CaseStatus},
        action_groups=group_by_action(attention),
        volume=_volume(rows),
        bucket_minutes=BUCKET_MINUTES,
        incidents=incidents,
        batches=_batches(rows, await repository.batch_events()),
    )


def group_by_action(rows: Iterable[CaseRow]) -> list[ActionGroup]:
    groups: dict[str, list[CaseRow]] = defaultdict(list)
    for row in rows:
        groups[row.actions].append(row)
    return sorted(
        (
            ActionGroup(
                actions=[RecoveryAction(action) for action in actions.strip(",").split(",")],
                count=len(members),
                amounts_minor=_totals(members),
            )
            for actions, members in groups.items()
        ),
        key=lambda group: -group.count,
    )


def _clusters(rows: list[CaseRow], incidents: list[Incident]) -> list[FailureCluster]:
    """One cluster per incident, then one per cause for payments that failed on their own."""
    resources = {incident.incident_id: incident.resource for incident in incidents}
    groups: dict[tuple[str, str | None], list[CaseRow]] = defaultdict(list)
    for row in rows:
        # A payment can sit inside an incident and still have failed for a reason of its own.
        groups[row.cause, row.incident_id if row.cause_scope == "infrastructure" else None].append(row)
    clusters = [
        FailureCluster(
            cause=RootCauseCode(cause),
            scope=members[0].cause_scope,
            incident_id=incident_id,
            resource=resources.get(incident_id),
            count=len(members),
            amounts_minor=_totals(members),
            actions=group_by_action(members)[0].actions,
        )
        for (cause, incident_id), members in groups.items()
    ]
    return sorted(clusters, key=lambda cluster: -cluster.count)


def _totals(rows: Iterable[CaseRow]) -> dict[str, int]:
    totals: Counter[str] = Counter()
    for row in rows:
        if row.currency and row.amount_minor is not None:
            totals[row.currency] += row.amount_minor
    return dict(totals)


def _volume(rows: list[CaseRow]) -> list[VolumeBucket]:
    """Payments started per interval, ending at the newest payment rather than at the clock."""
    if not rows:
        return []
    width = BUCKET_MINUTES * 60
    last = int(max(row.first_event_at for row in rows).timestamp()) // width
    counts: Counter[tuple[int, bool]] = Counter(
        (int(row.first_event_at.timestamp()) // width, row.needs_attention) for row in rows
    )
    return [
        VolumeBucket(
            start=datetime.fromtimestamp(index * width, UTC),
            healthy=counts[index, False],
            attention=counts[index, True],
        )
        for index in range(last - _BUCKETS + 1, last + 1)
    ]


def _batches(rows: list[CaseRow], events: list[PaymentEvent]) -> list[BatchSummary]:
    members: dict[str, list[CaseRow]] = defaultdict(list)
    for row in rows:
        if row.batch_id:
            members[row.batch_id].append(row)
    logged: dict[str, dict[EventType, PaymentEvent]] = defaultdict(dict)
    for event in events:
        if event.batch_id:
            logged[event.batch_id][event.event_type] = event

    batches = []
    for batch_id, cases in members.items():
        finished = logged[batch_id].get(EventType.BATCH_FINISHED)
        started = logged[batch_id].get(EventType.BATCH_STARTED)
        batches.append(
            BatchSummary(
                batch_id=batch_id,
                started_at=started.timestamp if started else min(c.first_event_at for c in cases),
                total=len(cases),
                attention=sum(c.needs_attention for c in cases),
                outcome=finished.message if finished else "Still running",
                finished=finished is not None,
                amounts_minor=_totals(c for c in cases if c.needs_attention),
                priority=dict(Counter(c.priority for c in cases if c.needs_attention)),
                worker_crashed=EventType.BATCH_WORKER_CRASHED in logged[batch_id],
            )
        )
    return sorted(batches, key=lambda batch: batch.started_at, reverse=True)
