"""Turns raw log records into payment events.

Accepts the five log sources in their own shapes, in one JSON array, one JSON object per line, or an
object with one array per source. Nothing is guessed: a record that cannot be read is reported with the
reason, and a value that had to be inferred is reported too.
"""

import hashlib
import json
import re
from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta

from pydantic import BaseModel, ValidationError

from backend.domain import EventType as E
from backend.domain import PaymentEvent, Service
from backend.text import plural

MAX_RECORDS = 5000

_PAYMENT = {
    "INITIATED": E.PAYMENT_INITIATED, "PENDING": E.PAYMENT_INITIATED, "TIMEOUT": E.PAYMENT_TIMEOUT,
    "TIMED_OUT": E.PAYMENT_TIMEOUT, "FAILED": E.PAYMENT_FAILED, "COMPLETED": E.PAYMENT_COMPLETED,
    "SUCCESS": E.PAYMENT_COMPLETED, "RETRY": E.RETRY_ATTEMPTED, "RETRIED": E.RETRY_ATTEMPTED,
}
_PROCESSOR = {
    "SENT": E.PROCESSOR_REQUEST_SENT, "ACCEPTED": E.PROCESSOR_ACCEPTED, "APPROVED": E.PROCESSOR_ACCEPTED,
    "REJECTED": E.PROCESSOR_REJECTED, "DECLINED": E.PROCESSOR_REJECTED, "UNREACHABLE": E.PROCESSOR_UNREACHABLE,
    "CONNECTION_REFUSED": E.PROCESSOR_UNREACHABLE,
}
_JOB = {
    "STARTED": E.BATCH_STARTED, "PARTIAL_FAILURE": E.BATCH_FINISHED, "FAILED": E.BATCH_FINISHED,
    "COMPLETED": E.BATCH_FINISHED, "SUCCESS": E.BATCH_FINISHED, "WORKER_CRASHED": E.BATCH_WORKER_CRASHED,
}
_LEDGER = {"POSTED": E.LEDGER_POSTED, "FAILED": E.LEDGER_POST_FAILED, "POST_FAILED": E.LEDGER_POST_FAILED, "REJECTED": E.LEDGER_POST_FAILED}
_SETTLEMENT = {"PENDING": E.SETTLEMENT_PENDING, "SETTLED": E.SETTLEMENT_SETTLED}
_DATABASE = {"CONNECTION_ERROR": E.DB_CONNECTION_ERROR, "TIMEOUT": E.DB_CONNECTION_ERROR, "POOL_EXHAUSTED": E.DB_CONNECTION_ERROR}

#: States that say nothing went wrong or nothing happened. The platform reads those from the other logs.
_ADDS_NOTHING = {"NOT_POSTED", "NONE", "NOT_SETTLED", "HEALTHY", "OK", "CONNECTED"}
#: The order things happen in, for records whose log has no time.
_USUAL_ORDER = {Service.POLICY: 0, Service.PAYMENT: 1, Service.PROCESSOR: 2, Service.DATABASE: 3, Service.LEDGER: 4, Service.SETTLEMENT: 5, Service.BATCH: 6}

_CLOCK = re.compile(r"^\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?$")
_CARD = re.compile(r"\b\d(?:[ -]?\d){12,18}\b")


class ImportProblem(BaseModel):
    record: int
    reason: str


class ImportPreview(BaseModel):
    records: int
    events: list[PaymentEvent]
    problems: list[ImportProblem]
    notes: list[str]


class _Unreadable(Exception):
    pass


def read_logs(text: str, *, on: date) -> ImportPreview:
    """Parse pasted or uploaded logs. `on` is the date for records that only give a time of day."""
    problems: list[ImportProblem] = []
    drafts: list[dict] = []
    seen: set[str] = set()
    ignored = undated = repeated = count = 0
    for number, record in _records(text):
        count += 1
        if count > MAX_RECORDS:
            problems.append(ImportProblem(record=number, reason=f"Only the first {MAX_RECORDS:,} records were read."))
            break
        try:
            if isinstance(record, _Unreadable):
                raise record
            found = _read(record, on)
        except _Unreadable as error:
            problems.append(ImportProblem(record=number, reason=str(error)))
            continue
        ignored += not found
        for part, draft in enumerate(found):
            draft.setdefault("event_id", _event_id(record, part))
            if str(draft["event_id"]) in seen:
                repeated += 1
                continue
            seen.add(str(draft["event_id"]))
            undated += draft["timestamp"] is None
            drafts.append({**draft, "record": number})

    _fill_missing_times(drafts, on)
    events: list[PaymentEvent] = []
    for draft in drafts:
        number = draft.pop("record")
        try:
            event = PaymentEvent(**draft)
        except ValidationError as error:
            first = error.errors(include_url=False)[0]
            field = ".".join(map(str, first["loc"]))
            problems.append(ImportProblem(record=number, reason=f"{field}: {first['msg']}."))
        else:
            events.append(event)

    notes = []
    if undated:
        notes.append(f"{plural(undated, 'record')} had no time. Each was placed just after the last known event of its payment.")
    if ignored:
        notes.append(f"{plural(ignored, 'record')} added nothing, such as a ledger that reports no entry. That is worked out from the other logs.")
    if repeated:
        notes.append(f"{plural(repeated, 'exact repeat')} counted once.")
    ordered = sorted(events, key=lambda event: (event.timestamp, event.event_id))
    return ImportPreview(records=count, events=ordered, problems=problems, notes=notes)


def _records(text: str) -> Iterator[tuple[int, dict | _Unreadable]]:
    text = text.strip().removeprefix("\ufeff")
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        for number, line in enumerate((line for line in text.splitlines() if line.strip()), start=1):
            try:
                yield number, _as_record(json.loads(line.strip().rstrip(",")))
            except json.JSONDecodeError:
                yield number, _Unreadable("This line is not valid JSON.")
        return
    if isinstance(parsed, dict) and parsed and all(isinstance(value, list) for value in parsed.values()):
        parsed = [record for stream in parsed.values() for record in stream]
    for number, record in enumerate(parsed if isinstance(parsed, list) else [parsed], start=1):
        yield number, _as_record(record)


def _as_record(value: object) -> dict | _Unreadable:
    return value if isinstance(value, dict) else _Unreadable("A record must be a JSON object.")


def _read(record: dict, on: date) -> list[dict]:
    if any(_looks_like_a_card(value) for value in record.values()):
        raise _Unreadable("It contains what looks like a card number, so it was refused.")
    if record.get("synthetic") is False:
        raise _Unreadable("It is marked as real data. Only synthetic records are accepted.")
    if "event_type" in record:
        return [{**record, "timestamp": _time(record.get("timestamp"), on), "synthetic": True}]

    if not any(record.get(key) for key in ("transaction_id", "trace_id", "idempotency_key", "processor_reference", "processor_ref", "batch_id")):
        raise _Unreadable("It has no identifier to link it to a payment.")
    shared = {
        "timestamp": _time(record.get("timestamp"), on),
        "transaction_id": record.get("transaction_id"),
        "trace_id": record.get("trace_id"),
        "idempotency_key": record.get("idempotency_key"),
        "batch_id": record.get("batch_id"),
        "processor_ref": record.get("processor_reference") or record.get("processor_ref"),
        "amount_minor": _amount(record),
        "currency": record.get("currency"),
        "resource": record.get("resource") or record.get("gateway"),
        "reason_code": record.get("reason_code") or record.get("error_code"),
        "synthetic": True,
    }

    def draft(service: Service, kind: E, message: str, **changes) -> dict:
        return {**shared, "service": service, "event_type": kind, "message": message, **changes}

    found: list[dict] = []
    recognised = False
    for field, kinds, service in (
        ("ledger_status", _LEDGER, Service.LEDGER),
        ("settlement_status", _SETTLEMENT, Service.SETTLEMENT),
        ("database_status", _DATABASE, Service.DATABASE),
        ("processor_status", _PROCESSOR, Service.PROCESSOR),
        ("payment_status", _PAYMENT, Service.PAYMENT),
    ):
        if (state := _state(record, field)) is not None:
            recognised = True
            if state not in _ADDS_NOTHING:
                found.append(draft(service, _kind(state, kinds, field), _sentence(field, state)))

    if (state := _state(record, "job_status")) is not None:
        recognised = True
        if not record.get("batch_id"):
            raise _Unreadable("job_status needs a batch_id.")
        # A batch's outcome is about the whole batch, so it is not pinned on one payment.
        found.append(
            draft(Service.BATCH, _kind(state, _JOB, "job_status"), _sentence("batch", state), transaction_id=None,
                  trace_id=None, idempotency_key=None, processor_ref=None, amount_minor=None, currency=None)
        )

    if "retry_allowed" in record or "retry_limit" in record:
        recognised = True
        allowed, limit = record.get("retry_allowed"), record.get("retry_limit")
        found.append(
            draft(Service.POLICY, E.POLICY_RECORDED, f"Retry limit {limit}, retry allowed: {allowed}",
                  retry_allowed=allowed, retry_limit=limit)
        )

    if (state := _state(record, "status")) is not None:
        recognised = True
        from_processor = "attempt" not in record and (
            shared["processor_ref"] or state in _PROCESSOR and state not in _PAYMENT
        )
        if from_processor:
            found.append(draft(Service.PROCESSOR, _kind(state, _PROCESSOR, "status"), _sentence("processor", state)))
        else:
            kind = _kind(state, _PAYMENT, "status")
            service = Service.RETRY if kind is E.RETRY_ATTEMPTED else Service.PAYMENT
            found.append(draft(service, kind, _sentence("payment", state), attempt=record.get("attempt")))
    if not recognised:
        raise _Unreadable("None of its fields match a known log source.")
    return found


def _state(record: dict, field: str) -> str | None:
    value = record.get(field)
    return None if value is None else str(value).strip().upper().replace(" ", "_").replace("-", "_")


def _kind(state: str, kinds: dict[str, E], field: str) -> E:
    if state not in kinds:
        raise _Unreadable(f"{field} \"{state[:40]}\" is not a known value. Known: {', '.join(kinds)}.")
    return kinds[state]


def _sentence(subject: str, state: str) -> str:
    return f"{subject.replace('_status', '').capitalize()} reported {state.replace('_', ' ').lower()}"


def _amount(record: dict) -> int | None:
    if record.get("amount_minor") is not None:
        return record["amount_minor"]
    try:
        return None if record.get("amount") is None else round(float(record["amount"]) * 100)
    except (TypeError, ValueError, OverflowError):
        raise _Unreadable("amount is not a number.") from None


def _time(value: object, on: date) -> datetime | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    try:
        if _CLOCK.match(text):
            return datetime.combine(on, time.fromisoformat(text.zfill(8) if text.count(":") == 2 and "." not in text else text), UTC)
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise _Unreadable(f"timestamp \"{text[:40]}\" is not a time.") from None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _fill_missing_times(drafts: list[dict], on: date) -> None:
    """Place records without a time just after the last timed event of the same payment or batch."""
    latest: dict[str, datetime] = {}
    known = [draft["timestamp"] for draft in drafts if draft["timestamp"]]
    for draft in drafts:
        for key in (draft.get("transaction_id"), draft.get("batch_id")):
            if key and draft["timestamp"]:
                latest[key] = max(latest.get(key, draft["timestamp"]), draft["timestamp"])
    fallback = max(known, default=datetime.combine(on, time(), UTC))
    missing = [draft for draft in drafts if draft["timestamp"] is None]
    for draft in sorted(missing, key=lambda d: _USUAL_ORDER.get(d.get("service"), 9)):
        key = draft.get("transaction_id") or draft.get("batch_id") or ""
        latest[key] = latest.get(key, fallback) + timedelta(seconds=1)
        draft["timestamp"] = latest[key]


def _event_id(record: dict, part: int) -> str:
    """The same record always gets the same ID, so importing a file twice adds nothing."""
    canonical = json.dumps(record, sort_keys=True, default=str)
    return f"imp_{hashlib.sha256(canonical.encode()).hexdigest()[:16]}_{part}"


def _looks_like_a_card(value: object) -> bool:
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        return False
    for match in _CARD.finditer(str(value)):
        digits = [int(character) for character in match.group() if character.isdigit()]
        doubled = [sum(divmod(digit * 2, 10)) for digit in digits[-2::-2]]
        if (sum(digits[-1::-2]) + sum(doubled)) % 10 == 0:
            return True
    return False
