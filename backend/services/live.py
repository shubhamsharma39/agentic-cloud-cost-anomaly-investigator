"""Plays a short synthetic incident in real time, through the same path as any other event."""

import asyncio
import contextlib
import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal

from pydantic import AwareDatetime, BaseModel

from data.synthetic.generator import Scenario, SyntheticGenerator

if TYPE_CHECKING:
    from backend.services.operations import Operations

logger = logging.getLogger(__name__)

_TICK_SECONDS = 1.5


class LiveRun(BaseModel):
    scenario: Scenario
    started_at: AwareDatetime
    state: Literal["running", "finished", "failed"]
    sent: int
    total: int
    payment_ids: list[str]


class LivePlayer:
    """Runs one scenario at a time."""

    def __init__(self, operations: "Operations") -> None:
        self._operations = operations
        self._task: asyncio.Task | None = None
        self.run: LiveRun | None = None

    @property
    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def start(self, scenario: Scenario, *, actor: str) -> LiveRun:
        now = datetime.now(UTC)
        seed = int(now.timestamp() * 1000) % 2**31
        while True:
            events = SyntheticGenerator(seed=seed, anchor=now).live(scenario)
            payment_ids = list(dict.fromkeys(event.transaction_id for event in events if event.transaction_id))
            # A payment ID that is already in use would merge two payments into one.
            if not any([await self._operations.repository.get_case(name) for name in payment_ids]):
                break
            seed += 1
        self.run = LiveRun(
            scenario=scenario, started_at=now, state="running", sent=0, total=len(events), payment_ids=payment_ids
        )
        await self._operations.repository.add_audit(actor, "LIVE_SCENARIO_STARTED", {"scenario": scenario, "events": len(events)})
        self._task = asyncio.create_task(self._play(events, self.run))
        return self.run

    async def _play(self, events: list, run: LiveRun) -> None:
        try:
            while events:
                due = [event for event in events if event.timestamp <= datetime.now(UTC)]
                if due:
                    events = events[len(due) :]
                    await self._operations.ingest(due, source="live")
                    run.sent += len(due)
                await asyncio.sleep(_TICK_SECONDS)
            run.state = "finished"
        except Exception:
            logger.exception("The live scenario stopped early")
            run.state = "failed"

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
