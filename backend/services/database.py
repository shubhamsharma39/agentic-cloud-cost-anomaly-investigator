"""Tables and engine setup. PostgreSQL in deployment, SQLite for a zero-setup local run."""

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Connection,
    DateTime,
    Integer,
    String,
    Text,
    TypeDecorator,
    event,
    inspect,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

Json = JSON().with_variant(JSONB(), "postgresql")


class UtcDateTime(TypeDecorator):
    """SQLite drops time zones, so store UTC and put the zone back on the way out."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect) -> datetime | None:
        return None if value is None else value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect) -> datetime | None:
        if value is None or value.tzinfo is not None:
            return value
        return value.replace(tzinfo=UTC)


class Base(DeclarativeBase):
    pass


class EventRow(Base):
    """Immutable log. Everything else can be rebuilt from it."""

    __tablename__ = "events"

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(UtcDateTime, index=True)
    event_type: Mapped[str] = mapped_column(String(48), index=True)
    body: Mapped[dict] = mapped_column(Json)


class CaseRow(Base):
    __tablename__ = "cases"

    case_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[str] = mapped_column(String(24), index=True)
    needs_attention: Mapped[bool] = mapped_column(Boolean, index=True)
    actions: Mapped[str] = mapped_column(String(96))
    amount_minor: Mapped[int | None] = mapped_column(BigInteger)
    currency: Mapped[str | None] = mapped_column(String(3))
    merchant_id: Mapped[str | None] = mapped_column(String(64))
    batch_id: Mapped[str | None] = mapped_column(String(64), index=True)
    incident_id: Mapped[str | None] = mapped_column(String(64), index=True)
    cause: Mapped[str] = mapped_column(String(48), index=True)
    cause_scope: Mapped[str] = mapped_column(String(16))
    priority: Mapped[str] = mapped_column(String(8), index=True)
    priority_score: Mapped[int] = mapped_column(Integer, index=True)
    first_event_at: Mapped[datetime] = mapped_column(UtcDateTime, index=True)
    last_event_at: Mapped[datetime] = mapped_column(UtcDateTime)
    search_text: Mapped[str] = mapped_column(Text)
    body: Mapped[dict] = mapped_column(Json)


class IncidentRow(Base):
    __tablename__ = "incidents"

    incident_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    started_at: Mapped[datetime] = mapped_column(UtcDateTime, index=True)
    body: Mapped[dict] = mapped_column(Json)


class InvestigationRow(Base):
    __tablename__ = "investigations"

    investigation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    case_id: Mapped[str] = mapped_column(String(64), index=True)
    started_at: Mapped[datetime] = mapped_column(UtcDateTime, index=True)
    body: Mapped[dict] = mapped_column(Json)


class ReviewRow(Base):
    __tablename__ = "reviews"

    review_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    body: Mapped[dict] = mapped_column(Json)


class SessionRow(Base):
    """People who are signed in. The token itself is never stored, only its hash."""

    __tablename__ = "sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime, index=True)
    body: Mapped[dict] = mapped_column(Json)


class EvaluationRow(Base):
    __tablename__ = "evaluations"

    evaluation_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    policy_version: Mapped[str] = mapped_column(String(32), index=True)
    body: Mapped[dict] = mapped_column(Json)


class AuditRow(Base):
    """Append-only. Nothing in the application updates or deletes these rows."""

    __tablename__ = "audit_log"

    audit_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, index=True)
    actor: Mapped[str] = mapped_column(String(80))
    action: Mapped[str] = mapped_column(String(48), index=True)
    case_id: Mapped[str | None] = mapped_column(String(64), index=True)
    detail: Mapped[dict] = mapped_column(Json)


def create_engine(database_url: str) -> AsyncEngine:
    engine = create_async_engine(database_url, pool_pre_ping=True)
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine.sync_engine, "connect")
        def _configure(connection, _record) -> None:
            cursor = connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")  # Readers do not block on a rebuild.
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()

    return engine


#: Tables computed from the event log. They are rebuilt on every start, so they can be recreated freely.
_DERIVED = (CaseRow.__table__, IncidentRow.__table__)


async def create_tables(engine: AsyncEngine) -> None:
    """Create missing tables, and replace a derived table whose columns have changed since it was made."""

    def prepare(connection: Connection) -> None:
        existing = inspect(connection)
        for table in _DERIVED:
            if existing.has_table(table.name):
                columns = {column["name"] for column in existing.get_columns(table.name)}
                if columns != set(table.columns.keys()):
                    table.drop(connection)
        Base.metadata.create_all(connection)

    async with engine.begin() as connection:
        await connection.run_sync(prepare)
