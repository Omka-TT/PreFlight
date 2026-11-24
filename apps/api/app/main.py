"""Точка входа FastAPI. Запуск: uvicorn app.main:app --reload (из каталога apps/api)."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from app import __version__
from app.core.config import get_settings
from app.core.errors import ServiceError
from app.core.logging import configure_logging
from app.db.session import dispose_engines
from app.routers import agent, health, me, projects, public, reviews, uploads, versions
from app.services.storage import StorageError

API_PREFIX = "/api/v1"

logger = logging.getLogger(__name__)


def _service_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, ServiceError):
        raise exc
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


def _storage_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    logger.error("Ошибка хранилища", extra={"error": str(exc)})
    return JSONResponse(
        status_code=502,
        content={"detail": "Хранилище временно недоступно. Попробуй ещё раз"},
    )


def _database_busy_handler(_request: Request, exc: Exception) -> JSONResponse:
    """Пул исчерпан или пулер отказал (например, лимит клиентов Supabase)."""
    logger.error("База данных недоступна", extra={"error": type(exc).__name__})
    return JSONResponse(
        status_code=503,
        content={"detail": "База данных сейчас перегружена. Попробуй через минуту"},
    )


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    yield
    # При остановке и перезапуске uvicorn (--reload) соединения возвращаются пулеру
    # сразу, а не висят до таймаута: иначе старый и новый процесс копят клиентов.
    dispose_engines()


def create_app() -> FastAPI:
    # При LIMITS_DISABLED вне APP_ENV=development здесь ConfigurationError: API не стартует.
    settings = get_settings()
    configure_logging(settings.log_level)
    if settings.limits_disabled:
        logger.warning("Лимиты выключены (LIMITS_DISABLED, только для разработки)")

    app = FastAPI(
        title="PreFlight API",
        version=__version__,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=_lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(health.router, prefix=API_PREFIX)
    app.include_router(me.router, prefix=API_PREFIX)
    app.include_router(projects.router, prefix=API_PREFIX)
    app.include_router(uploads.router, prefix=API_PREFIX)
    app.include_router(reviews.router, prefix=API_PREFIX)
    app.include_router(agent.router, prefix=API_PREFIX)
    app.include_router(versions.router, prefix=API_PREFIX)
    app.include_router(public.router, prefix=API_PREFIX)
    app.add_exception_handler(ServiceError, _service_error_handler)
    app.add_exception_handler(StorageError, _storage_error_handler)
    app.add_exception_handler(PoolTimeoutError, _database_busy_handler)
    app.add_exception_handler(OperationalError, _database_busy_handler)

    logger.info("API запущен", extra={"environment": settings.app_env, "version": __version__})
    return app


app = create_app()
