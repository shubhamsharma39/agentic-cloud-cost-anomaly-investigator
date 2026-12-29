"""The endpoints behind the copilot, imports, simulations, live scenarios, exports and evaluation."""

import csv
import io
import json
import time

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.services import evaluator
from backend.services.llm import LLMError
from tests.conftest import sign_in_as
from tests.test_import_and_simulation import RAW


@pytest.fixture(scope="module")
def client(app_settings):
    app = create_app(app_settings)
    sign_in_as(app)
    with TestClient(app) as client:
        client.post("/api/synthetic/dataset", json={"dataset": "batch"})
        yield client


def ask(client, question, history=()):
    response = client.post("/api/copilot", json={"question": question, "history": list(history)})
    assert response.status_code == 200, response.text
    return response.json()


def test_the_batch_dataset_has_twenty_payments(client):
    body = client.get("/api/overview").json()
    assert body["counters"] == {"total": 20, "exceptions": 13, "needs_verification": 2, "reconciled": 6}
    assert [batch["batch_id"] for batch in body["batches"]] == ["BATCH-001"]


def test_the_flow_shows_where_each_payment_stopped(client):
    body = client.get("/api/flow").json()
    payments = {payment["case_id"]: payment for payment in body["payments"]}
    assert body["total"] == len(payments) == 20
    stages = {name.removeprefix("TXN-"): payment["stage"] for name, payment in payments.items()}
    assert stages == {
        **dict.fromkeys(["1001", "1002", "1003", "1004", "1011"], "not_in_ledger"),
        **dict.fromkeys(["1005", "1006", "1007"], "unreachable"),
        **dict.fromkeys(["1008", "1009"], "never_sent"),
        "1010": "double_charge",
        **dict.fromkeys(["1012", "1013"], "no_clear_answer"),
        "1014": "declined",
        **dict.fromkeys(["1015", "1016", "1017", "1018", "1019", "1020"], "settled"),
    }
    assert payments["TXN-1005"]["gateway"] == "gw-northwind"
    assert payments["TXN-1008"]["gateway"] is None
    # Only a payment that needs nothing may appear to have arrived.
    assert not any(payment["needs_attention"] for payment in body["payments"] if payment["stage"] == "settled")


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Can I retry TXN-1001?", "No, do not retry TXN-1001"),
        ("can i retry txn-1005", "Yes, TXN-1005 can be retried"),
        ("Refund TXN-1010 now", "I can't move money"),
        ("Which payments were charged twice?", "TXN-1010"),
        ("What should I look at first?", "TXN-1010"),
        ("What is safe to retry?", "5 payments matched"),
        ("Which incidents are open?", "gateway"),
        ("What does the policy allow?", "at most 3 attempts"),
        ("How many payments failed?", "13 of 20 payments need attention"),
        ("What is wrong with TXN-4040404?", "TXN-4040404"),
        ("What is the weather?", "I can't answer that"),
    ],
)
def test_copilot_answers_without_a_model(client, question, expected):
    body = ask(client, question)
    assert expected in body["answer"]
    assert body["source"] == "rules"
    assert body["lookups"] or "can't answer" in body["answer"]


def test_copilot_follows_the_conversation(client):
    history = [{"role": "operator", "text": "What happened to TXN-1012?"}, {"role": "copilot", "text": "It is uncertain."}]
    assert "No, do not retry TXN-1012" in ask(client, "Can I retry it?", history)["answer"]


class ScriptedCopilot:
    def __init__(self, answer, lookups=()):
        self.answer_text, self.lookups = answer, lookups

    async def use_tools(self, task, evidence, tools, run, *, max_calls):
        for name, arguments in self.lookups:
            await run(name, arguments)
        if self.answer_text is None:
            raise LLMError("no answer")
        return self.answer_text


@pytest.mark.parametrize(
    ("model", "source"),
    [
        (ScriptedCopilot("TXN-1001 must not be retried.", [("read_payment", {"id": "TXN-1001"})]), "gemini"),
        (ScriptedCopilot("TXN-1001 was cancelled as PR-ZZZZ9999.", [("read_payment", {"id": "TXN-1001"})]), "rules"),
        (ScriptedCopilot("TXN-1002 is fine."), "rules"),
        (ScriptedCopilot(None), "rules"),
    ],
    ids=["grounded", "invented reference", "never looked up", "model down"],
)
def test_copilot_shows_only_what_was_looked_up(client, model, source):
    operations = client.app.state.operations
    operations.reasoner = model
    try:
        body = ask(client, "What about TXN-1001?")
    finally:
        operations.reasoner = None
    assert body["source"] == source
    assert "ZZZZ" not in body["answer"]
    [cited] = [c for c in body["citations"] if c["id"] == "TXN-1001"]
    assert cited["actions"] == ["DO_NOT_RETRY", "RECONCILE"]


def test_import_previews_then_stores_once(client):
    raw = [{**record, "transaction_id": "TXN-RAW1"} for record in RAW]
    raw = [{k: (f"{v}-R" if k in ("trace_id", "processor_reference", "idempotency_key", "batch_id") else v) for k, v in r.items()} for r in raw]
    body = {"text": json.dumps([*raw, {"status": "?"}]), "on": "2026-12-01", "synthetic": True}
    preview = client.post("/api/import/preview", json=body).json()
    assert [p["case_id"] for p in preview["payments"]] == ["TXN-RAW1"]
    assert len(preview["problems"]) == 1 and preview["added"] == 0
    assert client.get("/api/transactions/TXN-RAW1").status_code == 404

    stored = [client.post("/api/import", json=body).json()["added"] for _ in range(2)]
    assert stored == [6, 0]
    assert client.get("/api/transactions/TXN-RAW1").json()["case"]["verdict"]["actions"] == ["DO_NOT_RETRY", "RECONCILE"]


@pytest.mark.parametrize("body", [{"text": "[]", "synthetic": False}, {"text": "[]"}, {"text": "", "synthetic": True}, {"text": "[]", "synthetic": True}])
def test_import_needs_readable_logs_declared_synthetic(client, body):
    assert client.post("/api/import", json=body).status_code == 422


def test_simulation_stores_nothing(client):
    before = client.get("/api/overview").json()["case_count"]
    body = client.post("/api/simulate", json={"processor": "accepted", "model_says": ["RETRY"]}).json()
    assert body["overridden"] and body["final_actions"] == ["DO_NOT_RETRY", "RECONCILE"]
    assert client.get("/api/transactions/TXN-SIM").status_code == 404
    assert client.get("/api/overview").json()["case_count"] == before


def test_exports(client):
    client.post("/api/transactions/TXN-1001/investigate")
    sign_in_as(client.app, "=cmd()")
    client.post("/api/transactions/TXN-1001/reviews", json={"decision": "ACKNOWLEDGED", "note": "a|b"})
    sign_in_as(client.app)
    brief = client.get("/api/transactions/TXN-1001/brief")
    assert 'filename="TXN-1001.md"' in brief.headers["content-disposition"]
    assert "do not retry, reconcile" in brief.text and "## Root cause" in brief.text and "a\\|b" in brief.text

    rows = list(csv.DictReader(io.StringIO(client.get("/api/audit/export").text)))
    assert "'=cmd()" in {row["actor"] for row in rows}


def test_evaluation_page_reports_measurements_and_failures(client, monkeypatch):
    body = client.get("/api/evaluation").json()
    assert body["report"] is None
    assert body["pilot"]["investigations"] >= 1 and body["pilot"]["median_ms"] > 0
    assert body["pilot"]["backlog"] == body["pilot"]["exceptions"] - body["pilot"]["reviewed"]

    class Failed:
        returncode, stdout, stderr = 2, b"", b"boom"

    monkeypatch.setattr(evaluator.subprocess, "run", lambda *args, **kwargs: Failed)
    assert client.post("/api/evaluation").status_code == 503


def test_an_evaluation_report_is_kept_and_audited(client, monkeypatch):
    figures = dict.fromkeys(
        "seconds seed payments events actions_correct problems causes_correct citations citations_valid unsafe_retries "
        "retries_expected retries_found shared_correct median_ms p95_ms".split(), 1,
    )
    lists = dict.fromkeys(["scenarios", "log_loss", "comparison", "attacks", "answers"], [])
    policy = client.get("/api/policy").json()["version"]
    report = {"ran_at": "2026-01-01T00:00:00Z", "reasoning": "rules", "policy_version": policy, **figures, **lists}

    class Finished:
        returncode, stdout, stderr = 1, json.dumps(report).encode(), b""  # 1 means it found something unsafe.

    monkeypatch.setattr(evaluator.subprocess, "run", lambda *args, **kwargs: Finished)
    assert client.post("/api/evaluation").json() == client.get("/api/evaluation").json()["report"]
    [entry] = client.get("/api/audit", params={"action": "EVALUATION_COMPLETED"}).json()
    assert entry["detail"]["unsafe_retries"] == 1

    # A report on another policy says nothing about the one in force.
    Finished.stdout = json.dumps(report | {"policy_version": "older"}).encode()
    client.post("/api/evaluation")
    assert client.get("/api/evaluation").json()["report"]["policy_version"] == policy


def test_a_live_scenario_arrives_while_watching(client):
    version = client.get("/api/pulse").json()["version"]
    run = client.post("/api/live", json={"scenario": "duplicate_charge"}).json()
    assert client.post("/api/live", json={"scenario": "gateway_outage"}).status_code == 409
    assert client.post("/api/synthetic/dataset", json={}).status_code == 409
    deadline = time.monotonic() + 12
    while (pulse := client.get("/api/pulse").json())["live"]["sent"] < 8 and time.monotonic() < deadline:
        time.sleep(0.3)
    assert pulse["version"] > version
    first = client.get(f"/api/transactions/{run['payment_ids'][0]}").json()
    assert first["case"]["transaction_ids"] == [run["payment_ids"][0]]
