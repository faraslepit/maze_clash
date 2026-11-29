from fastapi import Response
from prometheus_client import CONTENT_TYPE_LATEST, Gauge, Histogram, generate_latest

TURN_RESOLUTION_SECONDS = Histogram(
    "turn_resolution_seconds",
    "Time from receiving both moves (or timer expiry) to completing turn.state broadcast",
    buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.15, 0.2, 0.5, 1.0),
)

ACTIVE_MATCHES_TOTAL = Gauge(
    "active_matches_total",
    "Current number of active matches in memory",
)

WS_CONNECTIONS_TOTAL = Gauge(
    "ws_connections_total",
    "Current number of active WebSocket connections",
)


def metrics_response() -> Response:
    """Render Prometheus metrics in exposition format."""
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
