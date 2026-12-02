from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.metrics import metrics_response
from app.domain.exceptions import (
    AccountBlockedError,
    AuthenticationError,
    ConflictError,
    DomainError,
    ForbiddenError,
    InvalidStateTransitionError,
    NotFoundError,
    UnauthorizedError,
    ValidationError,
)
from app.gateway.routers.auth import router as auth_router
from app.gateway.routers.health import router as health_router
from app.infrastructure.db.session import get_async_engine, get_session_maker

logger = structlog.get_logger(__name__)

_DOMAIN_STATUS_MAP: dict[type[DomainError], tuple[int, str]] = {
    ValidationError: (status.HTTP_422_UNPROCESSABLE_CONTENT, "VALIDATION_ERROR"),
    ConflictError: (status.HTTP_409_CONFLICT, "CONFLICT"),
    AuthenticationError: (status.HTTP_401_UNAUTHORIZED, "AUTHENTICATION_ERROR"),
    UnauthorizedError: (status.HTTP_401_UNAUTHORIZED, "UNAUTHORIZED"),
    AccountBlockedError: (status.HTTP_403_FORBIDDEN, "ACCOUNT_BLOCKED"),
    ForbiddenError: (status.HTTP_403_FORBIDDEN, "FORBIDDEN"),
    NotFoundError: (status.HTTP_404_NOT_FOUND, "NOT_FOUND"),
    InvalidStateTransitionError: (status.HTTP_409_CONFLICT, "INVALID_STATE"),
}


def _error_response(status_code: int, code: str, message: str, details: list[dict[str, str]] | None = None) -> JSONResponse:
    error_body: dict[str, object] = {"code": code, "message": message}
    if details is not None:
        error_body["details"] = details
    return JSONResponse(status_code=status_code, content={"error": error_body})


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Manage application-wide async database engine lifecycle."""
    engine = get_async_engine()
    application.state.db_engine = engine
    application.state.db_session_maker = get_session_maker(engine)
    try:
        yield
    finally:
        await engine.dispose()


def create_app() -> FastAPI:
    """Create and configure the Maze Clash FastAPI application."""
    settings = get_settings()
    configure_logging(settings.log_level)

    application = FastAPI(title="Maze Clash API", version="0.1.0", lifespan=lifespan)

    @application.exception_handler(DomainError)
    async def domain_error_handler(_request: Request, exc: DomainError) -> JSONResponse:
        for exc_cls, (http_status, code) in _DOMAIN_STATUS_MAP.items():
            if isinstance(exc, exc_cls):
                return _error_response(http_status, code, str(exc))
        return _error_response(status.HTTP_400_BAD_REQUEST, "DOMAIN_ERROR", str(exc))

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # Omit 'input' from details so passwords or secrets are never echoed back.
        details = [
            {
                "field": ".".join(str(part) for part in err.get("loc", [])),
                "message": str(err.get("msg", "Invalid value")),
            }
            for err in exc.errors()
        ]
        return _error_response(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "VALIDATION_ERROR",
            "Некорректные входные данные",
            details=details,
        )

    @application.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        return _error_response(exc.status_code, "HTTP_ERROR", str(exc.detail))

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.error(
            "unhandled_exception",
            exc_type=type(exc).__name__,
            path=request.url.path,
        )
        return _error_response(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "INTERNAL_ERROR",
            "Внутренняя ошибка сервера",
        )

    application.include_router(health_router)
    application.include_router(auth_router)

    @application.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        return metrics_response()

    return application


app = create_app()
