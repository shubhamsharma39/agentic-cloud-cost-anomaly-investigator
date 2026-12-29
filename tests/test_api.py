import json
from collections import Counter
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.services.llm import ModelStatus
from tests.conftest import NOW, sign_in_as


@pytest.fixture(scope="module")
def client(app_settings):
    app = create_app(app_settings)
    sign_in_as(app)
    with TestClient(app) as client:
        yield client


def stream(client, case_id):
    response = client.post(f"/api/transactions/{case_id}/investigate/stream")
    assert response.status_code == 200
    return [json.loads(chunk.removeprefix("data: ")) for chunk in response.text.strip().split("\n\n")]


def test_health_reports_what_is_really_in_use(client, app_settings):
    body = client.get("/health").json()
    assert body["ok"]
    assert body["database"]["detail"] == app_settings.database_url.split("+")[0]
    assert body["coordination"]["detail"] == ("redis" if app_settings.redis_url else "memory")
    assert body["reasoning"]["detail"] == "rules"


def test_health_and_the_evaluation_page_admit_when_gemini_fails(client, monkeypatch):
    assert client.get("/api/evaluation").json()["gemini"] is None
    status = ModelStatus(model="gemini-test", state="failing", answered=2, failed=1, problem="API error 503")
    monkeypatch.setattr(client.app.state.operations, "reasoner", SimpleNamespace(status=status))
    response = client.get("/health")
    assert response.status_code == 200 and response.json()["ok"]  # Rules take over, so the service still works.
    assert response.json()["reasoning"] == {"ok": False, "detail": "gemini-test: API error 503"}
    assert client.get("/api/evaluation").json()["gemini"] == status.model_dump()


def test_overview_adds_up(client):
    body = client.get("/api/overview").json()
    assert body["case_count"] == sum(body["status_counts"].values())
    assert body["attention_count"] == sum(group["count"] for group in body["action_groups"])
    assert body["amounts_at_risk"]["INR"] == sum(g["amounts_minor"]["INR"] for g in body["action_groups"])
    assert len(body["incidents"]) == 4
    assert len(body["volume"]) == 24
    assert body["counters"]["exceptions"] == body["attention_count"] == sum(body["priority_counts"].values())
    assert sum(cluster["count"] for cluster in body["clusters"]) == body["attention_count"]
    assert {c["incident_id"] for c in body["clusters"] if c["incident_id"]} == {i["incident_id"] for i in body["incidents"]}


def test_filters(client):
    def total(**params):
        return client.get("/api/transactions", params=params).json()["total"]

    retry = client.get("/api/transactions", params={"action": "RETRY", "limit": 200}).json()
    assert retry["total"] == len(retry["items"]) == 21
    assert all(item["actions"] == ["RETRY"] for item in retry["items"])
    assert total(q="txn-500000") == 1
    assert total(q="%") == 0  # A wildcard is searched for literally.
    assert total(status="CONFLICTING", needs_attention=False) == 0


def test_the_queue_puts_the_most_urgent_first(client):
    params = {"needs_attention": True, "order": "priority", "limit": 200}
    items = client.get("/api/transactions", params=params).json()["items"]
    scores = [item["priority"]["score"] for item in items]
    assert scores == sorted(scores, reverse=True)
    assert all(item["priority"]["score"] == sum(f["points"] for f in item["priority"]["factors"]) for item in items)


def test_investigation_streams_steps_then_the_saved_result(client):
    messages = stream(client, "TXN-500000")
    assert Counter(m["type"] for m in messages) == {"step": 10, "investigation": 1}
    result = messages[-1]["investigation"]
    assert result["recommendation"]["actions"] == ["DO_NOT_RETRY", "RECONCILE"]

    detail = client.get("/api/transactions/TXN-500000").json()
    assert detail["investigations"][0]["investigation_id"] == result["investigation_id"]
    cited = set(result["recommendation"]["evidence_event_ids"])
    assert cited <= {event["event_id"] for event in detail["events"]}
    audit = client.get("/api/audit", params={"case_id": "TXN-500000"}).json()
    assert audit[0]["action"] == "INVESTIGATION_COMPLETED"


def test_every_payment_page_loads(client):
    for status in client.get("/api/overview").json()["status_counts"]:
        for item in client.get("/api/transactions", params={"status": status, "limit": 3}).json()["items"]:
            assert client.get(f"/api/transactions/{item['case_id']}").status_code == 200


def test_incident_page_matches_its_cases(client):
    for incident in client.get("/api/incidents").json():
        body = client.get(f"/api/incidents/{incident['incident_id']}").json()
        assert len(body["cases"]) == len(incident["case_ids"]) == sum(g["count"] for g in body["action_groups"])


def test_review_is_recorded_and_audited(client):
    url = "/api/transactions/TXN-500000/reviews"
    # The name comes from the session. A request cannot claim another one.
    assert client.post(url, json={"decision": "ACKNOWLEDGED", "reviewer": "Someone else"}).status_code == 422
    assert client.post(url, json={"decision": "ACKNOWLEDGED", "note": "ok"}).status_code == 201
    entry = client.get("/api/audit", params={"case_id": "TXN-500000"}).json()[0]
    assert (entry["actor"], entry["action"], entry["detail"]["note"]) == ("Asha", "REVIEW_RECORDED", "ok")


def _event(**fields):
    return {"event_id": "x1", "timestamp": NOW.isoformat(), "service": "payment-service",
            "event_type": "PAYMENT_INITIATED", "transaction_id": "TXN-NEW", "synthetic": True, **fields}


def test_ingestion_is_idempotent(client):
    results = [client.post("/api/events", json={"events": [_event()]}).json()["added"] for _ in range(2)]
    assert results == [1, 0]
    assert client.get("/api/transactions/TXN-NEW").json()["case"]["status"] == "UNCERTAIN"


@pytest.mark.parametrize("bad", [{"synthetic": False}, {"timestamp": "2026-12-01T00:00:00"}, {"card_number": "4111"}])
def test_unlabelled_or_malformed_events_are_refused(client, bad):
    assert client.post("/api/events", json={"events": [_event(event_id="x2", **bad)]}).status_code == 422


def test_unknown_ids_are_404(client):
    assert client.get("/api/transactions/NOPE").status_code == 404
    assert client.post("/api/transactions/NOPE/investigate/stream").status_code == 404
    assert client.get("/api/incidents/NOPE").status_code == 404


def test_reloading_the_dataset_keeps_the_audit_log(client):
    before = {entry["audit_id"] for entry in client.get("/api/audit").json()}
    assert client.post("/api/synthetic/dataset", json={"seed": 7}).status_code == 201
    after = {entry["audit_id"] for entry in client.get("/api/audit").json()}
    assert before < after
    assert client.get("/api/transactions/TXN-NEW").status_code == 404


def test_metrics_use_route_templates_not_ids(client):
    client.get("/api/transactions/TXN-500000")
    text = client.get("/metrics").text
    assert 'route="/api/transactions/{case_id}"' in text
    assert "TXN-500000" not in text
