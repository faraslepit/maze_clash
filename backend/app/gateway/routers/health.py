from fastapi import APIRouter, Request

from app.core.config import get_settings

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
async def health_check(request: Request) -> dict[str, str]:
    """Return service liveness status and application version."""
    settings = getattr(request.app.state, "settings", None) or get_settings()
    return {"status": "ok", "version": settings.app_version}
