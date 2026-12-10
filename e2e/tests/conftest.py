from __future__ import annotations

from collections.abc import Iterator

import httpx
import pytest

from tests._helpers import (
    get_admin_credentials,
    get_base_url,
    get_metrics_url,
    to_ws_base_url,
)


@pytest.fixture(scope="session")
def base_url() -> str:
    """HTTP base URL of the running environment (e.g. http://127.0.0.1)."""
    return get_base_url()


@pytest.fixture(scope="session")
def ws_base_url(base_url: str) -> str:
    """WebSocket base URL derived from E2E_BASE_URL."""
    return to_ws_base_url(base_url)


@pytest.fixture(scope="session")
def metrics_url() -> str | None:
    """Optional Prometheus metrics URL from E2E_METRICS_URL."""
    return get_metrics_url()


@pytest.fixture(scope="session")
def admin_credentials() -> tuple[str, str]:
    """Admin username and password passed via environment variables."""
    return get_admin_credentials()


@pytest.fixture(scope="session")
def client(base_url: str) -> Iterator[httpx.Client]:
    """Shared HTTP client configured for the running Nginx gateway."""
    with httpx.Client(base_url=base_url, timeout=15.0, follow_redirects=True) as http_client:
        yield http_client
