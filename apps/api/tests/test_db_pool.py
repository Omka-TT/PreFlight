"""Пулы соединений и их освобождение.

Лимит клиентов Supabase Session pooler — 15 на Free (EMAXCONNSESSION при превышении).
Проверяем размеры пулов, общий бюджет и то, что потоковый ответ тренера не держит
соединение, пока отвечает модель, и закрывает сессию при ошибке и обрыве.
"""

import uuid
from collections.abc import Iterator, Sequence
from typing import Any, ClassVar

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.db import session as db_session
from app.db.session import dispose_engines, engine_options, max_connections
from app.main import app
from app.routers.agent import _finish_stream
from app.services.external import ExternalServiceError
from tests.agent_fakes import ScriptedModel, Turn, _call
from tests.conftest import AuthHeaders

USER_A = uuid.UUID("aaaaaaaa-0000-4000-8000-000000000001")
# Лимит пулера и запас под Alembic (NullPool, 1), psql и перекрытие процессов
# при перезапуске uvicorn --reload.
POOLER_LIMIT = 15
RESERVED = 4


def _settings(**overrides: Any) -> Settings:
    return Settings(_env_file=None, **overrides)


# ---------- Размеры пулов ----------


def test_default_pool_sizes_per_role() -> None:
    settings = _settings()
    api = engine_options(settings, "api")
    worker = engine_options(settings, "worker")
    script = engine_options(settings, "script")

    assert (api["pool_size"], api["max_overflow"]) == (3, 2)
    assert (worker["pool_size"], worker["max_overflow"]) == (2, 0)
    assert (script["pool_size"], script["max_overflow"]) == (1, 0)
    for options in (api, worker, script):
        # Своя ленивая проверка вместо pre_ping на каждую выдачу (install_lazy_ping).
        assert options["pool_pre_ping"] is False
        assert options["pool_recycle"] == 300
        assert options["pool_timeout"] == 10
    assert api["connect_args"]["application_name"] == "preflight-api"
    assert worker["connect_args"]["application_name"] == "preflight-worker"


def test_all_processes_fit_pooler_limit_with_headroom() -> None:
    settings = _settings()
    # API + воркер + один скрипт одновременно.
    total = sum(max_connections(settings, role) for role in ("api", "worker", "script"))

    assert total == 8
    assert total + RESERVED <= POOLER_LIMIT


def test_pool_sizes_come_from_settings() -> None:
    settings = _settings(db_pool_size=4, db_max_overflow=0, db_pool_recycle_sec=120)

    options = engine_options(settings, "api")

    assert (options["pool_size"], options["max_overflow"], options["pool_recycle"]) == (4, 0, 120)


def test_statement_timeout_per_role_and_sql_on_connect() -> None:
    settings = _settings()
    assert db_session.statement_timeout_sec(settings, "api") == 30
    assert db_session.statement_timeout_sec(settings, "worker") == 60
    assert db_session.statement_timeout_sec(settings, "script") is None

    class Cursor:
        def __init__(self, log: list[str]) -> None:
            self.log = log

        def execute(self, sql: str) -> None:
            self.log.append(sql)

        def close(self) -> None:
            self.log.append("close")

    class Connection:
        def __init__(self) -> None:
            self.log: list[str] = []

        def cursor(self) -> Cursor:
            return Cursor(self.log)

        def commit(self) -> None:
            self.log.append("commit")

    connection = Connection()
    db_session.apply_statement_timeout(connection, 30)
    assert connection.log == ["SET statement_timeout = 30000", "close", "commit"]


def test_postgres_engine_is_built_with_limits_without_connecting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("psycopg")
    settings = _settings(database_url="postgresql://u:p@127.0.0.1:1/db")
    monkeypatch.setattr(db_session, "get_settings", lambda: settings)
    dispose_engines()
    try:
        engine = db_session.get_engine("worker")
        pool: Any = engine.pool
        assert pool.size() == 2
        assert pool._max_overflow == 0
        assert pool._pre_ping is False
        assert db_session.get_engine("worker") is engine
    finally:
        dispose_engines()
    assert db_session._engines == {}


# ---------- Поток тренера ----------


class TrackingSession(Session):
    created: ClassVar[list["TrackingSession"]] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.closed = False
        TrackingSession.created.append(self)

    def close(self) -> None:
        self.closed = True
        super().close()


@pytest.fixture
def tracked(engine: Engine) -> Iterator[list[TrackingSession]]:
    from app.db.session import get_db_factory

    TrackingSession.created = []
    factory = sessionmaker(bind=engine, class_=TrackingSession, expire_on_commit=False)
    previous = app.dependency_overrides.get(get_db_factory)
    app.dependency_overrides[get_db_factory] = lambda: factory
    yield TrackingSession.created
    if previous is not None:
        app.dependency_overrides[get_db_factory] = previous


class WatchingModel(ScriptedModel):
    """Запоминает, была ли открыта транзакция у сессий потока в момент вызова модели."""

    def __init__(self, turns: list[Turn], sessions: list[TrackingSession]) -> None:
        super().__init__(turns)
        self.sessions = sessions
        self.in_transaction: list[bool] = []

    def stream_turn(self, **kwargs: Any) -> Iterator[Any]:
        self.in_transaction.append(any(s.in_transaction() for s in self.sessions))
        return super().stream_turn(**kwargs)


def _chat(client: TestClient, auth_headers: AuthHeaders) -> list[str]:
    response = client.post(
        "/api/v1/agent/chat", headers=auth_headers(USER_A), json={"message": "Привет"}
    )
    return [line for line in response.text.splitlines() if line.strip()]


def test_model_is_called_without_open_transaction(
    client: TestClient, auth_headers: AuthHeaders, use_model: Any, tracked: list[TrackingSession]
) -> None:
    model = WatchingModel(
        [Turn(text="Смотрю. ", calls=(_call("get_user_history"),)), Turn(text="Готово.")],
        tracked,
    )
    use_model(model=model)

    lines = _chat(client, auth_headers)

    assert '"done"' in lines[-1]
    # Два шага: до и после инструмента. Ни на одном соединение не занято.
    assert model.in_transaction == [False, False]
    assert tracked and all(s.closed for s in tracked)


def test_session_is_closed_when_model_fails(
    client: TestClient, auth_headers: AuthHeaders, use_model: Any, tracked: list[TrackingSession]
) -> None:
    model = WatchingModel(
        [
            Turn(
                text="Начинаю",
                error=ExternalServiceError("Gemini", "Ответ оборвался", retryable=True),
                error_after_text=True,
            ),
            # Повтор после обрыва тоже падает: итог — ошибка.
            Turn(error=ExternalServiceError("Gemini", "Ответ оборвался", retryable=True)),
        ],
        tracked,
    )
    use_model(model=model)

    lines = _chat(client, auth_headers)

    assert '"error"' in lines[-1]
    assert tracked and all(s.closed for s in tracked)
    assert not any(s.in_transaction() for s in tracked)


def test_finish_stream_closes_unfinished_generator_and_session(engine: Engine) -> None:
    session = TrackingSession(bind=engine)
    finished: list[str] = []

    def events() -> Iterator[dict[str, Any]]:
        try:
            yield {"type": "text", "text": "a"}
            yield {"type": "text", "text": "b"}
        finally:
            finished.append("closed")

    stream = events()
    next(stream)  # клиент получил первую строку и отключился

    _finish_stream(stream, session)

    assert finished == ["closed"]
    assert session.closed is True


def test_finish_stream_tolerates_plain_iterators(engine: Engine) -> None:
    session = TrackingSession(bind=engine)
    items: Sequence[dict[str, Any]] = [{"type": "done"}]

    _finish_stream(iter(items), session)

    assert session.closed is True


# ---------- Ленивая проверка соединения ----------


def test_connection_is_pinged_only_after_idle(engine: Engine) -> None:
    from sqlalchemy import create_engine, text
    from sqlalchemy.pool import QueuePool

    now = [0.0]
    pings: list[int] = []
    test_engine = create_engine("sqlite+pysqlite://", poolclass=QueuePool, pool_size=1)
    original = test_engine.dialect.do_ping

    def counting_ping(connection: Any) -> bool:
        pings.append(1)
        return original(connection)

    test_engine.dialect.do_ping = counting_ping  # type: ignore[method-assign,assignment]
    db_session.install_lazy_ping(test_engine, 30, clock=lambda: now[0])
    try:
        for advance in (0.0, 5.0, 31.0, 1.0):
            now[0] += advance
            with test_engine.connect() as connection:
                connection.execute(text("SELECT 1"))
    finally:
        test_engine.dispose()

    # Новое соединение и через 5 с — без проверки; после 31 с простоя — одна проверка.
    assert len(pings) == 1


def test_dead_idle_connection_is_replaced(engine: Engine) -> None:
    from sqlalchemy import create_engine, text
    from sqlalchemy.pool import QueuePool

    now = [0.0]
    test_engine = create_engine("sqlite+pysqlite://", poolclass=QueuePool, pool_size=1)
    calls: list[int] = []

    def dead_once(_connection: Any) -> bool:
        calls.append(1)
        return len(calls) > 1

    test_engine.dialect.do_ping = dead_once  # type: ignore[method-assign,assignment]
    db_session.install_lazy_ping(test_engine, 30, clock=lambda: now[0])
    try:
        with test_engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        now[0] += 60
        with test_engine.connect() as connection:
            assert connection.execute(text("SELECT 1")).scalar() == 1
    finally:
        test_engine.dispose()
    assert calls == [1]


# ---------- Сбой DNS ----------


def test_dns_failure_uses_last_known_address(monkeypatch: pytest.MonkeyPatch) -> None:
    import socket

    monkeypatch.setattr(db_session, "_known_addresses", {})
    pauses: list[float] = []

    def works(host: str, port: int, **_kw: Any) -> list[Any]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.7", port))]

    def broken(*_args: Any, **_kw: Any) -> list[Any]:
        raise socket.gaierror(11002, "getaddrinfo failed")

    # Адрес ещё неизвестен: подключение само сообщит об ошибке.
    assert db_session.resolve_with_memory("db", 5432, lookup=broken, sleep=pauses.append) is None
    assert db_session.resolve_with_memory("db", 5432, lookup=works, sleep=pauses.append) is None
    address = db_session.resolve_with_memory("db", 5432, lookup=broken, sleep=pauses.append)
    assert address == "10.0.0.7"
