"""Подключение к БД. Движок создаётся лениво, отдельный пул на роль процесса.

Роли: api (uvicorn), worker (воркер очереди), script (ручные скрипты). Размеры пулов —
из настроек (DB_POOL_SIZE и т. п., см. app/core/config.py): общий лимит клиентов
Supabase Session pooler (15 на Free) должен вмещать все процессы с запасом.
При завершении процесса пулы закрываются (dispose_engines): API — в lifespan,
воркер и скрипты — в finally, в том числе при Ctrl+C.
"""

import logging
import random
import socket
import threading
import time
from collections.abc import Callable, Iterator
from typing import Annotated, Any, Literal

from fastapi import Depends
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.exc import DisconnectionError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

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
        # Проверка соединения перед выдачей — своя, ленивая (install_lazy_ping).
        "pool_pre_ping": False,
        "pool_size": pool_size,
        "max_overflow": max_overflow,
        "pool_timeout": settings.db_pool_timeout_sec,
        "pool_recycle": settings.db_pool_recycle_sec,
        # Видно в pg_stat_activity.application_name: какой процесс держит соединения.
        "connect_args": {
            "connect_timeout": settings.db_connect_timeout_sec,
            "application_name": f"preflight-{role}",
        },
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
            install_lazy_ping(engine, settings.db_ping_idle_sec)
            install_statement_timeout(engine, statement_timeout_sec(settings, role))
            install_dns_memory(engine)
            _engines[role] = engine
        return engine


# Последние адреса серверов базы, которые удалось узнать (на процесс).
_known_addresses: dict[str, list[str]] = {}
DNS_ATTEMPTS = 3


def resolve_with_memory(
    host: str,
    port: int,
    *,
    lookup: Callable[..., list[Any]] = socket.getaddrinfo,
    sleep: Callable[[float], None] = time.sleep,
) -> str | None:
    """None — имя разрешается, подключаться обычным путём. Иначе — запомненный адрес.

    25.11.2026 DNS роутера временами не отвечал (getaddrinfo, 11002), и воркер терял базу:
    «База недоступна», «Не удалось отметить задачу». Адреса пулера меняются редко, поэтому
    при сбое DNS подключаемся к последнему известному.
    """
    for attempt in range(DNS_ATTEMPTS):
        try:
            found = lookup(host, port, type=socket.SOCK_STREAM)
        except OSError:
            if attempt + 1 < DNS_ATTEMPTS:
                sleep(0.5)
            continue
        _known_addresses[host] = [str(item[4][0]) for item in found]
        return None
    known = _known_addresses.get(host)
    if not known:
        return None  # подключение само сообщит об ошибке DNS
    logger.warning("DNS не отвечает, подключаемся к последнему известному адресу базы")
    return random.choice(known)


def install_dns_memory(engine: Engine) -> None:
    @event.listens_for(engine, "do_connect")
    def _connect(_dialect: Any, _record: Any, _cargs: Any, cparams: dict[str, Any]) -> None:
        host = cparams.get("host")
        if not isinstance(host, str) or "hostaddr" in cparams:
            return
        address = resolve_with_memory(host, int(cparams.get("port") or 5432))
        if address is not None:
            # host остаётся для TLS, hostaddr отменяет запрос к DNS.
            cparams["hostaddr"] = address


def statement_timeout_sec(settings: Settings, role: DbRole) -> int | None:
    """Предел одного запроса для роли; скриптам — без предела (разовые долгие выборки)."""
    if role == "worker":
        return settings.worker_db_statement_timeout_sec
    if role == "script":
        return None
    return settings.db_statement_timeout_sec


def install_statement_timeout(engine: Engine, seconds: int | None) -> None:
    """statement_timeout на сеанс при подключении (Session pooler: сеанс — свой, SET
    действует до закрытия соединения). Отменённый запрос — OperationalError → 503."""
    if seconds is None or engine.dialect.name != "postgresql":
        return

    @event.listens_for(engine, "connect")
    def _set_timeout(dbapi_connection: Any, _record: Any) -> None:
        apply_statement_timeout(dbapi_connection, seconds)


def apply_statement_timeout(dbapi_connection: Any, seconds: int) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute(f"SET statement_timeout = {int(seconds) * 1000}")
    finally:
        cursor.close()
    # psycopg 3 открывает транзакцию и для SET: закрываем, чтобы соединение было чистым.
    dbapi_connection.commit()


def install_lazy_ping(
    engine: Engine, idle_sec: float, clock: Callable[[], float] = time.monotonic
) -> None:
    """Проверка соединения (SELECT 1) только после простоя дольше idle_sec.

    Обычный pool_pre_ping тратит обращение к базе при каждой выдаче соединения, а их за
    одну проверку ролика десятки (каждый коммит возвращает соединение в пул). Соединение,
    которое использовалось только что, живо; долго простоявшее проверяется, как раньше,
    и при обрыве заменяется новым (DisconnectionError — пул сам переподключается).
    """

    @event.listens_for(engine, "checkin")
    def _checked_in(_dbapi_connection: Any, record: Any) -> None:
        record.info["checked_in_at"] = clock()

    @event.listens_for(engine, "checkout")
    def _checked_out(dbapi_connection: Any, record: Any, _proxy: Any) -> None:
        returned = record.info.get("checked_in_at")
        if returned is None or clock() - returned < idle_sec:
            return
        try:
            alive = engine.dialect.do_ping(dbapi_connection)
        except Exception as exc:  # драйвер бросает свои классы ошибок соединения
            raise DisconnectionError() from exc
        if not alive:
            raise DisconnectionError()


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


def read_without_transaction(db: Session) -> None:
    """Частое чтение без BEGIN и ROLLBACK: каждое — ещё одно обращение к далёкой базе.

    Только для PostgreSQL и до первого запроса в сессии; записи так делать нельзя.
    """
    bind = db.get_bind()
    if bind.dialect.name == "postgresql" and not db.in_transaction():
        db.connection(execution_options={"isolation_level": "AUTOCOMMIT"})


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
