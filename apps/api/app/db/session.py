"""Подключение к БД. Движок создаётся лениво, отдельный пул на роль процесса.

Роли: api (uvicorn), worker (воркер очереди), script (ручные скрипты). Размеры пулов —
из настроек (DB_POOL_SIZE и т. п., см. app/core/config.py): общий лимит клиентов
Supabase Session pooler (15 на Free) должен вмещать все процессы с запасом.
При завершении процесса пулы закрываются (dispose_engines): API — в lifespan,
воркер и скрипты — в finally, в том числе при Ctrl+C.
"""

import threading
from collections.abc import Iterator
from typing import Annotated, Any, Literal

from fastapi import Depends
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings

DbRole = Literal["api", "worker", "script"]

_engines: dict[DbRole, Engine] = {}
_factories: dict[DbRole, sessionmaker[Session]] = {}
_lock = threading.Lock()


def engine_options(settings: Settings, role: DbRole) -> dict[str, Any]:
    """Параметры create_engine для роли (вынесены отдельно ради теста)."""
    if role == "worker":
        pool_size, max_overflow = settings.worker_db_pool_size, settings.worker_db_max_overflow
    elif role == "script":
        pool_size, max_overflow = 1, 0
    else:
        pool_size, max_overflow = settings.db_pool_size, settings.db_max_overflow
    return {
        "pool_pre_ping": True,
        "pool_size": pool_size,
        "max_overflow": max_overflow,
        "pool_timeout": settings.db_pool_timeout_sec,
        "pool_recycle": settings.db_pool_recycle_sec,
        # Видно в pg_stat_activity.application_name: какой процесс держит соединения.
        "connect_args": {"connect_timeout": 10, "application_name": f"preflight-{role}"},
    }


def max_connections(settings: Settings, role: DbRole) -> int:
    options = engine_options(settings, role)
    return int(options["pool_size"]) + int(options["max_overflow"])


def get_engine(role: DbRole = "api") -> Engine:
    with _lock:
        engine = _engines.get(role)
        if engine is None:
            settings = get_settings()
            engine = create_engine(
                settings.sqlalchemy_database_url, **engine_options(settings, role)
            )
            _engines[role] = engine
        return engine


def get_session_factory(role: DbRole = "api") -> sessionmaker[Session]:
    with _lock:
        factory = _factories.get(role)
    if factory is None:
        factory = sessionmaker(bind=get_engine(role), expire_on_commit=False)
        with _lock:
            factory = _factories.setdefault(role, factory)
    return factory


def dispose_engines() -> None:
    """Закрывает все пулы процесса. Безопасно вызывать, даже если движков не было."""
    with _lock:
        engines = list(_engines.values())
        _engines.clear()
        _factories.clear()
    for engine in engines:
        engine.dispose()


def get_db() -> Iterator[Session]:
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


DbSession = Annotated[Session, Depends(get_db)]


def get_db_factory() -> sessionmaker[Session]:
    """Фабрика сессий для потоковых ответов: сессия живёт, пока идёт поток, а не запрос."""
    return get_session_factory()


DbFactory = Annotated[sessionmaker[Session], Depends(get_db_factory)]
