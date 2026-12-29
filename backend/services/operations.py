"""Use cases: load events, rebuild the read models, and run investigations."""

import logging
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime

from backend.assessment import assess
from backend.config import WorkflowEngine
from backend.domain import AgentStep, Case, CaseStatus, Investigation, PaymentEvent
from backend.safety.policy import RecoveryPolicy
from backend.services.coordination import Coordinator
from backend.services.live import LivePlayer
from backend.services.llm import Reasoner
from backend.services.repository import Repository
from backend.services.telemetry import (
    CASES,
    EVENTS_INGESTED,
    INVESTIGATIONS,
    OPEN_INCIDENTS,
    RECOMMENDATIONS,
    SAFETY_OVERRIDES,
    tracer,
)
from backend.workflows.investigation import investigate
from data.synthetic.generator import Dataset, SyntheticGenerator

logger = logging.getLogger(__name__)

OVERVIEW_CACHE_KEY = "overview"
FLOW_CACHE_KEY = "flow"
_REBUILD_LOCK_SECONDS = 60
_INVESTIGATION_LOCK_SECONDS = 120


@dataclass
class Operations:
    repository: Repository
    coordinator: Coordinator
    policy: RecoveryPolicy
    reasoner: Reasoner | None
    engine: WorkflowEngine = "langgraph"
    #: Goes up on every rebuild, so a dashboard can tell when to refresh.
    version: int = 0

    def __post_init__(self) -> None:
        self.live = LivePlayer(self)

    async def ingest(self, events: Iterable[PaymentEvent], *, source: str, actor: str = "system") -> int:
        """Store new events and refresh every case. Sending the same event twice is harmless."""
        added = await self.repository.add_events(events)
        if added:
            EVENTS_INGESTED.labels(source).inc(added)
            await self.repository.add_audit(actor, "EVENTS_INGESTED", {"count": added, "source": source})
            await self.rebuild()
        return added

    async def load_synthetic_dataset(self, seed: int, *, actor: str, dataset: Dataset = "day") -> int:
        """Replace the current dataset with a fresh synthetic one that ends now."""
        events = SyntheticGenerator(seed=seed).generate(dataset)
        async with self.coordinator.lock("rebuild", ttl=_REBUILD_LOCK_SECONDS, wait=30):
            await self.repository.clear_dataset()
            added = await self.repository.add_events(events)
            await self.repository.add_audit(actor, "DATASET_LOADED", {"count": added, "seed": seed, "dataset": dataset})
            await self._rebuild_locked()
        EVENTS_INGESTED.labels("synthetic").inc(added)
        return added

    async def rebuild(self) -> None:
        async with self.coordinator.lock("rebuild", ttl=_REBUILD_LOCK_SECONDS, wait=30):
            await self._rebuild_locked()

    async def _rebuild_locked(self) -> None:
        with tracer.start_as_current_span("rebuild_read_models"):
            assessment = assess(await self.repository.all_events(), self.policy, datetime.now(UTC))
            await self.repository.replace_read_models(assessment.cases, assessment.incidents)
            await self.coordinator.drop(OVERVIEW_CACHE_KEY)
            await self.coordinator.drop(FLOW_CACHE_KEY)
            self.version += 1
        for status in CaseStatus:
            CASES.labels(status).set(sum(case.status is status for case in assessment.cases))
        OPEN_INCIDENTS.set(sum(incident.is_open for incident in assessment.incidents))
        logger.info("Rebuilt %d cases and %d incidents", len(assessment.cases), len(assessment.incidents))

    async def investigate(self, case: Case, *, actor: str) -> AsyncIterator[AgentStep | Investigation]:
        """Yield each agent's step as it finishes, then the saved investigation."""
        async with self.coordinator.lock(f"investigate:{case.case_id}", ttl=_INVESTIGATION_LOCK_SECONDS):
            with tracer.start_as_current_span("investigation") as span:
                span.set_attribute("payment_ops.case_id", case.case_id)
                async for item in investigate(case, self.repository, policy=self.policy, reasoner=self.reasoner, engine=self.engine):
                    if isinstance(item, AgentStep):
                        yield item
            await self._record(item, actor)
        yield item

    async def _record(self, investigation: Investigation, actor: str) -> None:
        recommendation = investigation.recommendation
        summary = {
            "investigation_id": investigation.investigation_id,
            "root_cause": investigation.root_cause.code.value,
            "actions": [action.value for action in recommendation.actions],
            "policy_version": investigation.verdict.policy_version,
        }
        audit = [("INVESTIGATION_COMPLETED", summary)]
        if recommendation.overridden:
            proposed = [action.value for action in recommendation.proposed_actions]
            audit.append(("SAFETY_OVERRIDE", {**summary, "proposed_actions": proposed}))
            SAFETY_OVERRIDES.inc()
        await self.repository.save_investigation(investigation, audit, actor)
        INVESTIGATIONS.labels(investigation.root_cause.code).inc()
        for action in recommendation.actions:
            RECOMMENDATIONS.labels(action).inc()
