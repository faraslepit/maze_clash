from fastapi import FastAPI, Response

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.metrics import metrics_response
from app.gateway.routers.health import router as health_router


def create_app() -> FastAPI:
    """Create and configure the Maze Clash FastAPI application."""
    settings = get_settings()
    configure_logging(settings.log_level)

    application = FastAPI(title="Maze Clash API", version="0.1.0")
    application.include_router(health_router)

    @application.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        return metrics_response()

    return application


app = create_app()
