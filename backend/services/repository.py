"""All database access. Methods take and return domain objects."""

from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import islice
from typing import Literal, TypeVar

from sqlalchemy import delete, func, insert, or_, select, text
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from backend.auth.users import User
from backend.correlation.engine import INFRASTRUCTURE_EVENTS
from backend.domain import (
    AuditEntry,
    Case,
    CaseStatus,
    EventType,
    Incident,
    Investigation,
    PaymentEvent,
    RecoveryAction,
    Review,
    RootCauseCode,
)
from backend.evaluation.report import EvaluationReport
from backend.services.database import (
    AuditRow,
    CaseRow,
    EvaluationRow,
    EventRow,
    IncidentRow,
    InvestigationRow,
    ReviewRow,
    SessionRow,
)

#: Keeps each statement under the bound-parameter limits of both databases.
_CHUNK = 500

T = TypeVar("T")


def _chunks(items: Iterable[T]) -> Iterator[list[T]]:
    """Like itertools.batched, which needs Python 3.12."""
    iterator = iter(items)
    while chunk := list(islice(iterator, _CHUNK)):
        yield chunk


@dataclass(frozen=True)
class CaseFilter:
    status: CaseStatus | None = None
    action: RecoveryAction | None = None
    needs_attention: bool | None = None
    incident_id: str | None = None
    batch_id: str | None = None
    cause: RootCauseCode | None = None
    priority: str | None = None
    query: str | None = None


_ORDERS = {
    "newest": (CaseRow.first_event_at.desc(),),
    "priority": (CaseRow.priority_score.desc(), CaseRow.amount_minor.desc().nulls_last()),
    "amount": (CaseRow.amount_minor.desc().nulls_last(),),
}
Order = Literal["newest", "priority", "amount"]


class Repository:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine
        self._session: async_sessionmaker[AsyncSession] = async_sessionmaker(engine, expire_on_commit=False)

    async def ping(self) -> None:
        async with self._engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    # --- Events ------------------------------------------------------------------------------

    async def add_events(self, events: Iterable[PaymentEvent]) -> int:
        """Store events, ignoring IDs already seen. Returns how many were new."""
        dialect = postgresql if self._engine.dialect.name == "postgresql" else sqlite
        added = 0
        async with self._session.begin() as session:
            for chunk in _chunks(events):
                rows = [
                    {
                        "event_id": e.event_id,
                        "timestamp": e.timestamp,
                        "event_type": e.event_type.value,
                        "body": e.model_dump(mode="json", exclude_none=True),
                    }
                    for e in chunk
                ]
                statement = dialect.insert(EventRow).values(rows).on_conflict_do_nothing(index_elements=["event_id"])
                result = await session.execute(statement.returning(EventRow.event_id))
                added += len(result.all())
        return added

    async def count_events(self) -> int:
        async with self._session() as session:
            return await session.scalar(select(func.count()).select_from(EventRow)) or 0

    async def all_events(self) -> list[PaymentEvent]:
        async with self._session() as session:
            bodies = await session.scalars(select(EventRow.body).order_by(EventRow.timestamp, EventRow.event_id))
            return [PaymentEvent.model_validate(body) for body in bodies]

    async def events_by_id(self, event_ids: Sequence[str]) -> list[PaymentEvent]:
        found: list[PaymentEvent] = []
        async with self._session() as session:
            for chunk in _chunks(event_ids):
                bodies = await session.scalars(select(EventRow.body).where(EventRow.event_id.in_(chunk)))
                found.extend(PaymentEvent.model_validate(body) for body in bodies)
        return sorted(found, key=lambda e: (e.timestamp, e.event_id))

    async def infrastructure_events(self, start: datetime, end: datetime) -> list[PaymentEvent]:
        kinds = [kind.value for kind in INFRASTRUCTURE_EVENTS]
        statement = (
            select(EventRow.body)
            .where(EventRow.event_type.in_(kinds), EventRow.timestamp.between(start, end))
            .order_by(EventRow.timestamp)
        )
        async with self._session() as session:
            return [PaymentEvent.model_validate(body) for body in await session.scalars(statement)]

    async def events_with_identifier(self, value: str) -> list[PaymentEvent]:
        """Every event that carries this transaction, trace, batch, idempotency or processor ID."""
        columns = ("transaction_id", "trace_id", "idempotency_key", "processor_ref", "batch_id")
        matches = or_(*(EventRow.body[column].as_string() == value for column in columns))
        return await self._events_where(matches)

    async def resource_events(self, start: datetime, end: datetime) -> list[PaymentEvent]:
        """Events near a moment that name a shared resource, such as a gateway or database."""
        return await self._events_where(
            EventRow.timestamp.between(start, end), EventRow.body["resource"].as_string().is_not(None)
        )

    async def batch_log(self, batch_id: str) -> list[PaymentEvent]:
        kinds = [kind.value for kind in INFRASTRUCTURE_EVENTS]
        return await self._events_where(
            EventRow.event_type.in_(kinds), EventRow.body["batch_id"].as_string() == batch_id
        )

    async def _events_where(self, *conditions) -> list[PaymentEvent]:
        statement = select(EventRow.body).where(*conditions).order_by(EventRow.timestamp, EventRow.event_id)
        async with self._session() as session:
            return [PaymentEvent.model_validate(body) for body in await session.scalars(statement)]

    async def batch_events(self) -> list[PaymentEvent]:
        kinds = [EventType.BATCH_STARTED.value, EventType.BATCH_FINISHED.value, EventType.BATCH_WORKER_CRASHED.value]
        statement = select(EventRow.body).where(EventRow.event_type.in_(kinds)).order_by(EventRow.timestamp)
        async with self._session() as session:
            return [PaymentEvent.model_validate(body) for body in await session.scalars(statement)]

    async def processor_events(self) -> list[PaymentEvent]:
        kinds = [
            EventType.PROCESSOR_REQUEST_SENT.value, EventType.PROCESSOR_ACCEPTED.value,
            EventType.PROCESSOR_REJECTED.value, EventType.PROCESSOR_UNREACHABLE.value,
        ]
        return await self._events_where(EventRow.event_type.in_(kinds))

    async def clear_dataset(self) -> None:
        """Remove the synthetic dataset and everything derived from it. The audit log stays."""
        async with self._session.begin() as session:
            for table in (EventRow, CaseRow, IncidentRow, InvestigationRow, ReviewRow):
                await session.execute(delete(table))

    # --- Read models -------------------------------------------------------------------------

    async def replace_read_models(self, cases: list[Case], incidents: list[Incident]) -> None:
        """Swap in freshly computed cases and incidents. Readers see all of it or none of it."""
        async with self._session.begin() as session:
            await session.execute(delete(CaseRow))
            await session.execute(delete(IncidentRow))
            for chunk in _chunks(cases):
                await session.execute(insert(CaseRow), [_case_row(case) for case in chunk])
            if incidents:
                await session.execute(
                    insert(IncidentRow),
                    [
                        {"incident_id": i.incident_id, "started_at": i.started_at, "body": i.model_dump(mode="json")}
                        for i in incidents
                    ],
                )

    async def get_case(self, case_id: str) -> Case | None:
        async with self._session() as session:
            row = await session.get(CaseRow, case_id)
            return Case.model_validate(row.body) if row else None

    async def list_cases(
        self, where: CaseFilter, *, limit: int, offset: int, order: Order = "newest"
    ) -> tuple[list[Case], int]:
        conditions = []
        if where.status:
            conditions.append(CaseRow.status == where.status.value)
        if where.action:
            # Actions are stored as ",A,B," so that RETRY cannot match DO_NOT_RETRY.
            conditions.append(CaseRow.actions.contains(f",{where.action.value},", autoescape=True))
        if where.needs_attention is not None:
            conditions.append(CaseRow.needs_attention.is_(where.needs_attention))
        if where.incident_id:
            conditions.append(CaseRow.incident_id == where.incident_id)
        if where.batch_id:
            conditions.append(CaseRow.batch_id == where.batch_id)
        if where.cause:
            conditions.append(CaseRow.cause == where.cause.value)
        if where.priority:
            conditions.append(CaseRow.priority == where.priority)
        if where.query and where.query.strip():
            conditions.append(CaseRow.search_text.contains(where.query.strip().lower(), autoescape=True))

        async with self._session() as session:
            total = await session.scalar(select(func.count()).select_from(CaseRow).where(*conditions)) or 0
            bodies = await session.scalars(
                select(CaseRow.body)
                .where(*conditions)
                .order_by(*_ORDERS[order], CaseRow.first_event_at.desc(), CaseRow.case_id)
                .limit(limit)
                .offset(offset)
            )
            return [Case.model_validate(body) for body in bodies], total

    async def case_facts(self) -> list[CaseRow]:
        """Every case without its body, for totals."""
        columns = (
            CaseRow.case_id, CaseRow.status, CaseRow.needs_attention, CaseRow.actions, CaseRow.amount_minor,
            CaseRow.currency, CaseRow.batch_id, CaseRow.incident_id, CaseRow.first_event_at, CaseRow.cause,
            CaseRow.cause_scope, CaseRow.priority, CaseRow.priority_score,
        )
        async with self._session() as session:
            return list((await session.execute(select(*columns))).all())

    async def list_incidents(self) -> list[Incident]:
        async with self._session() as session:
            bodies = await session.scalars(select(IncidentRow.body).order_by(IncidentRow.started_at.desc()))
            return [Incident.model_validate(body) for body in bodies]

    async def get_incident(self, incident_id: str) -> Incident | None:
        async with self._session() as session:
            row = await session.get(IncidentRow, incident_id)
            return Incident.model_validate(row.body) if row else None

    # --- Sessions ----------------------------------------------------------------------------

    async def add_session(self, token_hash: str, user: User, *, expires_at: datetime) -> None:
        body = user.model_dump(mode="json", exclude={"permissions"})
        async with self._session.begin() as session:
            await session.execute(delete(SessionRow).where(SessionRow.expires_at <= datetime.now(UTC)))
            session.add(SessionRow(token_hash=token_hash, expires_at=expires_at, body=body))

    async def get_session(self, token_hash: str, *, now: datetime) -> User | None:
        async with self._session() as session:
            row = await session.get(SessionRow, token_hash)
            return User.model_validate(row.body) if row and row.expires_at > now else None

    async def delete_session(self, token_hash: str) -> None:
        async with self._session.begin() as session:
            await session.execute(delete(SessionRow).where(SessionRow.token_hash == token_hash))

    # --- Investigations, reviews and audit ---------------------------------------------------

    async def save_investigation(self, investigation: Investigation, audit: list[tuple[str, dict]], actor: str) -> None:
        async with self._session.begin() as session:
            session.add(
                InvestigationRow(
                    investigation_id=investigation.investigation_id,
                    case_id=investigation.case_id,
                    started_at=investigation.started_at,
                    body=investigation.model_dump(mode="json"),
                )
            )
            session.add_all(_audit_row(actor, action, investigation.case_id, detail) for action, detail in audit)

    async def list_investigations(self, case_id: str, limit: int = 10) -> list[Investigation]:
        statement = (
            select(InvestigationRow.body)
            .where(InvestigationRow.case_id == case_id)
            .order_by(InvestigationRow.started_at.desc())
            .limit(limit)
        )
        async with self._session() as session:
            return [Investigation.model_validate(body) for body in await session.scalars(statement)]

    async def investigation_times(self) -> list[tuple[str, float]]:
        """The payment and measured duration in ms of every stored investigation."""
        duration = InvestigationRow.body["duration_ms"].as_float()
        async with self._session() as session:
            return [(case_id, ms) for case_id, ms in await session.execute(select(InvestigationRow.case_id, duration))]

    async def reviewed_case_ids(self) -> set[str]:
        async with self._session() as session:
            return set(await session.scalars(select(ReviewRow.case_id).distinct()))

    async def add_review(self, review: Review, *, subject: str) -> None:
        async with self._session.begin() as session:
            body = review.model_dump(mode="json")
            session.add(ReviewRow(case_id=review.case_id, created_at=review.created_at, body=body))
            detail = {"decision": review.decision.value, "note": review.note, "subject": subject}
            session.add(_audit_row(review.reviewer, "REVIEW_RECORDED", review.case_id, detail))

    async def list_reviews(self, case_id: str) -> list[Review]:
        statement = select(ReviewRow.body).where(ReviewRow.case_id == case_id).order_by(ReviewRow.review_id.desc())
        async with self._session() as session:
            return [Review.model_validate(body) for body in await session.scalars(statement)]

    async def add_evaluation(self, report: EvaluationReport, *, actor: str) -> None:
        """Store a report and the audit entry that announces it."""
        summary = {
            "policy_version": report.policy_version,
            "payments": report.payments,
            "actions_correct": report.actions_correct,
            "unsafe_retries": report.unsafe_retries,
            "attacks": len(report.attacks),
            "attacks_that_worked": sum(attack.breaches > 0 for attack in report.attacks),
        }
        async with self._session.begin() as session:
            session.add(EvaluationRow(policy_version=report.policy_version, body=report.model_dump(mode="json")))
            session.add(_audit_row(actor, "EVALUATION_COMPLETED", None, summary))

    async def latest_evaluation(self, policy_version: str) -> EvaluationReport | None:
        """The last report on this policy. A report on another policy says nothing about this one."""
        statement = (
            select(EvaluationRow.body)
            .where(EvaluationRow.policy_version == policy_version)
            .order_by(EvaluationRow.evaluation_id.desc())
            .limit(1)
        )
        async with self._session() as session:
            body = await session.scalar(statement)
        return EvaluationReport.model_validate(body) if body else None

    async def add_audit(self, actor: str, action: str, detail: dict, case_id: str | None = None) -> None:
        async with self._session.begin() as session:
            session.add(_audit_row(actor, action, case_id, detail))

    async def list_audit(
        self, *, case_id: str | None = None, action: str | None = None, before: int | None = None, limit: int = 50
    ) -> list[AuditEntry]:
        statement = select(AuditRow).order_by(AuditRow.audit_id.desc()).limit(limit)
        if case_id:
            statement = statement.where(AuditRow.case_id == case_id)
        if action:
            statement = statement.where(AuditRow.action == action)
        if before is not None:
            statement = statement.where(AuditRow.audit_id < before)
        async with self._session() as session:
            return [
                AuditEntry(
                    audit_id=row.audit_id, created_at=row.created_at, actor=row.actor,
                    action=row.action, case_id=row.case_id, detail=row.detail,
                )
                for row in await session.scalars(statement)
            ]


def _case_row(case: Case) -> dict:
    snapshot = case.snapshot
    identifiers = [
        case.case_id, *case.transaction_ids, *snapshot.idempotency_keys, *snapshot.accepted_refs,
        case.batch_id or "", case.merchant_id or "",
    ]
    return {
        "case_id": case.case_id,
        "status": case.status.value,
        "needs_attention": case.needs_attention,
        "actions": "," + ",".join(case.verdict.actions) + ",",
        "amount_minor": snapshot.amount_minor,
        "currency": snapshot.currency,
        "merchant_id": case.merchant_id,
        "batch_id": case.batch_id,
        "incident_id": case.incident_id,
        "cause": case.cause.value,
        "cause_scope": case.cause_scope,
        "priority": case.priority.level,
        "priority_score": case.priority.score,
        "first_event_at": snapshot.first_event_at,
        "last_event_at": snapshot.last_event_at,
        "search_text": " ".join(identifiers).lower(),
        "body": case.model_dump(mode="json"),
    }


def _audit_row(actor: str, action: str, case_id: str | None, detail: dict) -> AuditRow:
    return AuditRow(created_at=datetime.now(UTC), actor=actor, action=action, case_id=case_id, detail=detail)
