"""«Удалить все мои данные»: что удаляется, что остаётся, сбой хранилища, удаление аккаунта."""

import datetime as dt
import json
import uuid
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import (
    AccessPeriod,
    AgentRun,
    BrandProfile,
    ChatMessage,
    FeatureInterest,
    FreeAllowance,
    Payment,
    Profile,
    Project,
    Report,
    ScheduledPost,
    Transcript,
    UsageCounter,
    UsageEvent,
    UserNote,
    Video,
)
from app.main import app
from app.services.account import DataDeletionFailed, SupabaseAuthAdmin, get_auth_admin
from tests.conftest import AuthHeaders, FakeStorage

USER_A = uuid.UUID("aaaaaaaa-0000-4000-8000-0000000000a1")
USER_B = uuid.UUID("bbbbbbbb-0000-4000-8000-0000000000b2")
BODY = {"confirm": "delete"}


class FakeAuthAdmin:
    def __init__(self) -> None:
        self.deleted: list[uuid.UUID] = []
        self.fail = False

    def delete_user(self, user_id: uuid.UUID) -> None:
        if self.fail:
            raise DataDeletionFailed("Служба входа недоступна")
        self.deleted.append(user_id)


@pytest.fixture
def auth_admin(client: TestClient) -> Iterator[FakeAuthAdmin]:
    fake = FakeAuthAdmin()
    app.dependency_overrides[get_auth_admin] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_auth_admin, None)


def _fill(db: Session, storage: FakeStorage, covers: FakeStorage, user_id: uuid.UUID) -> None:
    """Проект с проверенной версией, файлами, речью, чатом, заметкой и журналом."""
    project = Project(
        user_id=user_id, mode="review", source_type="upload", title="Ролик", status="ready"
    )
    db.add(project)
    db.flush()
    source = f"{user_id}/{uuid.uuid4()}/source"
    storage.put(source, 100)
    video = Video(project_id=project.id, user_id=user_id, status="reviewed", storage_path=source)
    db.add(video)
    db.flush()
    video.cover_path = f"{user_id}/{project.id}/{video.id}.jpg"
    covers.upload_bytes(video.cover_path, b"jpeg", "image/jpeg")
    db.add(Report(video_id=video.id, user_id=user_id, score=70, verdict="medium", report={}))
    db.add(Transcript(video_id=video.id, user_id=user_id, language="ru", words=[]))
    run = AgentRun(user_id=user_id, provider="gemini", model="m")
    db.add(run)
    db.add(ChatMessage(user_id=user_id, role="user", content="привет"))
    db.add(UserNote(user_id=user_id, key="niche", value="игры"))
    db.add(FeatureInterest(user_id=user_id, feature="brand"))
    db.add(BrandProfile(user_id=user_id, niche="games", audience="школьники"))
    db.add(
        ScheduledPost(
            user_id=user_id,
            project_id=project.id,
            platform="tiktok",
            planned_date=dt.date(2026, 12, 1),
        )
    )
    db.add(UsageEvent(user_id=user_id, kind="review", billed=True, plan="free"))
    db.add(UsageCounter(user_id=user_id, period=dt.date(2026, 11, 1), minutes_used=Decimal("2")))
    db.add(FreeAllowance(email_hash=f"hash-{user_id}", reviews_used=2))
    db.commit()


def _count(db: Session, model: Any, user_id: uuid.UUID) -> int:
    db.expire_all()
    count: int | None = db.scalar(select(func.count()).where(model.user_id == user_id))
    return count or 0


def test_delete_all_data_removes_own_data_and_files_only(
    client: TestClient,
    db: Session,
    storage: FakeStorage,
    covers: FakeStorage,
    auth_headers: AuthHeaders,
    auth_admin: FakeAuthAdmin,
) -> None:
    _fill(db, storage, covers, USER_A)
    _fill(db, storage, covers, USER_B)
    for user_id in (USER_A, USER_B):
        client.put("/api/v1/me/name", headers=auth_headers(user_id), json={"display_name": "Имя"})

    response = client.post("/api/v1/me/delete-data", headers=auth_headers(USER_A), json=BODY)

    assert response.status_code == 200, response.text
    assert response.json() == {"projects": 1, "files": 2, "account_deleted": False}
    # Имя — личные данные: стирается, профиль остаётся.
    db.expire_all()
    assert db.get(Profile, USER_A) is not None and db.get(Profile, USER_A).display_name is None  # type: ignore[union-attr]
    assert db.get(Profile, USER_B).display_name == "Имя"  # type: ignore[union-attr]
    for model in (
        Project,
        Video,
        Report,
        Transcript,
        AgentRun,
        ChatMessage,
        UserNote,
        FeatureInterest,
        UsageEvent,
        BrandProfile,
        ScheduledPost,
    ):
        assert _count(db, model, USER_A) == 0, model.__name__
        assert _count(db, model, USER_B) == 1, model.__name__
    # Файлы A удалены, файлы B на месте.
    assert all(str(USER_B) in path for path in storage.objects)
    assert all(str(USER_B) in path for path in covers.objects)
    assert storage.objects and covers.objects
    # Остаются счётчик минут и бесплатные проверки по хешу почты; аккаунт не тронут.
    assert _count(db, UsageCounter, USER_A) == 1
    assert db.get(FreeAllowance, f"hash-{USER_A}") is not None
    assert auth_admin.deleted == []


def test_nothing_is_deleted_if_storage_is_down(
    client: TestClient,
    db: Session,
    storage: FakeStorage,
    covers: FakeStorage,
    auth_headers: AuthHeaders,
    auth_admin: FakeAuthAdmin,
) -> None:
    _fill(db, storage, covers, USER_A)
    covers.fail_delete = True

    response = client.post("/api/v1/me/delete-data", headers=auth_headers(USER_A), json=BODY)

    assert response.status_code == 503
    assert _count(db, Project, USER_A) == 1
    assert _count(db, Report, USER_A) == 1

    covers.fail_delete = False
    again = client.post("/api/v1/me/delete-data", headers=auth_headers(USER_A), json=BODY)
    assert again.status_code == 200
    assert _count(db, Project, USER_A) == 0


def test_delete_account_too(
    client: TestClient,
    db: Session,
    storage: FakeStorage,
    covers: FakeStorage,
    auth_headers: AuthHeaders,
    auth_admin: FakeAuthAdmin,
) -> None:
    _fill(db, storage, covers, USER_A)
    body = {**BODY, "delete_account": True}

    auth_admin.fail = True
    failed = client.post("/api/v1/me/delete-data", headers=auth_headers(USER_A), json=body)
    assert failed.status_code == 503
    assert "аккаунт удалить не удалось" in failed.json()["detail"]

    auth_admin.fail = False
    response = client.post("/api/v1/me/delete-data", headers=auth_headers(USER_A), json=body)
    assert response.status_code == 200
    assert response.json()["account_deleted"] is True
    assert auth_admin.deleted == [USER_A]


def test_delete_requires_confirmation_and_ignores_foreign_ids(
    client: TestClient,
    db: Session,
    storage: FakeStorage,
    covers: FakeStorage,
    auth_headers: AuthHeaders,
    auth_admin: FakeAuthAdmin,
) -> None:
    _fill(db, storage, covers, USER_B)
    headers = auth_headers(USER_A)
    for body in ({}, {"confirm": "yes"}, {**BODY, "user_id": str(USER_B)}):
        assert client.post("/api/v1/me/delete-data", headers=headers, json=body).status_code == 422
    assert client.post("/api/v1/me/delete-data", json=BODY).status_code == 401
    assert _count(db, Project, USER_B) == 1


def test_supabase_admin_deletes_user_and_treats_missing_user_as_done() -> None:
    seen: list[httpx.Request] = []
    codes = iter([200, 404, 500])

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(next(codes), content=json.dumps({}))

    admin = SupabaseAuthAdmin(
        "https://p.supabase.test/auth/v1",
        "service",
        httpx.Client(transport=httpx.MockTransport(handle)),
    )
    admin.delete_user(USER_A)
    admin.delete_user(USER_A)
    with pytest.raises(DataDeletionFailed):
        admin.delete_user(USER_A)
    assert seen[0].method == "DELETE"
    assert seen[0].url.path == f"/auth/v1/admin/users/{USER_A}"
    assert seen[0].headers["authorization"] == "Bearer service"


def test_delete_all_data_removes_receipt_files_but_keeps_payments(
    client: TestClient,
    db: Session,
    receipts: FakeStorage,
    auth_headers: AuthHeaders,
    auth_admin: FakeAuthAdmin,
) -> None:
    payment = Payment(
        user_id=USER_A,
        amount=Decimal("1000"),
        currency="KGS",
        plan="pro",
        days=30,
        reviews=30,
        payment_code="PAY-ABC234",
        status="approved",
        decided_at=dt.datetime(2026, 11, 29, tzinfo=dt.UTC),
        receipt_path=f"{USER_A}/receipt.png",
    )
    db.add(payment)
    db.add(
        AccessPeriod(
            user_id=USER_A,
            plan="pro",
            starts_at=dt.datetime(2026, 11, 29, tzinfo=dt.UTC),
            ends_at=dt.datetime(2026, 12, 29, tzinfo=dt.UTC),
            reviews_limit=30,
            granted_by="telegram",
        )
    )
    db.commit()
    receipts.put(f"{USER_A}/receipt.png", 10, "image/png")

    response = client.post("/api/v1/me/delete-data", headers=auth_headers(USER_A), json=BODY)

    assert response.status_code == 200
    assert receipts.objects == {}
    db.expire_all()
    kept = db.scalars(select(Payment)).one()
    assert (kept.payment_code, kept.status, kept.receipt_path) == ("PAY-ABC234", "approved", None)
    # Оплаченный доступ сохраняется.
    assert _count(db, AccessPeriod, USER_A) == 1
