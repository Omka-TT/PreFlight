import datetime as dt
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.jwt_verifier import TokenVerifier
from app.core.plans import get_plans
from app.core.security import get_token_verifier
from app.db.models import Base
from app.db.session import get_db, get_db_factory
from app.main import app
from app.services import eta as eta_service
from app.services.storage import (
    StorageError,
    StorageObjectMissing,
    StoredObject,
    get_cover_storage,
    get_receipt_storage,
    get_storage,
)
from tests.agent_fakes import agent_config, use_model  # noqa: F401 — общие фикстуры тренера
from tests.jwt_helpers import AUDIENCE, ISSUER, generate_key, make_token

REPO_CONFIG_DIR = Path(__file__).resolve().parents[3] / "config"

AuthHeaders = Callable[[uuid.UUID], dict[str, str]]


class FakeStorage:
    """Хранилище в памяти: тесты кладут в него «загруженные» файлы."""

    def __init__(self) -> None:
        self.objects: dict[str, StoredObject] = {}
        self.signed_paths: list[str] = []
        self.deleted_paths: list[str] = []
        self.fail_delete = False
        self.fail_download = False
        # Содержимое «загруженных» файлов для скачивания воркером.
        self.contents: dict[str, bytes] = {}
        self.downloads: list[str] = []
        self.fail_upload = False
        self.sign_batches: list[list[str]] = []

    def put(self, path: str, size_bytes: int, content_type: str | None = "video/mp4") -> None:
        self.objects[path] = StoredObject(size_bytes=size_bytes, content_type=content_type)

    def create_signed_upload_url(self, path: str) -> str:
        # Как Supabase: по подписанной ссылке существующий файл не перезаписывается (400).
        if path in self.objects:
            raise StorageError("Хранилище ответило кодом 400")
        self.signed_paths.append(path)
        return f"https://storage.test/object/upload/sign/videos/{path}?token=test-token"

    def get_object_info(self, path: str) -> StoredObject | None:
        return self.objects.get(path)

    def put_file(self, path: str, source: Path, content_type: str = "video/mp4") -> None:
        data = source.read_bytes()
        self.contents[path] = data
        self.put(path, len(data), content_type)

    def delete_object(self, path: str) -> None:
        if self.fail_delete:
            raise StorageError("Хранилище недоступно")
        self.deleted_paths.append(path)
        self.objects.pop(path, None)
        self.contents.pop(path, None)

    def create_signed_download_url(self, path: str, expires_in_sec: int) -> str:
        if path not in self.objects:
            raise StorageObjectMissing("Файл не найден в хранилище")
        return f"https://storage.test/object/sign/videos/{path}?token=read&ttl={expires_in_sec}"

    # Бакет обложек (CoverStorage): загрузка, пакетные подпись и удаление.
    def upload_bytes(self, path: str, data: bytes, content_type: str) -> None:
        if self.fail_upload:
            raise StorageError("Хранилище недоступно")
        self.contents[path] = data
        self.put(path, len(data), content_type)

    def create_signed_download_urls(self, paths: list[str], expires_in_sec: int) -> dict[str, str]:
        self.sign_batches.append(list(paths))
        return {
            path: f"https://storage.test/object/sign/covers/{path}?token=read&ttl={expires_in_sec}"
            for path in paths
            if path in self.objects
        }

    def delete_objects(self, paths: list[str]) -> None:
        for path in paths:
            self.delete_object(path)

    def download_to(self, path: str, target: Path, max_bytes: int) -> int:
        if self.fail_download:
            raise StorageError("Хранилище недоступно")
        if path not in self.contents:
            raise StorageObjectMissing("Файл не найден в хранилище")
        data = self.contents[path]
        if len(data) > max_bytes:
            raise StorageError("Файл в хранилище больше допустимого размера")
        self.downloads.append(path)
        target.write_bytes(data)
        return len(data)


@pytest.fixture(autouse=True)
def _isolated_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Тесты не зависят от каталога запуска и содержимого .env разработчика."""
    monkeypatch.setenv("CONFIG_DIR", str(REPO_CONFIG_DIR))
    # Переключатель разработки из .env владельца не должен снимать лимиты в тестах.
    monkeypatch.setenv("LIMITS_DISABLED", "false")
    monkeypatch.setenv("DEV_NO_LIMITS", "false")
    monkeypatch.setenv("APP_ENV", "development")
    get_settings.cache_clear()
    get_plans.cache_clear()
    eta_service.reset_cache()
    yield
    get_settings.cache_clear()
    get_plans.cache_clear()
    eta_service.reset_cache()


@pytest.fixture(scope="session")
def signing_key() -> ec.EllipticCurvePrivateKey:
    return generate_key()


@pytest.fixture
def engine() -> Iterator[Engine]:
    """SQLite в памяти. Схема auth подключается как отдельная база, как в PostgreSQL."""
    test_engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(test_engine, "connect")
    def _attach_auth_schema(dbapi_connection: Any, _record: Any) -> None:
        dbapi_connection.execute("ATTACH DATABASE ':memory:' AS auth")

    Base.metadata.create_all(test_engine)
    yield test_engine
    test_engine.dispose()


@pytest.fixture
def session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture
def db(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def storage() -> FakeStorage:
    return FakeStorage()


@pytest.fixture
def covers() -> FakeStorage:
    """Бакет обложек — отдельное хранилище, как в Supabase."""
    return FakeStorage()


@pytest.fixture
def receipts() -> FakeStorage:
    """Бакет чеков об оплате."""
    return FakeStorage()


@pytest.fixture
def client(
    session_factory: sessionmaker[Session],
    signing_key: ec.EllipticCurvePrivateKey,
    storage: FakeStorage,
    covers: FakeStorage,
    receipts: FakeStorage,
) -> Iterator[TestClient]:
    public_key = signing_key.public_key()
    verifier = TokenVerifier(
        issuer=ISSUER, audience=AUDIENCE, key_resolver=lambda _token: public_key
    )

    def _get_db() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _get_db
    app.dependency_overrides[get_db_factory] = lambda: session_factory
    app.dependency_overrides[get_token_verifier] = lambda: verifier
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_cover_storage] = lambda: covers
    app.dependency_overrides[get_receipt_storage] = lambda: receipts
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def auth_headers(signing_key: ec.EllipticCurvePrivateKey) -> AuthHeaders:
    """Заголовок с настоящим подписанным токеном: проверка идёт полным путём."""

    def _headers(user_id: uuid.UUID) -> dict[str, str]:
        token = make_token(signing_key, user_id, email=f"{user_id.hex[:8]}@example.com")
        return {"Authorization": f"Bearer {token}"}

    return _headers


def grant_pro(db: Session, user_id: uuid.UUID) -> None:
    """Оплаченный период с запасом (сервисы Pro-функций смотрят на настоящее время)."""
    from app.db.models import AccessPeriod

    db.add(
        AccessPeriod(
            user_id=user_id,
            plan="pro",
            starts_at=dt.datetime(2000, 1, 1, tzinfo=dt.UTC),
            ends_at=dt.datetime(2100, 1, 1, tzinfo=dt.UTC),
            reviews_limit=30,
            granted_by="script",
        )
    )
    db.commit()
