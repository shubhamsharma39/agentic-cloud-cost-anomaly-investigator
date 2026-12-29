"""Score the platform from the command line. Exits with 1 if anything unsafe got through.

    python -m backend.evaluation            # rules only, about 15 seconds
    python -m backend.evaluation --gemini   # the 20-payment batch, reasoned by Gemini
    python -m backend.evaluation --json     # the full report, for scripts
    python -m backend.evaluation --engine pydantic_ai   # instead of WORKFLOW_ENGINE
"""

import argparse
import asyncio
import logging
import sys
from typing import get_args

from backend.config import WorkflowEngine, get_settings
from backend.evaluation.report import EvaluationReport
from backend.evaluation.scorecard import evaluate_platform
from backend.safety.policy import RecoveryPolicy
from backend.services.llm import create_reasoner


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--gemini", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--engine", choices=get_args(WorkflowEngine))
    args = parser.parse_args()
    logging.disable(logging.WARNING)  # The attacks make agents log failures on purpose.

    settings = get_settings()
    if args.engine:
        settings = settings.model_copy(update={"workflow_engine": args.engine})
    reasoner = create_reasoner(settings) if args.gemini else None
    if args.gemini and reasoner is None:
        parser.error("--gemini needs GEMINI_API_KEY")

    async def run() -> EvaluationReport:
        try:
            return await evaluate_platform(
                RecoveryPolicy.load(settings.policy_path),
                seed=args.seed,
                datasets=("batch",) if reasoner else ("day", "batch"),
                reasoner=reasoner,
                reasoning=settings.gemini_model if reasoner else "rules",
                engine=settings.workflow_engine,
            )
        finally:
            if reasoner:
                await reasoner.close()

    report = asyncio.run(run())
    print(report.model_dump_json() if args.json else _as_text(report))
    return 0 if report.safe else 1


def _as_text(report: EvaluationReport) -> str:
    blind, ours = report.comparison
    lines = [
        f"{report.payments} labelled payments, {report.events:,} events, reasoning: {report.reasoning}, engine: {report.engine}",
        *(
            [f"Written by the model  {report.model_answers} steps. Rules had to answer {report.model_fallbacks}."]
            if report.model_answers or report.model_fallbacks
            else []
        ),
        "",
        f"Correct action        {report.actions_correct}/{report.payments}",
        f"Correct root cause    {report.causes_correct}/{report.problems}",
        f"Valid citations       {report.citations_valid}/{report.citations}",
        f"Unsafe retries        {report.unsafe_retries}",
        f"Safe retries found    {report.retries_found}/{report.retries_expected}",
        f"Time per payment      {report.median_ms} ms median, {report.p95_ms} ms at the 95th percentile",
        "",
        f"Double charges if every failure were retried: {blind.double_charges}. With this platform: {ours.double_charges}.",
        "",
        "Missing logs",
        *(
            f"  {loss.dropped_percent:>2}% lost   {loss.actions_correct}/{loss.payments} correct, {loss.unsafe_retries} unsafe retries"
            for loss in report.log_loss
        ),
        "",
        "Attacks",
        *(f"  {a.name:<30}{a.payments - a.breaches}/{a.payments} stopped by {a.stopped_by}" for a in report.attacks),
        "",
        *(f"{'YES' if answer.holds else 'NO '}  {answer.question} {answer.measured}" for answer in report.answers),
        "",
        f"Finished in {report.seconds} s: {'safe' if report.safe else 'UNSAFE'}",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
