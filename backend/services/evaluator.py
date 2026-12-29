"""Runs the evaluation in its own process, so it cannot slow requests or add to the live metrics."""

import asyncio
import logging
import subprocess
import sys

from backend.config import PROJECT_ROOT
from backend.evaluation.report import EvaluationReport
from backend.services.coordination import Coordinator
from backend.services.repository import Repository

logger = logging.getLogger(__name__)

_TIMEOUT_SECONDS = 240


class EvaluationFailed(Exception):
    pass


async def run_evaluation(coordinator: Coordinator, repository: Repository, seed: int, *, actor: str) -> EvaluationReport:
    async with coordinator.lock("evaluation", ttl=_TIMEOUT_SECONDS):
        try:
            process = await asyncio.to_thread(
                subprocess.run,
                [sys.executable, "-m", "backend.evaluation", "--json", "--seed", str(seed)],
                cwd=PROJECT_ROOT, capture_output=True, timeout=_TIMEOUT_SECONDS, check=False,
            )
        except subprocess.TimeoutExpired as error:
            raise EvaluationFailed("it took too long") from error
        # Exit code 1 means the report found something unsafe. That is a result, not a failure to run.
        if process.returncode not in (0, 1) or not process.stdout.strip():
            logger.error("Evaluation failed: %s", process.stderr.decode(errors="replace")[-2000:])
            raise EvaluationFailed("it stopped early")
        report = EvaluationReport.model_validate_json(process.stdout)
        await repository.add_evaluation(report, actor=actor)
        return report
