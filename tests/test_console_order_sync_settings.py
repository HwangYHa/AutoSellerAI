import base64

from fastapi.testclient import TestClient

from app.os import api_v4
from app.os.api import app
from app.security.data_protection import clear_key_cache


def test_console_saves_encrypted_settings_and_queues_only_connected_channels(tmp_path, monkeypatch):
    from app.config import reload_settings
    from app.platforms.coupang import get_coupang_uploader

    path = tmp_path / "connections.enc"
    monkeypatch.setenv("AUTOSELLER_INTEGRATIONS_FILE", str(path))
    monkeypatch.setenv("AUTOSELLER_DATA_ENCRYPTION_KEY", base64.urlsafe_b64encode(b"q" * 32).decode())
    monkeypatch.setenv("ENV", "test")
    clear_key_cache()
    reload_settings()
    queued = []

    def enqueue(task_type, payload, **kwargs):
        queued.append((task_type, payload, kwargs))
        return {"ok": True, "task_id": 123, "status": "queued", "reused": False}

    monkeypatch.setattr(api_v4, "enqueue_task", enqueue)
    try:
        with TestClient(app) as client:
            before = get_coupang_uploader()
            saved = client.put("/api/v4/integrations/settings/coupang", json={"values": {
                "coupang_vendor_id": "ATEST", "coupang_access_key": "test-access", "coupang_secret_key": "test-only-secret",
            }})
            assert saved.status_code == 200, saved.text
            assert path.read_text().startswith("enc:v1:")
            assert "test-only-secret" not in path.read_text()
            assert "test-only-secret" not in client.get("/api/v4/integrations/settings").text
            assert get_coupang_uploader() is not before
            assert get_coupang_uploader()._secret_key == "test-only-secret"

            rejected = client.put("/api/v4/integrations/settings/coupang", json={"values": {"database_url": "bad"}})
            assert rejected.status_code == 422
            assert client.get("/health/console").json()["order_sync_contract"] == 1
            assert client.get("/api/v4/orders/sync/status").json()["channels"] == ["coupang"]
            assert client.post("/api/v4/orders/collect", json={"hours": 720}).json()["task_id"] == 123
            assert queued[0][0] == "order_sync"
            assert queued[0][1] == {"tenant_id": 1, "hours": 720, "source": "manual", "channels": ["coupang"]}
            assert client.post("/api/v4/orders/smartstore/recover", json={"product_order_id": "123"}).status_code == 404
    finally:
        clear_key_cache()
        monkeypatch.undo()
        reload_settings()
