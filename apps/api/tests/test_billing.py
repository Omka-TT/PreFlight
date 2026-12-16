"""Оплата по QR с подтверждением в Telegram: платёж, чек, «Я оплатил», кнопки админа, период."""

import datetime as dt
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import AccessPeriod, Payment, Profile, UsageEvent
from app.main import app
from app.routers import payments as payments_router
from app.services import billing as billing_service
from app.services import entitlements
from app.services import jobs as jobs_service
from app.services.telegram import TelegramError, get_telegram
from tests.conftest import AuthHeaders, FakeStorage

USER_A = uuid.UUID("aaaaaaaa-0000-4000-8000-0000000000a1")
USER_B = uuid.UUID("bbbbbbbb-0000-4000-8000-0000000000b2")
ADMIN = 777
SECRET = "webhook-secret"
NOW = dt.datetime(2026, 11, 29, 12, 0, tzinfo=dt.UTC)


class FakeTelegram:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.closed: list[dict[str, Any]] = []
        self.answers: list[str] = []
        self.fail = False

    def send_payment(
        self,
        chat_id: int,
        text: str,
        buttons: list[tuple[str, str]],
        photo: bytes | None,
        photo_name: str | None = None,
    ) -> int:
        if self.fail:
            raise TelegramError("Telegram недоступен")
        self.sent.append(
            {
                "chat_id": chat_id,
                "text": text,
                "buttons": buttons,
                "photo": photo,
                "name": photo_name,
            }
        )
        return 1000 + len(self.sent)

    def close_payment(self, chat_id: int, message_id: int, text: str, *, has_photo: bool) -> None:
        self.closed.append({"message_id": message_id, "text": text, "has_photo": has_photo})

    def answer_callback(self, callback_id: str, text: str) -> None:
        self.answers.append(text)

    def get_updates(self, offset: int | None, timeout_sec: int) -> list[dict[str, Any]]:
        return []


@pytest.fixture
def telegram(
    client: TestClient, receipts: FakeStorage, monkeypatch: pytest.MonkeyPatch
) -> Iterator[FakeTelegram]:
    monkeypatch.setenv("TELEGRAM_ADMIN_CHAT_ID", str(ADMIN))
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", SECRET)
    get_settings.cache_clear()
    fake = FakeTelegram()
    app.dependency_overrides[payments_router._telegram] = lambda: fake
    app.dependency_overrides[jobs_service.get_clock] = lambda: lambda: NOW
    fake.receipts = receipts  # type: ignore[attr-defined]
    yield fake
    for dep in (payments_router._telegram, jobs_service.get_clock):
        app.dependency_overrides.pop(dep, None)


def _open(client: TestClient, headers: dict[str, str], offer: str | None = None) -> dict[str, Any]:
    request = {"offer": offer} if offer is not None else None
    response = client.post("/api/v1/payments", headers=headers, json=request)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def _press(client: TestClient, data: str, sender: int = ADMIN, secret: str = SECRET) -> int:
    update = {"update_id": 1, "callback_query": {"id": "cb", "from": {"id": sender}, "data": data}}
    response = client.post(
        "/api/v1/telegram/webhook", json=update, headers={"X-Telegram-Bot-Api-Secret-Token": secret}
    )
    return response.status_code


def test_payment_has_code_and_offer_snapshot_and_is_reused(
    client: TestClient, auth_headers: AuthHeaders, telegram: FakeTelegram
) -> None:
    headers = auth_headers(USER_A)
    first = _open(client, headers)
    again = _open(client, headers)

    assert first["id"] == again["id"]
    assert first["payment_code"] == again["payment_code"]
    assert first["payment_code"].startswith("PAY-") and len(first["payment_code"]) == 10
    # Без выбора — Creator (внутренний тариф starter): 599 сом, 30 дней, 30 проверок.
    assert (first["amount"], first["currency"], first["days"], first["reviews"]) == (
        599,
        "KGS",
        30,
        30,
    )
    assert first["plan"] == "starter"
    assert first["status"] == "pending" and first["submitted"] is False
    billing = client.get("/api/v1/billing", headers=headers).json()
    assert billing["payment"]["id"] == first["id"]
    assert billing["access"]["active"] is False
    offers = {o["key"]: o for o in billing["offers"]}
    assert (offers["creator"]["price"], offers["creator"]["reviews"]) == (599, 30)
    assert (offers["pro"]["price"], offers["pro"]["reviews"], offers["pro"]["plan"]) == (
        999,
        60,
        "pro",
    )
    assert (offers["creator"]["coach_messages"], offers["pro"]["coach_messages"]) == (50, 60)
    assert offers["creator"]["free_coach_messages"] == 10
    assert billing["offer"]["key"] == "creator"


def test_choosing_another_plan_replaces_unsent_payment_only(
    client: TestClient, db: Session, auth_headers: AuthHeaders, telegram: FakeTelegram
) -> None:
    headers = auth_headers(USER_A)
    creator = _open(client, headers)
    pro = _open(client, headers, "pro")
    # Платёж — неизменяемый снимок: другой тариф — новый платёж с новым кодом, цена из
    # plans.yaml, не из запроса. Старый остаётся в истории как заменённый.
    assert pro["id"] != creator["id"] and pro["payment_code"] != creator["payment_code"]
    assert (pro["amount"], pro["reviews"], pro["plan"]) == (999, 60, "pro")
    old = db.get(Payment, uuid.UUID(creator["id"]))
    assert old is not None and (old.status, old.decided_by) == ("rejected", "superseded")
    assert (int(old.amount), old.plan) == (599, "starter")
    assert (
        client.post("/api/v1/payments", headers=headers, json={"offer": "free"}).status_code == 422
    )
    assert (
        client.post(
            "/api/v1/payments", headers=headers, json={"offer": "pro", "amount": 1}
        ).status_code
        == 422
    )
    client.post(f"/api/v1/payments/{pro['id']}/submit", headers=headers)
    # Отправленный админу платёж другим тарифом не заменяется.
    response = client.post("/api/v1/payments", headers=headers, json={"offer": "creator"})
    assert response.status_code == 409
    assert _open(client, headers, "pro")["id"] == pro["id"]


def test_submit_with_receipt_notifies_admin_once(
    client: TestClient, db: Session, auth_headers: AuthHeaders, telegram: FakeTelegram
) -> None:
    headers = auth_headers(USER_A)
    db.add(Profile(id=USER_A, email="a@example.com"))
    db.commit()
    payment = _open(client, headers)
    upload = client.post(
        f"/api/v1/payments/{payment['id']}/receipt",
        headers=headers,
        json={"content_type": "image/png", "size_bytes": 1000},
    )
    assert upload.status_code == 200
    receipts: FakeStorage = telegram.receipts  # type: ignore[attr-defined]
    path = f"{USER_A}/{payment['id']}.png"
    assert receipts.signed_paths == [path]
    receipts.contents[path] = b"png-bytes"
    receipts.put(path, 9, "image/png")

    for _ in range(2):
        response = client.post(f"/api/v1/payments/{payment['id']}/submit", headers=headers)
        assert response.status_code == 200
        assert response.json()["submitted"] is True
        assert response.json()["has_receipt"] is True

    assert len(telegram.sent) == 1
    message = telegram.sent[0]
    assert message["chat_id"] == ADMIN
    assert message["photo"] == b"png-bytes"
    assert (
        "599 KGS" in message["text"]
        and "Creator" in message["text"]
        and "a@example.com" in message["text"]
    )
    assert payment["payment_code"] in message["text"]
    assert message["buttons"] == [
        ("✅ Подтвердить", f"approve_{payment['id']}"),
        ("❌ Отклонить", f"reject_{payment['id']}"),
    ]


def test_receipt_must_be_small_image(
    client: TestClient, auth_headers: AuthHeaders, telegram: FakeTelegram
) -> None:
    headers = auth_headers(USER_A)
    payment = _open(client, headers)
    for body, code in (
        ({"content_type": "application/pdf", "size_bytes": 100}, 422),
        ({"content_type": "image/png", "size_bytes": 6 * 1024 * 1024}, 413),
    ):
        response = client.post(
            f"/api/v1/payments/{payment['id']}/receipt", headers=headers, json=body
        )
        assert response.status_code == code


def test_telegram_down_leaves_payment_unsent_and_retry_works(
    client: TestClient, auth_headers: AuthHeaders, telegram: FakeTelegram
) -> None:
    headers = auth_headers(USER_A)
    payment = _open(client, headers)
    telegram.fail = True
    failed = client.post(f"/api/v1/payments/{payment['id']}/submit", headers=headers)
    assert failed.status_code == 503

    telegram.fail = False
    ok = client.post(f"/api/v1/payments/{payment['id']}/submit", headers=headers)
    assert ok.status_code == 200 and ok.json()["submitted"] is True
    assert len(telegram.sent) == 1


def test_approve_extends_same_plan_from_its_end(
    client: TestClient, db: Session, auth_headers: AuthHeaders, telegram: FakeTelegram
) -> None:
    headers = auth_headers(USER_A)
    # Уже оплаченный Creator до NOW+5 дней: новая оплата Creator продлевает от его конца.
    db.add(
        AccessPeriod(
            user_id=USER_A,
            plan="starter",
            starts_at=NOW - dt.timedelta(days=25),
            ends_at=NOW + dt.timedelta(days=5),
            reviews_limit=30,
            reviews_used=10,
            granted_by="script",
        )
    )
    db.commit()
    payment = _open(client, headers)
    client.post(f"/api/v1/payments/{payment['id']}/submit", headers=headers)

    assert _press(client, f"approve_{payment['id']}") == 200
    assert _press(client, f"approve_{payment['id']}") == 200  # повтор нажатия

    db.expire_all()
    periods = db.scalars(
        select(AccessPeriod).where(AccessPeriod.user_id == USER_A).order_by(AccessPeriod.ends_at)
    ).all()
    assert len(periods) == 2
    new = periods[1]
    assert new.starts_at.replace(tzinfo=dt.UTC) == NOW + dt.timedelta(days=5)
    assert new.ends_at.replace(tzinfo=dt.UTC) == NOW + dt.timedelta(days=35)
    assert (new.plan, new.reviews_limit, new.payment_id is not None) == ("starter", 30, True)
    stored = db.get(Payment, uuid.UUID(payment["id"]))
    assert stored is not None and stored.status == "approved" and stored.decided_by == str(ADMIN)
    assert telegram.closed[0]["text"].endswith("✅ Подтверждено")
    assert telegram.answers == ["✅ Подтверждено", "Уже решено"]
    status = client.get(f"/api/v1/payments/{payment['id']}", headers=headers).json()
    assert status["status"] == "approved"
    access = client.get("/api/v1/billing", headers=headers).json()["access"]
    assert access["active"] is True and access["reviews_left"] == 20
    assert access["plan"] == "starter"
    # После конца первого периода — новые 30 проверок до NOW+35.
    later = billing_service.access_summary(db, USER_A, NOW + dt.timedelta(days=10))
    assert later.active and later.reviews_left == 30
    assert later.ends_at is not None
    assert later.ends_at.replace(tzinfo=dt.UTC) == NOW + dt.timedelta(days=35)
    kinds = {e.kind for e in db.scalars(select(UsageEvent).where(UsageEvent.user_id == USER_A))}
    assert {"payment_submitted", "access_granted"} <= kinds


def test_upgrade_to_pro_starts_now_and_keeps_creator_days(
    client: TestClient, db: Session, auth_headers: AuthHeaders, telegram: FakeTelegram
) -> None:
    headers = auth_headers(USER_A)
    db.add(
        AccessPeriod(
            user_id=USER_A,
            plan="starter",
            starts_at=NOW - dt.timedelta(days=10),
            ends_at=NOW + dt.timedelta(days=20),
            reviews_limit=30,
            reviews_used=12,
            granted_by="script",
        )
    )
    db.commit()
    payment = _open(client, headers, "pro")
    client.post(f"/api/v1/payments/{payment['id']}/submit", headers=headers)
    assert _press(client, f"approve_{payment['id']}") == 200

    db.expire_all()
    periods = db.scalars(
        select(AccessPeriod).where(AccessPeriod.user_id == USER_A).order_by(AccessPeriod.starts_at)
    ).all()
    pro, creator = periods
    # Pro — сразу, на 30 дней; оставшиеся 20 дней Creator — после него, использованное то же.
    assert (pro.plan, pro.reviews_limit) == ("pro", 60)
    assert pro.starts_at.replace(tzinfo=dt.UTC) == NOW
    assert pro.ends_at.replace(tzinfo=dt.UTC) == NOW + dt.timedelta(days=30)
    assert creator.starts_at.replace(tzinfo=dt.UTC) == NOW + dt.timedelta(days=30)
    assert creator.ends_at.replace(tzinfo=dt.UTC) == NOW + dt.timedelta(days=50)
    assert creator.reviews_used == 12
    access = client.get("/api/v1/billing", headers=headers).json()["access"]
    assert (access["plan"], access["reviews_left"], access["reviews_limit"]) == ("pro", 60, 60)
    me = client.get("/api/v1/me", headers=headers).json()
    assert me["plan"] == "pro"
    after = billing_service.access_summary(db, USER_A, NOW + dt.timedelta(days=31))
    assert (after.plan, after.reviews_left) == ("starter", 18)


def test_overlapping_periods_use_the_higher_plan(db: Session) -> None:
    for plan, limit in (("starter", 30), ("pro", 100)):
        db.add(
            AccessPeriod(
                user_id=USER_A,
                plan=plan,
                starts_at=NOW - dt.timedelta(days=1),
                ends_at=NOW + dt.timedelta(days=10 if plan == "starter" else 20),
                reviews_limit=limit,
                granted_by="script",
            )
        )
    db.commit()
    assert entitlements.effective_plan(db, USER_A, "free", NOW) == "pro"
    summary = billing_service.access_summary(db, USER_A, NOW)
    assert (summary.plan, summary.reviews_limit) == ("pro", 100)
    entitlements.charge(db, USER_A, entitlements.FreeKey.of(None), "paid", NOW)
    db.commit()
    used = {p.plan: p.reviews_used for p in db.scalars(select(AccessPeriod))}
    assert used == {"pro": 1, "starter": 0}


def test_reject_marks_payment_and_gives_no_access(
    client: TestClient, db: Session, auth_headers: AuthHeaders, telegram: FakeTelegram
) -> None:
    headers = auth_headers(USER_A)
    payment = _open(client, headers)
    client.post(f"/api/v1/payments/{payment['id']}/submit", headers=headers)

    assert _press(client, f"reject_{payment['id']}") == 200

    assert client.get(f"/api/v1/payments/{payment['id']}", headers=headers).json()["status"] == (
        "rejected"
    )
    assert db.scalars(select(AccessPeriod)).all() == []
    assert telegram.closed[0]["text"].endswith("❌ Отклонено")
    # После отказа можно открыть новый платёж с новым кодом.
    assert _open(client, headers)["id"] != payment["id"]


def test_webhook_needs_secret_and_admin(
    client: TestClient, db: Session, auth_headers: AuthHeaders, telegram: FakeTelegram
) -> None:
    payment = _open(client, auth_headers(USER_A))
    assert _press(client, f"approve_{payment['id']}", secret="wrong") == 401
    assert _press(client, f"approve_{payment['id']}", sender=12345) == 200
    assert telegram.answers == ["Нет доступа"]
    db.expire_all()
    stored = db.get(Payment, uuid.UUID(payment["id"]))
    assert stored is not None and stored.status == "pending"


def test_other_user_cannot_see_or_submit_payment(
    client: TestClient, auth_headers: AuthHeaders, telegram: FakeTelegram
) -> None:
    payment = _open(client, auth_headers(USER_A))
    other = auth_headers(USER_B)
    for method, path in (
        ("GET", ""),
        ("POST", "/submit"),
    ):
        response = client.request(method, f"/api/v1/payments/{payment['id']}{path}", headers=other)
        assert response.status_code == 404
    receipt = client.post(
        f"/api/v1/payments/{payment['id']}/receipt",
        headers=other,
        json={"content_type": "image/png", "size_bytes": 10},
    )
    assert receipt.status_code == 404
    assert telegram.sent == []


def test_callback_data_parsing() -> None:
    payment_id = uuid.uuid4()
    assert billing_service.parse_callback(f"approve_{payment_id}") == ("approve", payment_id)
    assert billing_service.parse_callback(f"reject_{payment_id}") == ("reject", payment_id)
    for bad in ("approve_x", "delete_" + str(payment_id), ""):
        assert billing_service.parse_callback(bad) is None


def test_receipt_can_be_uploaded_again_after_failed_submit(
    client: TestClient, auth_headers: AuthHeaders, receipts: FakeStorage, telegram: FakeTelegram
) -> None:
    """Регрессия 29.11.2026: чек загрузился, Telegram не ответил, а повторное «Я оплатил»
    получало «Хранилище не ответило»: Storage не перезаписывает файл по подписанной ссылке."""
    headers = auth_headers(USER_A)
    payment = _open(client, headers)
    path = f"{USER_A}/{payment['id']}.png"
    url = f"/api/v1/payments/{payment['id']}/receipt"
    body = {"content_type": "image/png", "size_bytes": 1000}
    assert client.post(url, headers=headers, json=body).status_code == 200
    receipts.contents[path] = b"first"
    receipts.put(path, 5, "image/png")
    telegram.fail = True
    submit = f"/api/v1/payments/{payment['id']}/submit"
    assert client.post(submit, headers=headers).status_code == 503

    telegram.fail = False
    assert client.post(url, headers=headers, json=body).status_code == 200
    receipts.contents[path] = b"second"
    receipts.put(path, 6, "image/png")
    ok = client.post(submit, headers=headers)

    assert ok.status_code == 200
    assert telegram.sent[-1]["photo"] == b"second"
    assert telegram.sent[-1]["name"] == f"{payment['id']}.png"


def test_submit_without_bot_token_is_clear_503(
    client: TestClient, auth_headers: AuthHeaders, monkeypatch: pytest.MonkeyPatch
) -> None:
    """API запущен до того, как в .env появился токен бота: понятный 503, а не 500."""
    monkeypatch.setenv("TELEGRAM_ADMIN_CHAT_ID", str(ADMIN))
    get_settings.cache_clear()
    get_telegram.cache_clear()
    monkeypatch.setattr(
        "app.services.telegram.get_settings",
        lambda: get_settings().model_copy(update={"telegram_bot_token": None}),
    )
    headers = auth_headers(USER_A)
    payment = _open(client, headers)
    response = client.post(f"/api/v1/payments/{payment['id']}/submit", headers=headers)
    get_telegram.cache_clear()
    assert response.status_code == 503
    assert "Оплата временно недоступна" in response.json()["detail"]


def test_period_lengths_split_the_paid_term() -> None:
    assert billing_service.period_lengths(365, 30) == [30] * 11 + [35]
    assert billing_service.period_lengths(30, 30) == [30]
    assert billing_service.period_lengths(30, None) == [30]
    assert billing_service.period_lengths(59, 30) == [59]
    assert sum(billing_service.period_lengths(400, 30)) == 400
