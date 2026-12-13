"""FastAPI integration tests covering chat, HITL resume, approvals queue, and traces."""

from fastapi.testclient import TestClient


def test_health_and_customers(api_client: TestClient) -> None:
    resp = api_client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"

    custs = api_client.get("/v1/customers")
    assert custs.status_code == 200
    assert len(custs.json()) == 3


def test_chat_hitl_resume_and_trace_endpoints(api_client: TestClient) -> None:
    # 1. Start HIGH-risk dispute chat -> returns AWAITING_HITL
    r1 = api_client.post(
        "/v1/chat",
        json={
            "customer_id": "CUST-001",
            "message": "Quero abrir contestação da compra TX-9001.",
            "thread_id": "THR-API-01",
        },
    )
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["status"] == "AWAITING_HITL"
    assert body1["pending_approval"]["tool_name"] == "dispute_open_chargeback"

    # 2. Approvals queue lists the pending approval
    approvals = api_client.get("/v1/approvals?status=PENDING")
    assert approvals.status_code == 200
    assert len(approvals.json()) == 1

    # 3. Resume via HITL endpoint
    r2 = api_client.post(
        "/v1/threads/THR-API-01/resume",
        json={"approved": True, "reviewer_note": "Aprovado via API de operações"},
    )
    assert r2.status_code == 200
    assert r2.json()["status"] == "COMPLETED"
    assert "Contestação aberta com sucesso" in r2.json()["response"]

    # 4. Traces endpoint persisted both turns
    traces = api_client.get("/v1/traces")
    assert traces.status_code == 200
    assert len(traces.json()) >= 2
