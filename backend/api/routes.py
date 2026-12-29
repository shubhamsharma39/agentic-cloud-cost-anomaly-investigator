"""HTTP routes. Nothing here can execute a payment, refund, or ledger entry."""

import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from statistics import median, quantiles
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import PlainTextResponse, StreamingResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from backend.agents.copilot import CopilotAnswer, ask
from backend.api.exports import audit_csv, case_brief
from backend.api.flow import build_flow
from backend.api.overview import build_overview, group_by_action
from backend.api.schemas import (
    CaseDetail,
    CasePage,
    CaseSummary,
    ComponentHealth,
    DatasetRequest,
    ErrorMessage,
    EvaluationPage,
    Flow,
    Health,
    ImportReport,
    ImportRequest,
    IncidentDetail,
    IngestRequest,
    IngestResult,
    LiveRequest,
    Overview,
    Pilot,
    Pulse,
    Question,
    ReviewRequest,
    StepMessage,
)
from backend.assessment import assess
from backend.auth.access import CurrentUser, requires
from backend.auth.users import Permission
from backend.config import Settings
from backend.correlation.engine import correlate
from backend.correlation.timeline import reconstruct
from backend.domain import (
    AuditEntry,
    Case,
    CaseStatus,
    Incident,
    Investigation,
    RecoveryAction,
    Review,
    RootCauseCode,
)
from backend.evaluation.report import EvaluationReport
from backend.safety.policy import RecoveryPolicy
from backend.services.coordination import Busy
from backend.services.evaluator import EvaluationFailed, run_evaluation
from backend.services.live import LiveRun
from backend.services.log_import import ImportPreview, read_logs
from backend.services.operations import FLOW_CACHE_KEY, OVERVIEW_CACHE_KEY, Operations
from backend.services.repository import CaseFilter, Order
from backend.services.simulator import SimulationRequest, SimulationResult, simulate
from backend.workflows.investigation import surrounding_infrastructure

router = APIRouter()
# Every route belongs to exactly one of these, and so needs exactly one permission.
viewing = APIRouter(prefix="/api", dependencies=[requires(Permission.VIEW)])
deciding = APIRouter(prefix="/api", dependencies=[requires(Permission.DECIDE)])
managing = APIRouter(prefix="/api", dependencies=[requires(Permission.MANAGE)])
auditing = APIRouter(prefix="/api", dependencies=[requires(Permission.AUDIT)])

_CACHE_SECONDS = 5


def get_operations(request: Request) -> Operations:
    return request.app.state.operations


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


Ops = Annotated[Operations, Depends(get_operations)]
AppSettings = Annotated[Settings, Depends(get_app_settings)]


async def load_case(case_id: str, operations: Ops) -> Case:
    case = await operations.repository.get_case(case_id)
    if case is None:
        raise HTTPException(404, f"No payment with ID {case_id}")
    return case


FoundCase = Annotated[Case, Depends(load_case)]


# --- Service endpoints ----------------------------------------------------------------------------


@router.get("/health")
async def health(operations: Ops, settings: AppSettings, response: Response) -> Health:
    """Gemini failing does not make the service unhealthy, because the rules take over."""

    async def probe(check, name: str) -> ComponentHealth:
        try:
            await check()
            return ComponentHealth(ok=True, detail=name)
        except Exception as error:
            return ComponentHealth(ok=False, detail=f"{name}: {type(error).__name__}")

    database = await probe(operations.repository.ping, settings.database_url.split("+")[0].split(":")[0])
    coordination = await probe(operations.coordinator.ping, operations.coordinator.name)
    healthy = database.ok and coordination.ok
    response.status_code = 200 if healthy else 503
    return Health(
        ok=healthy,
        database=database,
        coordination=coordination,
        reasoning=_reasoning_health(operations),
        streaming=ComponentHealth(ok=True, detail="kafka" if settings.kafka_bootstrap_servers else "off"),
    )


def _reasoning_health(operations: Operations) -> ComponentHealth:
    if operations.reasoner is None:
        return ComponentHealth(ok=True, detail="rules")
    status = operations.reasoner.status
    notes = {"unused": " (not called yet)", "working": "", "failing": f": {status.problem}"}
    return ComponentHealth(ok=status.state != "failing", detail=status.model + notes[status.state])


@router.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


# --- Reading --------------------------------------------------------------------------------------


@viewing.get("/overview")
async def overview(operations: Ops) -> Overview:
    if cached := await operations.coordinator.get(OVERVIEW_CACHE_KEY):
        return Overview.model_validate(cached)
    result = await build_overview(operations.repository)
    await operations.coordinator.put(
        OVERVIEW_CACHE_KEY, result.model_dump(mode="json"), ttl=_CACHE_SECONDS
    )
    return result


@viewing.get("/flow")
async def flow(operations: Ops) -> Flow:
    """Every payment's place on the route from merchant to settlement."""
    if cached := await operations.coordinator.get(FLOW_CACHE_KEY):
        return Flow.model_validate(cached)
    result = await build_flow(operations.repository)
    await operations.coordinator.put(FLOW_CACHE_KEY, result.model_dump(mode="json"), ttl=_CACHE_SECONDS)
    return result


@viewing.get("/transactions")
async def list_transactions(
    operations: Ops,
    status: CaseStatus | None = None,
    action: RecoveryAction | None = None,
    needs_attention: bool | None = None,
    incident_id: str | None = None,
    batch_id: str | None = None,
    cause: RootCauseCode | None = None,
    priority: Literal["high", "medium", "low"] | None = None,
    order: Order = "newest",
    q: Annotated[str | None, Query(max_length=128)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> CasePage:
    where = CaseFilter(status, action, needs_attention, incident_id, batch_id, cause, priority, q)
    cases, total = await operations.repository.list_cases(where, limit=limit, offset=offset, order=order)
    return CasePage(items=[CaseSummary.of(case) for case in cases], total=total, limit=limit, offset=offset)


@viewing.get("/transactions/{case_id}")
async def get_transaction(case: FoundCase, operations: Ops) -> CaseDetail:
    repository = operations.repository
    events = await repository.events_by_id(case.event_ids)
    transaction = next(t for t in correlate(events) if t.case_id == case.case_id)
    context = await surrounding_infrastructure(case, repository)
    return CaseDetail(
        case=case,
        timeline=reconstruct(transaction.events, context),
        links=transaction.links,
        events=[*transaction.events, *context],
        incident=await repository.get_incident(case.incident_id) if case.incident_id else None,
        investigations=await repository.list_investigations(case.case_id),
        reviews=await repository.list_reviews(case.case_id),
    )


@viewing.get("/transactions/{case_id}/brief", response_class=PlainTextResponse)
async def get_brief(case: FoundCase, operations: Ops) -> PlainTextResponse:
    """The case as a Markdown file, ready to attach to a ticket."""
    text = case_brief(await get_transaction(case, operations))
    return PlainTextResponse(text, media_type="text/markdown; charset=utf-8", headers=_download(f"{case.case_id}.md"))


@viewing.get("/incidents")
async def list_incidents(operations: Ops) -> list[Incident]:
    return await operations.repository.list_incidents()


@viewing.get("/incidents/{incident_id}")
async def get_incident(incident_id: str, operations: Ops) -> IncidentDetail:
    repository = operations.repository
    incident = await repository.get_incident(incident_id)
    if incident is None:
        raise HTTPException(404, f"No incident with ID {incident_id}")
    cases, _ = await repository.list_cases(CaseFilter(incident_id=incident_id), limit=200, offset=0)
    rows = [row for row in await repository.case_facts() if row.incident_id == incident_id]
    return IncidentDetail(
        incident=incident,
        evidence=await repository.events_by_id(incident.evidence_event_ids[:20]),
        action_groups=group_by_action(rows),
        cases=[CaseSummary.of(case) for case in cases],
    )


@auditing.get("/audit")
async def list_audit(
    operations: Ops,
    case_id: str | None = None,
    action: Annotated[str | None, Query(max_length=48)] = None,
    before: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[AuditEntry]:
    return await operations.repository.list_audit(case_id=case_id, action=action, before=before, limit=limit)


@auditing.get("/audit/export")
async def export_audit(operations: Ops) -> Response:
    """The newest 10,000 audit entries as CSV."""
    entries = await operations.repository.list_audit(limit=10_000)
    return Response(audit_csv(entries), media_type="text/csv; charset=utf-8", headers=_download("audit-log.csv"))


@viewing.get("/pulse")
async def pulse(operations: Ops) -> Pulse:
    return Pulse(version=operations.version, live=operations.live.run)


@viewing.get("/evaluation")
async def get_evaluation(operations: Ops) -> EvaluationPage:
    """The last evaluation, and what has been measured on this installation."""
    repository = operations.repository
    times = await repository.investigation_times()
    durations = [ms for _, ms in times]
    exceptions = {row.case_id for row in await repository.case_facts() if row.needs_attention}
    reviewed = exceptions & await repository.reviewed_case_ids()
    return EvaluationPage(
        report=await repository.latest_evaluation(operations.policy.version),
        pilot=Pilot(
            investigations=len(times),
            payments_investigated=len({case_id for case_id, _ in times}),
            median_ms=round(median(durations), 1) if durations else None,
            p95_ms=round(quantiles(durations, n=20)[-1], 1) if len(durations) > 1 else None,
            exceptions=len(exceptions),
            reviewed=len(reviewed),
            backlog=len(exceptions - reviewed),
        ),
        gemini=operations.reasoner.status if operations.reasoner else None,
    )


@viewing.get("/policy")
async def get_policy(operations: Ops) -> RecoveryPolicy:
    return operations.policy


# --- Acting ---------------------------------------------------------------------------------------


@deciding.post("/transactions/{case_id}/investigate")
async def investigate(case: FoundCase, operations: Ops, user: CurrentUser) -> Investigation:
    result = [item async for item in operations.investigate(case, actor=user.label)][-1]
    assert isinstance(result, Investigation)
    return result


@deciding.post("/transactions/{case_id}/investigate/stream")
async def investigate_stream(case: FoundCase, operations: Ops, user: CurrentUser) -> StreamingResponse:
    """Server-sent events: one `step` per agent, then one `investigation`, or an `error`."""

    async def messages() -> AsyncIterator[str]:
        try:
            async for item in operations.investigate(case, actor=user.label):
                if isinstance(item, Investigation):
                    yield f'data: {{"type":"investigation","investigation":{item.model_dump_json()}}}\n\n'
                else:
                    yield f"data: {StepMessage(step=item.model_dump(mode='json')).model_dump_json()}\n\n"
        except Busy:
            yield f"data: {ErrorMessage(message='This payment is already being investigated.').model_dump_json()}\n\n"

    return StreamingResponse(
        messages(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@deciding.post("/transactions/{case_id}/reviews", status_code=201)
async def add_review(case: FoundCase, body: ReviewRequest, operations: Ops, user: CurrentUser) -> Review:
    """Record a person's decision. It is written to the audit log and changes nothing else."""
    review = Review(
        case_id=case.case_id,
        decision=body.decision,
        reviewer=user.label,
        note=body.note.strip(),
        created_at=datetime.now(UTC),
    )
    await operations.repository.add_review(review, subject=user.subject)
    return review


@managing.post("/events", status_code=202)
async def ingest_events(body: IngestRequest, operations: Ops, user: CurrentUser) -> IngestResult:
    added = await operations.ingest(body.events, source="api", actor=user.label)
    return IngestResult(received=len(body.events), added=added)


@managing.post("/synthetic/dataset", status_code=201)
async def load_dataset(
    body: DatasetRequest, operations: Ops, settings: AppSettings, user: CurrentUser
) -> IngestResult:
    """Replace all data with a fresh synthetic dataset."""
    seed = settings.synthetic_seed if body.seed is None else body.seed
    if operations.live.is_running:
        raise HTTPException(409, "A live scenario is running. Wait for it to finish.")
    added = await operations.load_synthetic_dataset(seed, actor=user.label, dataset=body.dataset)
    return IngestResult(received=added, added=added)


@managing.post("/import/preview")
async def preview_import(body: ImportRequest, operations: Ops) -> ImportReport:
    """Read raw logs and show what they would add, without storing anything."""
    return _import_report(read_logs(body.text, on=body.on or datetime.now(UTC).date()), operations.policy, added=0)


@managing.post("/import", status_code=201)
async def import_logs(body: ImportRequest, operations: Ops, user: CurrentUser) -> ImportReport:
    """Store the readable records. Importing the same file twice adds nothing."""
    logs = read_logs(body.text, on=body.on or datetime.now(UTC).date())
    if not logs.events:
        raise HTTPException(422, "None of these records could be read.")
    added = await operations.ingest(logs.events, source="import", actor=user.label)
    return _import_report(logs, operations.policy, added=added)


def _import_report(logs: ImportPreview, policy: RecoveryPolicy, *, added: int) -> ImportReport:
    cases = assess(logs.events, policy, datetime.now(UTC)).cases
    cases.sort(key=lambda case: -case.priority.score)
    return ImportReport(
        records=logs.records, events=len(logs.events), added=added, problems=logs.problems[:100], notes=logs.notes,
        payments=[CaseSummary.of(case) for case in cases[:200]],
    )


@managing.post("/live", status_code=202)
async def start_live(body: LiveRequest, operations: Ops, user: CurrentUser) -> LiveRun:
    """Play a short synthetic incident in real time."""
    if operations.live.is_running:
        raise HTTPException(409, "A live scenario is already running.")
    return await operations.live.start(body.scenario, actor=user.label)


@viewing.post("/simulate")
async def run_simulation(body: SimulationRequest, operations: Ops) -> SimulationResult:
    """Show what the safety engine would decide for an imaginary payment. Nothing is stored."""
    return await simulate(body, operations.policy, operations.engine)


@viewing.post("/copilot")
async def ask_copilot(body: Question, operations: Ops) -> CopilotAnswer:
    """Answer a question about the live data. It can look things up and nothing else."""
    return await ask(body.question, body.history, operations.repository, operations.policy, operations.reasoner)


@managing.post("/evaluation")
async def evaluate_now(operations: Ops, settings: AppSettings, user: CurrentUser) -> EvaluationReport:
    """Score the platform against labelled payments and attack it. Takes under a minute."""
    try:
        return await run_evaluation(operations.coordinator, operations.repository, settings.synthetic_seed, actor=user.label)
    except EvaluationFailed as error:
        raise HTTPException(503, f"The evaluation did not finish: {error}.") from error


def _download(filename: str) -> dict[str, str]:
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", filename)
    return {"Content-Disposition": f'attachment; filename="{safe}"'}


for group in (viewing, deciding, managing, auditing):
    router.include_router(group)
