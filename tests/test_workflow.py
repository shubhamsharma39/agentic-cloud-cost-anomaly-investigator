import asyncio
import json
from types import SimpleNamespace
from typing import get_args

import httpx
import pytest
from google.genai import types

from backend.agents.evidence_investigation import MAX_MODEL_LOOKUPS
from backend.agents.hypotheses import ROUTES
from backend.agents.recovery_recommendation import RecoveryDraft
from backend.agents.root_cause_analysis import RootCauseDraft
from backend.agents.tools import IdentifierArguments, MemorySource
from backend.config import Settings, WorkflowEngine
from backend.domain import ReasoningSource, RecoveryAction, RootCauseCode
from backend.services.llm import GeminiReasoner, LLMError, create_reasoner
from backend.services.llm_pydantic_ai import PydanticAIReasoner
from backend.workflows import investigation as workflow
from tests.conftest import NOW


class FakeReasoner:
    """Answers with fixed drafts and records what it was shown."""

    def __init__(self, cause=None, recovery=None, lookups=()):
        self._answers = {RootCauseDraft: cause, RecoveryDraft: recovery}
        self.lookups = lookups
        self.evidence = []

    async def answer(self, task, evidence, schema):
        self.evidence.append(evidence)
        answer = self._answers[schema]
        if answer is None:
            raise LLMError("unavailable")
        return schema.model_validate(answer(evidence) if callable(answer) else answer)

    async def use_tools(self, task, evidence, tools, run, *, max_calls):
        self.evidence.append(evidence)
        for name, arguments in self.lookups:
            self.evidence.append(await run(name, arguments))
        return ""


@pytest.fixture(params=get_args(WorkflowEngine))
def engine(request):
    return request.param


@pytest.fixture
def investigate(dataset, assessed, policy, engine):
    source = MemorySource(dataset, assessed.cases, assessed.incidents)

    async def run(pick, reasoner=None):
        case = next(c for c in assessed.cases if pick(c))
        async for item in workflow.investigate(case, source, policy=policy, reasoner=reasoner, now=NOW, engine=engine):
            pass
        return case, item

    return run


def is_example(case):
    return case.case_id == "TXN-500000"


def cause_draft(event_id):
    return {"code": "DB_POOL_EXHAUSTION", "scope": "infrastructure", "summary": "The pool ran out.",
            "confidence": "high", "evidence_event_ids": [event_id]}


async def test_agents_run_in_order_and_agree_with_the_stored_verdict(investigate):
    case, result = await investigate(is_example)
    assert [step.agent for step in result.steps] == [
        "event_correlation", "timeline_reconstruction", "failure_analysis", "reconciliation_analysis",
        "evidence_investigation", "root_cause_analysis", "evidence_critic",
        "safety_engine", "recovery_recommendation", "safety_enforcement",
    ]
    assert result.root_cause.code is RootCauseCode.DB_POOL_EXHAUSTION
    assert result.verdict == case.verdict
    assert result.recommendation.actions == case.verdict.actions


async def test_healthy_payments_skip_root_cause_analysis(investigate):
    _, result = await investigate(lambda c: not c.needs_attention and c.status == "COMPLETED")
    assert not {"evidence_investigation", "root_cause_analysis"} & {step.agent for step in result.steps}
    assert result.root_cause.code is RootCauseCode.NO_FAILURE


@pytest.mark.parametrize("status", ["FAILED", "UNCERTAIN", "INCONSISTENT", "DUPLICATE", "CONFLICTING", "DECLINED"])
async def test_every_problem_has_a_reviewed_cause_backed_by_the_log(investigate, dataset, status):
    _, result = await investigate(lambda c: c.status == status)
    cause = result.root_cause
    assert cause.code not in (RootCauseCode.UNKNOWN, RootCauseCode.NO_FAILURE)
    assert cause.evidence_event_ids and set(cause.evidence_event_ids) <= {e.event_id for e in dataset}
    assert result.critique.approved and all(check.passed for check in result.critique.checks)
    assert result.recommendation.next_steps


async def test_every_other_cause_is_ruled_out_with_a_reason(investigate):
    _, result = await investigate(is_example)
    verdicts = [h.verdict for h in result.hypotheses]
    assert verdicts[0] == "leading" and verdicts.count("leading") == 1
    assert {h.code for h in result.hypotheses} == {r.code for r in ROUTES}
    assert all(h.reason for h in result.hypotheses)


async def test_lookups_compare_the_failure_with_other_payments(investigate):
    _, result = await investigate(is_example)
    calls = next(s for s in result.steps if s.agent == "evidence_investigation").tool_calls
    assert {"trace_identifier", "check_resource"} <= {call.tool for call in calls}
    assert any("ledger writes on ledger-db-primary failed" in call.finding for call in calls)


async def test_model_cannot_unlock_a_retry(investigate, assessed):
    event_ids = next(c for c in assessed.cases if is_example(c)).event_ids
    reasoner = FakeReasoner(
        cause={**cause_draft(event_ids[0]), "evidence_event_ids": event_ids},
        recovery={"actions": ["RETRY"], "rationale": "Just try again.", "evidence_event_ids": event_ids[:1]},
    )
    case, result = await investigate(is_example, reasoner)
    final = result.recommendation
    assert final.overridden
    assert final.proposed_actions == [RecoveryAction.RETRY]
    assert final.actions == case.verdict.actions
    assert final.rationale == case.verdict.reason
    assert result.root_cause.source is ReasoningSource.GEMINI


async def test_answers_citing_unknown_events_are_discarded(investigate):
    reasoner = FakeReasoner(
        cause=cause_draft("evt_invented"),
        recovery={"actions": ["ESCALATE"], "rationale": "x", "evidence_event_ids": ["evt_invented"]},
    )
    case, result = await investigate(is_example, reasoner)
    assert result.root_cause.source is ReasoningSource.RULES
    assert result.recommendation.actions == case.verdict.actions
    assert result.critique.approved and result.critique.rejected_answers == 2
    assert "Discarded Gemini's explanation" in [s for s in result.steps if s.agent == "evidence_critic"][-1].summary


async def test_a_rejected_explanation_can_be_corrected_once(investigate, assessed):
    good = next(c for c in assessed.cases if is_example(c)).event_ids

    def cause(evidence):
        if "rejected_because" not in evidence:
            return cause_draft("evt_invented")
        return {**cause_draft(good[0]), "evidence_event_ids": good}

    _, result = await investigate(is_example, FakeReasoner(cause=cause))
    assert result.root_cause.source is ReasoningSource.GEMINI
    assert result.critique.approved and result.critique.rejected_answers == 1
    assert [s.agent for s in result.steps].count("root_cause_analysis") == 2


@pytest.mark.parametrize(
    "change",
    [{"summary": "The processor reversed PR-ZZZZ9999."}, {"code": "ISSUER_DECLINE"}, {"scope": "transaction"}],
    ids=["invented reference", "cause the evidence rules out", "shared incident called a single failure"],
)
async def test_the_critic_rejects_claims_the_evidence_does_not_support(investigate, assessed, change):
    good = next(c for c in assessed.cases if is_example(c)).event_ids
    reasoner = FakeReasoner(cause={**cause_draft(good[0]), "evidence_event_ids": good, **change})
    _, result = await investigate(is_example, reasoner)
    assert result.root_cause.source is ReasoningSource.RULES
    assert "ZZZZ" not in result.root_cause.summary


async def test_a_model_cannot_call_unknown_tools_or_exceed_its_budget(investigate):
    lookups = [("refund", {"value": "all"}), *(("trace_identifier", {"value": f"PR-{n}"}) for n in range(20))]
    _, result = await investigate(is_example, FakeReasoner(lookups=lookups))
    calls = next(s for s in result.steps if s.agent == "evidence_investigation").tool_calls
    asked = [call for call in calls if call.requested_by is ReasoningSource.GEMINI]
    assert len(asked) <= MAX_MODEL_LOOKUPS
    assert "refund" not in {call.tool for call in calls}


async def test_investigation_completes_when_the_model_is_down(investigate):
    case, result = await investigate(is_example, FakeReasoner())
    assert result.recommendation.actions == case.verdict.actions
    assert result.root_cause.source is ReasoningSource.RULES


async def test_customer_and_merchant_are_never_sent_to_the_model(investigate):
    reasoner = FakeReasoner(lookups=[("read_payment", {"payment_id": "TXN-500000"})])
    case, _ = await investigate(is_example, reasoner)
    sent = json.dumps(reasoner.evidence, default=str)
    assert case.event_ids[0] in sent
    assert case.customer_id not in sent
    assert case.merchant_id not in sent


@pytest.fixture(params=[GeminiReasoner, PydanticAIReasoner])
def gemini(request):
    """Either model client, talking to a fake Gemini."""

    def build(handler, timeout=5, attempt_seconds=5):
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        return request.param("test-key", "gemini-test", timeout, types.HttpOptions(httpx_async_client=client), attempt_seconds=attempt_seconds)

    return build


def reply(text: str) -> httpx.Response:
    return httpx.Response(200, json={"candidates": [{"content": {"role": "model", "parts": [{"text": text}]}}]})


async def test_gemini_request_asks_for_the_schema_and_parses_the_answer(gemini):
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        return reply(json.dumps(cause_draft("e1")))

    answer = await gemini(handler).answer("Explain", {"events": []}, RootCauseDraft)
    assert answer.code is RootCauseCode.DB_POOL_EXHAUSTION
    config = requests[0]["generationConfig"]
    assert config["responseMimeType"] == "application/json"
    assert "evidence_event_ids" in json.dumps(config)


@pytest.mark.parametrize(
    "response",
    [reply("not json"), reply('{"code": "MADE_UP"}'), httpx.Response(200, json={"candidates": []}),
     httpx.Response(403, json={"error": {"code": 403, "message": "bad key", "status": "PERMISSION_DENIED"}})],
    ids=["not json", "wrong shape", "empty", "api error"],
)
async def test_every_bad_gemini_answer_becomes_an_llm_error(gemini, response):
    with pytest.raises(LLMError):
        await gemini(lambda request: response).answer("Explain", {}, RootCauseDraft)


async def test_connection_failures_open_the_breaker(gemini):
    calls = []

    def handler(request):
        calls.append(request)
        raise httpx.ConnectError("refused")

    reasoner = gemini(handler)
    for _ in range(5):
        with pytest.raises(LLMError):
            await reasoner.answer("Explain", {}, RootCauseDraft)
    assert reasoner.breaker.is_open
    before = len(calls)
    with pytest.raises(LLMError, match="paused"):
        await reasoner.answer("Explain", {}, RootCauseDraft)
    assert len(calls) == before


async def test_temporary_api_errors_are_retried_once(gemini):
    replies = [httpx.Response(503, json={"error": {"code": 503, "message": "busy", "status": "UNAVAILABLE"}}),
               reply(json.dumps(cause_draft("e1")))]
    answer = await gemini(lambda request: replies.pop(0)).answer("Explain", {}, RootCauseDraft)
    assert answer.code is RootCauseCode.DB_POOL_EXHAUSTION


async def test_a_stalled_call_is_dropped_and_sent_again(gemini):
    calls = []

    async def handler(request):
        calls.append(request)
        if len(calls) == 1:
            await asyncio.sleep(30)
        return reply(json.dumps(cause_draft("e1")))

    reasoner = gemini(handler, attempt_seconds=0.1)
    async with asyncio.timeout(3):
        await reasoner.answer("Explain", {}, RootCauseDraft)
    assert len(calls) == 2
    assert (reasoner.status.state, reasoner.status.failed) == ("working", 0)


async def test_the_whole_answer_still_has_a_time_limit(gemini):
    async def handler(request):
        await asyncio.sleep(30)

    reasoner = gemini(handler, timeout=0.3, attempt_seconds=0.1)
    with pytest.raises(LLMError, match="no answer within"):
        async with asyncio.timeout(3):
            await reasoner.answer("Explain", {}, RootCauseDraft)


async def test_a_used_up_quota_is_not_asked_again_before_it_resets(gemini):
    calls = []

    def handler(request):
        calls.append(request)
        details = [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "40s"}]
        return httpx.Response(429, json={"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED", "details": details}})

    with pytest.raises(LLMError, match="429"):
        await gemini(handler).answer("Explain", {}, RootCauseDraft)
    assert len(calls) == 1


async def test_status_follows_what_the_last_call_did(gemini):
    replies = [httpx.Response(403, json={"error": {"code": 403, "message": "no", "status": "PERMISSION_DENIED"}}),
               reply(json.dumps(cause_draft("e1")))]
    reasoner = gemini(lambda request: replies.pop(0))
    assert reasoner.status.state == "unused"
    with pytest.raises(LLMError):
        await reasoner.answer("Explain", {}, RootCauseDraft)
    assert (reasoner.status.state, reasoner.status.problem) == ("failing", "API error 403")
    await reasoner.answer("Explain", {}, RootCauseDraft)
    assert reasoner.status.model_dump() == {
        "model": "gemini-test", "state": "working", "answered": 1, "failed": 1, "problem": None,
    }


def call_reply(name, args):
    part = {"functionCall": {"name": name, "args": args}, "thoughtSignature": "c2lnbmF0dXJl"}
    return httpx.Response(200, json={"candidates": [{"content": {"role": "model", "parts": [part]}}]})


async def test_gemini_tool_loop_runs_tools_and_stops_at_the_budget(gemini):
    requests, ran = [], []

    def handler(request):
        body = json.loads(request.content)
        requests.append(body)
        out_of_budget = body["toolConfig"]["functionCallingConfig"]["mode"] == "NONE"
        return reply("Enough evidence.") if out_of_budget else call_reply("trace_identifier", {"value": "PR-1"})

    async def run(name, arguments):
        ran.append((name, arguments))
        return {"finding": "nothing"}

    tool = SimpleNamespace(name="trace_identifier", description="Find events", arguments=IdentifierArguments)
    answer = await gemini(handler).use_tools("Look", {}, [tool], run, max_calls=2)
    assert answer == "Enough evidence."
    assert ran == [("trace_identifier", {"value": "PR-1"})] * 2
    # The model's own turn goes back with its reasoning signature, or Gemini rejects the next request.
    assert requests[1]["contents"][1]["parts"][0]["thoughtSignature"] == "c2lnbmF0dXJl"
    assert requests[1]["contents"][2]["parts"][0]["functionResponse"]["response"] == {"finding": "nothing"}


async def test_the_tool_loop_ends_when_the_model_never_answers(gemini):
    requests, ran = [], []

    def handler(request):
        requests.append(request)
        return call_reply("trace_identifier", {"value": "PR-1"})

    async def run(name, arguments):
        ran.append(name)
        return {"finding": "nothing"}

    tool = SimpleNamespace(name="trace_identifier", description="Find events", arguments=IdentifierArguments)
    with pytest.raises(LLMError):
        await gemini(handler).use_tools("Look", {}, [tool], run, max_calls=2)
    assert (len(requests), len(ran)) == (3, 2)


async def test_lookups_asked_for_together_run_in_order_and_within_the_budget(gemini):
    replies, ran = [], []
    parts = [{"functionCall": {"name": "trace_identifier", "args": {"value": f"PR-{n}"}}} for n in range(4)]
    replies = [httpx.Response(200, json={"candidates": [{"content": {"role": "model", "parts": parts}}]}), reply("Done.")]

    async def run(name, arguments):
        await asyncio.sleep(0.03 if not ran else 0)
        ran.append(arguments["value"])
        return {"finding": "nothing"}

    tool = SimpleNamespace(name="trace_identifier", description="Find events", arguments=IdentifierArguments)
    answer = await gemini(lambda request: replies.pop(0)).use_tools("Look", {}, [tool], run, max_calls=3)
    assert answer == "Done."
    assert ran == ["PR-0", "PR-1", "PR-2"]


def test_the_setting_picks_the_client_and_langgraph_is_the_default():
    def client(**chosen):
        return create_reasoner(Settings(_env_file=None, gemini_api_key="test-key", **chosen))

    assert Settings(_env_file=None).workflow_engine == "langgraph"
    assert type(client()) is GeminiReasoner
    assert type(client(workflow_engine="pydantic_ai")) is PydanticAIReasoner
    with pytest.raises(ValueError):
        client(workflow_engine="crewai")


async def test_both_engines_give_the_same_result(dataset, assessed, policy):
    source = MemorySource(dataset, assessed.cases, assessed.incidents)
    timings = {"investigation_id": True, "started_at": True, "duration_ms": True, "steps": {"__all__": {"duration_ms"}}}
    for case in {case.status: case for case in assessed.cases}.values():
        results = []
        for name in get_args(WorkflowEngine):
            items = [item async for item in workflow.investigate(case, source, policy=policy, now=NOW, engine=name)]
            assert items[:-1] == items[-1].steps
            results.append(items[-1].model_dump(exclude=timings))
        assert results[0] == results[1]


async def test_an_engine_passes_on_an_unexpected_error(investigate):
    def broken(evidence):
        raise ZeroDivisionError

    with pytest.raises(ZeroDivisionError):
        await investigate(is_example, FakeReasoner(cause=broken))


async def test_leaving_half_way_stops_the_investigation(dataset, assessed, policy, engine):
    """A browser can disconnect at any step, and another task may close the generator."""
    case = next(c for c in assessed.cases if is_example(c))
    started, stopped = asyncio.Event(), asyncio.Event()

    class Waiting(FakeReasoner):
        async def use_tools(self, *args, **kwargs):
            started.set()
            try:
                await asyncio.sleep(30)
            finally:
                stopped.set()

    source = MemorySource(dataset, assessed.cases, assessed.incidents)
    items = workflow.investigate(case, source, policy=policy, reasoner=Waiting(), now=NOW, engine=engine)

    async def watch():
        async for _ in items:
            pass

    watcher = asyncio.create_task(watch())
    async with asyncio.timeout(5):
        await started.wait()
        watcher.cancel()
        with pytest.raises(asyncio.CancelledError):
            await watcher
        await stopped.wait()

    early = workflow.investigate(case, source, policy=policy, now=NOW, engine=engine)
    await anext(early)
    await asyncio.create_task(early.aclose())
