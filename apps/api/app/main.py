"""Точка входа FastAPI. Запуск: uvicorn app.main:app --reload (из каталога apps/api)."""

import contextlib
import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app import __version__
from app.core.config import get_settings
from app.core.errors import ServiceError
from app.core.locale import parse_locale
from app.core.logging import configure_logging
from app.core.messages import translate_json
from app.core.observability import init_sentry
from app.db.session import dispose_engines
from app.routers import (
    agent,
    calendar,
    health,
    me,
    payments,
    projects,
    public,
    reviews,
    uploads,
    versions,
)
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


class LocaleMiddleware:
    """Сообщения API на языке пользователя (Accept-Language): строки JSON-ответов, совпадающие
    с каталогом app/core/messages.py. Русский и не-JSON (поток тренера, CSV) — без изменений."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        headers = {
            key.decode("latin-1"): value.decode("latin-1") for key, value in scope["headers"]
        }
        locale = parse_locale(headers.get("accept-language")) or "ru"
        if locale == "ru":
            await self._app(scope, receive, send)
            return
        start: Message | None = None
        chunks: list[bytes] = []

        async def translating(message: Message) -> None:
            nonlocal start
            if message["type"] == "http.response.start":
                content_type = MutableHeaders(scope=message).get("content-type", "")
                if content_type.startswith("application/json"):
                    start = message
                    return
                await send(message)
                return
            if start is None or message["type"] != "http.response.body":
                await send(message)
                return
            chunks.append(message.get("body", b""))
            if message.get("more_body", False):
                return
            body = b"".join(chunks)
            # Не JSON, хоть и назван так, — отдаётся как есть.
            with contextlib.suppress(ValueError):
                body = json.dumps(
                    translate_json(json.loads(body), locale), ensure_ascii=False
                ).encode("utf-8")
            response_headers = MutableHeaders(scope=start)
            response_headers["content-length"] = str(len(body))
            await send(start)
            await send({"type": "http.response.body", "body": body, "more_body": False})

        await self._app(scope, receive, translating)


class NoStoreMiddleware:
    """Ответы API не кешируются браузером: Cache-Control задаёт сервер.

    Фронтенд не ставит fetch(cache: "no-store"): с ним Chromium не использует кеш
    предварительных запросов и шлёт OPTIONS перед каждым GET (стенд 25.11.2026: 5 из 5
    против 1 из 5). Чистый ASGI, чтобы не мешать потоковым ответам тренера.
    """

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def with_header(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                if "cache-control" not in headers:
                    headers["Cache-Control"] = "no-store"
            await send(message)

        await self._app(scope, receive, with_header if scope["type"] == "http" else send)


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
    # До создания приложения: Sentry подключается к FastAPI сам, если пакет и DSN есть.
    if init_sentry(settings, "api"):
        logger.info(
            "Sentry включён", extra={"environment": settings.sentry_environment or settings.app_env}
        )
    if settings.limits_disabled:
        logger.warning("Лимиты выключены (LIMITS_DISABLED, только для разработки)")

    # На сервере документация API не публикуется: список маршрутов не нужен посторонним.
    public_docs = settings.app_env != "production"
    app = FastAPI(
        title="PreFlight API",
        version=__version__,
        docs_url="/api/docs" if public_docs else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if public_docs else None,
        lifespan=_lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        # Предварительный запрос (OPTIONS) браузер повторяет не чаще раза в два часа.
        max_age=7200,
    )
    app.add_middleware(NoStoreMiddleware)
    app.add_middleware(LocaleMiddleware)
    if settings.trusted_proxy_list:
        # За Caddy: адрес клиента — из X-Forwarded-For (для ограничения частоты по IP).
        app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=settings.trusted_proxy_list)
    app.include_router(health.router, prefix=API_PREFIX)
    app.include_router(me.router, prefix=API_PREFIX)
    app.include_router(projects.router, prefix=API_PREFIX)
    app.include_router(calendar.router, prefix=API_PREFIX)
    app.include_router(uploads.router, prefix=API_PREFIX)
    app.include_router(reviews.router, prefix=API_PREFIX)
    app.include_router(agent.router, prefix=API_PREFIX)
    app.include_router(versions.router, prefix=API_PREFIX)
    app.include_router(public.router, prefix=API_PREFIX)
    app.include_router(payments.router, prefix=API_PREFIX)
    app.add_exception_handler(ServiceError, _service_error_handler)
    app.add_exception_handler(StorageError, _storage_error_handler)
    app.add_exception_handler(PoolTimeoutError, _database_busy_handler)
    app.add_exception_handler(OperationalError, _database_busy_handler)

    logger.info("API запущен", extra={"environment": settings.app_env, "version": __version__})
    return app


app = create_app()
