from __future__ import annotations

import httpx
import pytest


def test_spa_root_returns_html_via_nginx(client: httpx.Client) -> None:
    """GET / serves the compiled SPA HTML page through Nginx."""
    resp = client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers.get("content-type", "").lower()
    assert '<div id="root">' in resp.text
    assert "Maze Clash" in resp.text


def test_api_health_returns_ok(client: httpx.Client) -> None:
    """GET /api/health returns 200 OK with status and version."""
    resp = client.get("/api/health")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["status"] == "ok"
    assert isinstance(payload.get("version"), str) and payload["version"]


def test_prometheus_metrics_when_configured(metrics_url: str | None) -> None:
    """GET E2E_METRICS_URL exposes required Prometheus metrics when configured."""
    if metrics_url is None:
        pytest.skip("E2E_METRICS_URL is not configured")

    with httpx.Client(timeout=10.0) as metrics_client:
        resp = metrics_client.get(metrics_url)

    assert resp.status_code == 200
    body = resp.text
    assert "turn_resolution_seconds" in body
    assert "active_matches_total" in body
    assert "ws_connections_total" in body
