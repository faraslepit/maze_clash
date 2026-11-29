import json

import structlog
from fastapi.testclient import TestClient

from app.core.logging import configure_logging, mask_sensitive_data
from app.core.metrics import TURN_RESOLUTION_SECONDS
from app.main import create_app


def test_mask_sensitive_data_scrubs_secrets_recursively() -> None:
    payload = {
        "event": "auth_attempt",
        "username": "alice",
        "password": "my-secret-password",
        "PASSWORD_CONFIRM": "my-secret-password",
        "nested": {
            "token": "eyJhbGciOiJIUzI1NiJ9.test",
            "authorization": "Bearer abc",
            "safe": "value",
        },
        "items": [{"jwt": "secret-jwt", "ok": 1}],
    }
    scrubbed = mask_sensitive_data(None, "info", payload)

    assert scrubbed["username"] == "alice"
    assert scrubbed["password"] == "***"
    assert scrubbed["PASSWORD_CONFIRM"] == "***"
    assert scrubbed["nested"]["token"] == "***"
    assert scrubbed["nested"]["authorization"] == "***"
    assert scrubbed["nested"]["safe"] == "value"
    assert scrubbed["items"][0]["jwt"] == "***"
    assert scrubbed["items"][0]["ok"] == 1


def test_structlog_json_output_does_not_leak_secrets(capsys) -> None:
    configure_logging("INFO")
    logger = structlog.get_logger("test")
    logger.info("user_login", username="bob", password="SuperSecretPassword123", token="tok-123")

    captured = capsys.readouterr().out.strip()
    record = json.loads(captured.splitlines()[-1])
    assert record["username"] == "bob"
    assert record["password"] == "***"
    assert record["token"] == "***"
    assert "SuperSecretPassword123" not in captured
    assert "tok-123" not in captured


def test_health_and_metrics_endpoints() -> None:
    app = create_app()
    client = TestClient(app)

    health_resp = client.get("/api/health")
    assert health_resp.status_code == 200
    assert health_resp.json() == {"status": "ok"}

    TURN_RESOLUTION_SECONDS.observe(0.015)
    metrics_resp = client.get("/metrics")
    assert metrics_resp.status_code == 200
    assert "text/plain" in metrics_resp.headers["content-type"]
    body = metrics_resp.text
    assert "turn_resolution_seconds_bucket" in body
    assert "active_matches_total" in body
    assert "ws_connections_total" in body
