from fastapi.testclient import TestClient

from chatbot_service.app import create_app

from conftest import docs_answer

REFUND = "Người dùng được yêu cầu hoàn tiền cho gói dịch vụ trả phí trong vòng 7 ngày kể từ ngày thanh toán."


def test_chat_ready_and_admin(make_pipeline, monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "secret-token")
    pipeline, _ = make_pipeline(docs_answer(REFUND))
    with TestClient(create_app(pipeline)) as client:
        assert client.get("/healthz").json() == {"status": "ok"}
        ready = client.get("/readyz")
        assert ready.status_code == 200 and ready.json()["checks"]["documents_indexed"]

        r = client.post("/v1/chat", json={"message": "Chính sách hoàn tiền thế nào?"})
        assert r.status_code == 200 and r.json()["status"] == "GROUNDED"

        assert client.post("/v1/chat", json={"message": ""}).status_code == 422
        assert client.post("/v1/admin/reindex").status_code == 401
        ok = client.post("/v1/admin/reindex", headers={"Authorization": "Bearer secret-token"})
        assert ok.status_code == 200 and ok.json()["chunks"] > 0
        assert "<form" in client.get("/").text
