"""Files an operator can take away: a case brief and the audit log."""

import csv
import io
import json

from backend.api.schemas import CaseDetail
from backend.domain import AuditEntry, Investigation
from backend.text import action_words, money, words


def case_brief(detail: CaseDetail) -> str:
    """One payment as Markdown, ready to attach to a ticket."""
    case, snapshot = detail.case, detail.case.snapshot
    latest: Investigation | None = detail.investigations[0] if detail.investigations else None
    known = snapshot.amount_minor is not None and snapshot.currency
    lines = [
        f"# {case.case_id}",
        "",
        "Synthetic data. This platform recommends and never executes.",
        "",
        f"- Amount: {money(snapshot.amount_minor, snapshot.currency) if known else 'unknown'}",
        f"- Status: {words(case.status)}",
        f"- Priority: {case.priority.level}" + "".join(f"\n  - {f.label} ({f.points:+d})" for f in case.priority.factors),
        f"- Safety verdict: **{action_words(case.verdict.actions)}**, policy {case.verdict.policy_version}",
        "",
        case.verdict.reason,
    ]
    if detail.incident:
        lines += ["", f"Part of {detail.incident.incident_id}: {detail.incident.title} on {detail.incident.resource}."]
    if latest:
        lines += [
            "", "## Root cause", "", f"{latest.root_cause.summary}", "",
            f"{words(latest.root_cause.code).capitalize()}, {latest.root_cause.confidence} confidence, by {latest.root_cause.source}.",
            f"Evidence: {', '.join(f'`{i}`' for i in latest.root_cause.evidence_event_ids)}",
            "", "## Next steps", "", *(f"{n}. {step}" for n, step in enumerate(latest.recommendation.next_steps, start=1)),
        ]
    lines += ["", "## Safety checks", "", "| Check | Result | Detail |", "| --- | --- | --- |"]
    lines += [f"| {c.label} | {'pass' if c.passed else 'FAIL'} | {_cell(c.detail)} |" for c in case.verdict.checks]
    lines += ["", "## Records", "", "| System | State | Reference |", "| --- | --- | --- |"]
    lines += [f"| {r.system} | {words(r.state)} | {r.reference or ''} |" for r in case.reconciliation.records]
    lines += ["", "## Timeline", "", "| Time (UTC) | Service | Event | Event ID |", "| --- | --- | --- | --- |"]
    lines += [
        f"| {e.timestamp:%Y-%m-%d %H:%M:%S.%f}"[:-3] + f" | {e.service} | {_cell(e.title)} | `{e.event_id}` |" for e in detail.timeline
    ]
    if detail.reviews:
        lines += ["", "## Reviews", ""]
        lines += [f"- {r.created_at:%Y-%m-%d %H:%M} {_cell(r.reviewer)}: {words(r.decision)}. {_cell(r.note)}" for r in detail.reviews]
    return "\n".join(lines) + "\n"


def audit_csv(entries: list[AuditEntry]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["audit_id", "created_at", "actor", "action", "case_id", "detail"])
    for entry in entries:
        writer.writerow(
            [entry.audit_id, entry.created_at.isoformat(), _safe(entry.actor), entry.action, entry.case_id or "",
             json.dumps(entry.detail, ensure_ascii=False)]
        )
    return buffer.getvalue()


def _safe(text: str) -> str:
    """Stop a spreadsheet from running typed text as a formula."""
    return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")
