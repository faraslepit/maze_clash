from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import Settings, get_settings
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
from app.gateway.dependencies import DatabaseMatchLifecycleHandler, MatchStarterAdapter
from app.gateway.routers.admin import router as admin_router
from app.gateway.routers.auth import router as auth_router
from app.gateway.routers.complaints import router as complaints_router
from app.gateway.routers.health import router as health_router
from app.gateway.routers.leaderboard import router as leaderboard_router
from app.gateway.routers.matches import router as matches_router
from app.gateway.routers.moderation import router as moderation_router
from app.gateway.routers.ws import router as ws_router
from app.gateway.ws_manager import WebSocketConnectionManager
from app.infrastructure.db.repositories import SQLAlchemyMatchRepository
from app.infrastructure.db.session import get_async_engine, get_session_maker
from app.infrastructure.redis.adapters import RedisCacheAndQueueAdapter
from app.infrastructure.redis.client import create_redis_client
from app.modules.game_engine.config import MatchConfig
from app.modules.game_engine.manager import GameSessionManager
from app.modules.matchmaking.service import MatchmakingService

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


def _error_response(
    status_code: int,
    code: str,
    message: str,
    details: list[dict[str, str]] | None = None,
) -> JSONResponse:
    error_body: dict[str, object] = {"code": code, "message": message}
    if details is not None:
        error_body["details"] = details
    return JSONResponse(status_code=status_code, content={"error": error_body})


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Manage DB/Redis pools, GameSessionManager, MatchmakingService, and WS connections."""
    settings: Settings = getattr(application.state, "settings", None) or get_settings()

    engine = get_async_engine()
    session_maker = get_session_maker(engine)

    try:
        async with session_maker() as startup_session:
            aborted_count = await SQLAlchemyMatchRepository(
                startup_session
            ).abort_unfinished_matches()
            await startup_session.commit()
            if aborted_count > 0:
                logger.info("stale_matches_aborted_on_startup", count=aborted_count)
    except Exception as exc:  # noqa: BLE001
        logger.error("startup_abort_matches_failed", exc_type=type(exc).__name__)

    redis_client = create_redis_client(settings.redis_url)

    ws_manager = WebSocketConnectionManager(
        heartbeat_interval_sec=settings.ws_heartbeat_interval_sec,
        heartbeat_timeout_sec=settings.ws_heartbeat_timeout_sec,
        send_timeout_sec=settings.ws_send_timeout_sec,
    )
    queue_adapter = RedisCacheAndQueueAdapter(
        redis_client,
        key_prefix=settings.redis_key_prefix,
        index_ttl_sec=settings.redis_queue_index_ttl_sec,
        leaderboard_ttl_sec=settings.redis_leaderboard_ttl_sec,
    )
    leaderboard_cache = queue_adapter
    lifecycle_handler = DatabaseMatchLifecycleHandler(
        session_maker,
        leaderboard_cache=leaderboard_cache,
    )
    match_config = MatchConfig.from_settings(settings)
    game_session_manager = GameSessionManager(
        notifier=ws_manager,
        lifecycle_handler=lifecycle_handler,
        config=match_config,
        send_timeout_sec=settings.ws_send_timeout_sec,
    )
    match_starter = MatchStarterAdapter(
        session_manager=game_session_manager,
        ws_manager=ws_manager,
    )
    matchmaking_service = MatchmakingService(
        queue_adapter=queue_adapter,
        active_match_checker=game_session_manager,
        match_starter=match_starter,
    )

    application.state.settings = settings
    application.state.db_engine = engine
    application.state.db_session_maker = session_maker
    application.state.redis_client = redis_client
    application.state.ws_manager = ws_manager
    application.state.game_session_manager = game_session_manager
    application.state.queue_adapter = queue_adapter
    application.state.matchmaking_service = matchmaking_service
    application.state.leaderboard_cache = leaderboard_cache

    try:
        yield
    finally:
        await game_session_manager.shutdown()
        await ws_manager.close_all(code=1001, reason="Server shutting down")
        await redis_client.aclose()
        await engine.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the Maze Clash FastAPI application."""
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings.log_level)

    application = FastAPI(title="Maze Clash API", version="0.1.0", lifespan=lifespan)
    application.state.settings = resolved_settings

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
    application.include_router(leaderboard_router)
    application.include_router(matches_router)
    application.include_router(complaints_router)
    application.include_router(moderation_router)
    application.include_router(admin_router)
    application.include_router(ws_router)

    @application.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        return metrics_response()

    return application


app = create_app()
