"""Гонки и старые платежи (аудит b33a3b9, C1 и C3).

C1: пока «Я оплатил» ждёт ответа Telegram, параллельный запрос не может сменить тариф или
сумму платежа: админ всегда подтверждает ровно то, что видел. Параллельный запрос здесь —
вызов сервиса из подменного Telegram в отдельной сессии, то есть ровно в том окне, где
раньше была гонка.

C3: платёж «на проверке» переиспользуется, только если совпадает с текущим предложением
целиком (тариф, сумма, валюта, срок, лимит). Старые Pro 1000 KGS / 30 дней и $140 / 365 дней
не становятся новым Pro 699 KGS и не выдают его.
"""

import datetime as dt
import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.core.plans import get_plans
from app.db.models import AccessPeriod, Payment, Profile
from app.services import billing as billing_service
from app.services.billing import BillingError
from app.services.storage import StorageError
from tests.conftest import AuthHeaders, FakeStorage
from tests.test_billing import (
    ADMIN,
    NOW,
    USER_A,
    FakeTelegram,
    _open,
    _press,
    telegram,  # noqa: F401 — фикстура
)

pytestmark = pytest.mark.usefixtures("telegram")


class HookedTelegram(FakeTelegram):
    """Telegram, внутри отправки которого выполняется «параллельный» запрос."""

    def __init__(self, base: FakeTelegram) -> None:
        super().__init__()
        self.sent = base.sent
        self.during_send: Callable[[], None] | None = None

    def send_payment(
        self,
        chat_id: int,
        text: str,
        buttons: list[tuple[str, str]],
        photo: bytes | None,
        photo_name: str | None = None,
    ) -> int:
        if self.during_send is not None:
            hook, self.during_send = self.during_send, None
            hook()
        return super().send_payment(chat_id, text, buttons, photo, photo_name)


@pytest.fixture
def hooked(telegram: FakeTelegram, receipts: FakeStorage) -> HookedTelegram:  # noqa: F811
    from app.main import app
    from app.routers import payments as payments_router

    fake = HookedTelegram(telegram)
    fake.receipts = receipts  # type: ignore[attr-defined]
    app.dependency_overrides[payments_router._telegram] = lambda: fake
    return fake


def _submit(client: TestClient, headers: dict[str, str], payment_id: str) -> Any:
    return client.post(f"/api/v1/payments/{payment_id}/submit", headers=headers)


def _parallel_open(
    session_factory: sessionmaker[Session], offer: str, errors: list[BillingError]
) -> Callable[[], None]:
    def run() -> None:
        with session_factory() as other:
            try:
                billing_service.open_payment(other, USER_A, get_plans(), offer, NOW)  # type: ignore[arg-type]
            except BillingError as exc:
                errors.append(exc)

    return run


def _periods(db: Session) -> list[AccessPeriod]:
    db.expire_all()
    return list(
        db.scalars(
            select(AccessPeriod)
            .where(AccessPeriod.user_id == USER_A)
            .order_by(AccessPeriod.starts_at)
        )
    )


# --- C1: «Я оплатил» и параллельная смена тарифа -------------------------------------------


@pytest.mark.parametrize(
    ("first", "second", "plan", "amount", "reviews"),
    [("creator", "pro", "starter", 399, 30), ("pro", "creator", "pro", 699, 100)],
)
def test_plan_cannot_change_while_payment_is_being_sent(
    client: TestClient,
    db: Session,
    session_factory: sessionmaker[Session],
    auth_headers: AuthHeaders,
    hooked: HookedTelegram,
    first: str,
    second: str,
    plan: str,
    amount: int,
    reviews: int,
) -> None:
    headers = auth_headers(USER_A)
    payment = _open(client, headers, first)
    errors: list[BillingError] = []
    hooked.during_send = _parallel_open(session_factory, second, errors)

    sent = _submit(client, headers, payment["id"])

    assert sent.status_code == 200 and sent.json()["submitted"] is True
    # Параллельный выбор другого тарифа — 409, платёж не тронут.
    assert [e.status for e in errors] == [409]
    stored = db.get(Payment, uuid.UUID(payment["id"]), populate_existing=True)
    assert stored is not None
    assert (stored.plan, int(stored.amount), stored.reviews) == (plan, amount, reviews)
    assert len(hooked.sent) == 1
    assert f"Сумма: {amount} KGS" in hooked.sent[0]["text"]
    # Админ подтверждает — выдаётся ровно тот тариф, что был в сообщении.
    assert _press(client, f"approve_{payment['id']}") == 200
    [period] = _periods(db)
    assert (period.plan, period.reviews_limit) == (plan, reviews)


def test_switch_that_wins_the_race_makes_old_payment_unsendable(
    client: TestClient, db: Session, auth_headers: AuthHeaders, hooked: HookedTelegram
) -> None:
    """Смена тарифа успела раньше «Я оплатил»: старый платёж не уходит админу (409)."""
    headers = auth_headers(USER_A)
    creator = _open(client, headers, "creator")
    pro = _open(client, headers, "pro")

    stale = _submit(client, headers, creator["id"])

    assert stale.status_code == 409
    assert "Открой оплату заново" in stale.json()["detail"]
    assert hooked.sent == []
    # Подтвердить заменённый платёж нельзя ни кнопкой, ни скриптом.
    assert billing_service.decide(db, uuid.UUID(creator["id"]), "approve", "script", NOW) is None
    assert _periods(db) == []
    assert _submit(client, headers, pro["id"]).json()["submitted"] is True


def test_two_parallel_opens_leave_exactly_one_pending_payment(
    client: TestClient,
    db: Session,
    session_factory: sessionmaker[Session],
    auth_headers: AuthHeaders,
) -> None:
    headers = auth_headers(USER_A)
    _open(client, headers, "creator")
    with session_factory() as one, session_factory() as two:
        first = billing_service.open_payment(one, USER_A, get_plans(), "pro", NOW)
        second = billing_service.open_payment(two, USER_A, get_plans(), "creator", NOW)
        first_id, second_id = first.id, second.id
    pending = list(
        db.scalars(select(Payment).where(Payment.user_id == USER_A, Payment.status == "pending"))
    )
    assert [p.id for p in pending] == [second_id] and first_id != second_id
    assert pending[0].plan == "starter" and pending[0].amount == 399


def test_second_submit_while_sending_is_409_and_admin_gets_one_message(
    client: TestClient,
    db: Session,
    session_factory: sessionmaker[Session],
    auth_headers: AuthHeaders,
    hooked: HookedTelegram,
) -> None:
    headers = auth_headers(USER_A)
    payment = _open(client, headers)
    errors: list[BillingError] = []

    def repeat_submit() -> None:
        with session_factory() as other:
            try:
                billing_service.submit(
                    other,
                    hooked.receipts,  # type: ignore[attr-defined]
                    hooked,
                    get_plans(),
                    ADMIN,
                    USER_A,
                    uuid.UUID(payment["id"]),
                    NOW,
                )
            except BillingError as exc:
                errors.append(exc)

    hooked.during_send = repeat_submit

    assert _submit(client, headers, payment["id"]).status_code == 200
    assert [(e.status, e.message) for e in errors] == [(409, billing_service.SENDING_NOW)]
    assert len(hooked.sent) == 1


def test_telegram_error_releases_payment_so_it_can_be_resent_or_changed(
    client: TestClient, db: Session, auth_headers: AuthHeaders, hooked: HookedTelegram
) -> None:
    headers = auth_headers(USER_A)
    payment = _open(client, headers)
    hooked.fail = True

    assert _submit(client, headers, payment["id"]).status_code == 503
    stored = db.get(Payment, uuid.UUID(payment["id"]), populate_existing=True)
    assert stored is not None and stored.telegram_message_id is None
    assert client.get("/api/v1/billing", headers=headers).json()["payment"]["submitted"] is False

    hooked.fail = False
    resent = _submit(client, headers, payment["id"])
    assert resent.status_code == 200 and resent.json()["submitted"] is True
    assert len(hooked.sent) == 1


def test_receipt_read_error_also_releases_payment(
    client: TestClient,
    db: Session,
    auth_headers: AuthHeaders,
    hooked: HookedTelegram,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = auth_headers(USER_A)
    payment = _open(client, headers)
    monkeypatch.setattr(billing_service, "_find_receipt", lambda *_args: "user/receipt.jpg")

    def broken(*_args: Any) -> bytes:
        raise StorageError("хранилище не ответило")

    monkeypatch.setattr(billing_service, "_read_receipt", broken)

    assert _submit(client, headers, payment["id"]).status_code == 503
    stored = db.get(Payment, uuid.UUID(payment["id"]), populate_existing=True)
    assert stored is not None and stored.telegram_message_id is None
    assert hooked.sent == []


@pytest.mark.parametrize(
    ("age", "status"), [(dt.timedelta(minutes=3), 200), (dt.timedelta(seconds=30), 409)]
)
def test_send_interrupted_by_crash_can_be_retried_after_ttl(
    client: TestClient,
    db: Session,
    auth_headers: AuthHeaders,
    hooked: HookedTelegram,
    age: dt.timedelta,
    status: int,
) -> None:
    """Процесс упал посреди отправки: платёж «отправляется». Пока свежий — 409 и не меняется,
    через SENDING_TTL — отправляется заново."""
    headers = auth_headers(USER_A)
    payment = _open(client, headers)
    db.execute(
        update(Payment)
        .where(Payment.id == uuid.UUID(payment["id"]))
        .values(telegram_message_id=billing_service.SENDING, updated_at=NOW - age)
    )
    db.commit()

    assert (
        client.post("/api/v1/payments", headers=headers, json={"offer": "pro"}).status_code == 409
    )
    assert _submit(client, headers, payment["id"]).status_code == status
    assert len(hooked.sent) == (1 if status == 200 else 0)


def test_repeated_submit_and_approve_do_not_duplicate(
    client: TestClient, db: Session, auth_headers: AuthHeaders, hooked: HookedTelegram
) -> None:
    headers = auth_headers(USER_A)
    payment = _open(client, headers)
    first = _submit(client, headers, payment["id"]).json()
    again = _submit(client, headers, payment["id"]).json()

    assert first["submitted"] and again["submitted"] and len(hooked.sent) == 1
    assert _press(client, f"approve_{payment['id']}") == 200
    assert _press(client, f"approve_{payment['id']}") == 200
    assert len(_periods(db)) == 1
    assert hooked.answers[-1] == "Уже решено"
    # Решённый платёж больше не отправляется.
    assert _submit(client, headers, payment["id"]).json()["status"] == "approved"
    assert len(hooked.sent) == 1


def test_user_cannot_approve_own_payment(client: TestClient, auth_headers: AuthHeaders) -> None:
    headers = auth_headers(USER_A)
    payment = _open(client, headers)
    # Нажатие не от админа и вебхук без секрета ничего не выдают.
    assert _press(client, f"approve_{payment['id']}", sender=USER_A.int % 1000) == 200
    assert _press(client, f"approve_{payment['id']}", secret="wrong") == 401
    billing = client.get("/api/v1/billing", headers=headers).json()
    assert billing["access"]["active"] is False and billing["payment"]["status"] == "pending"


# --- C3: старые платежи «на проверке» ------------------------------------------------------

LEGACY_1000 = {"amount": Decimal(1000), "currency": "KGS", "days": 30, "reviews": 30}
LEGACY_140 = {"amount": Decimal(140), "currency": "USD", "days": 365, "reviews": 30}


def _legacy(
    db: Session,
    snapshot: dict[str, Any],
    *,
    message_id: int | None = None,
    created_at: dt.datetime = NOW - dt.timedelta(days=3),
    plan: str = "pro",
) -> Payment:
    if db.get(Profile, USER_A) is None:
        db.add(Profile(id=USER_A, email="a@example.com"))
    payment = Payment(
        user_id=USER_A,
        plan=plan,
        payment_code=billing_service.new_payment_code(),
        status="pending",
        provider="manual_qr",
        telegram_message_id=message_id,
        created_at=created_at,
        **snapshot,
    )
    db.add(payment)
    db.commit()
    return payment


@pytest.mark.parametrize("snapshot", [LEGACY_1000, LEGACY_140], ids=["1000KGS-30d", "140USD-365d"])
def test_unsent_legacy_pro_is_replaced_not_reused(
    client: TestClient, db: Session, auth_headers: AuthHeaders, snapshot: dict[str, Any]
) -> None:
    headers = auth_headers(USER_A)
    old = _legacy(db, snapshot)
    old_id, old_code = old.id, old.payment_code

    fresh = _open(client, headers, "pro")

    assert fresh["id"] != str(old_id) and fresh["payment_code"] != old_code
    assert (fresh["amount"], fresh["currency"], fresh["days"], fresh["reviews"]) == (
        699,
        "KGS",
        30,
        100,
    )
    db.expire_all()
    kept = db.get(Payment, old_id)
    # Старый остаётся в истории со своей суммой, но больше не действует.
    assert kept is not None
    assert (kept.status, kept.decided_by) == ("rejected", "superseded")
    assert (kept.amount, kept.currency, kept.days) == (
        snapshot["amount"],
        snapshot["currency"],
        snapshot["days"],
    )
    assert billing_service.decide(db, old_id, "approve", "script", NOW) is None
    assert _periods(db) == []


def test_new_pro_offer_is_reused_when_identical(
    client: TestClient, db: Session, auth_headers: AuthHeaders
) -> None:
    headers = auth_headers(USER_A)
    first = _open(client, headers, "pro")
    assert _open(client, headers, "pro")["id"] == first["id"]
    creator = _open(client, headers, "creator")
    assert _open(client, headers, "creator")["id"] == creator["id"]
    assert creator["plan"] == "starter" and creator["amount"] == 399


@pytest.mark.parametrize(
    "change",
    [
        {"amount": Decimal(400)},
        {"currency": "USD"},
        {"days": 31},
        {"reviews": 29},
    ],
    ids=["amount", "currency", "days", "reviews"],
)
def test_creator_with_any_different_field_is_not_reused(
    client: TestClient, db: Session, auth_headers: AuthHeaders, change: dict[str, Any]
) -> None:
    headers = auth_headers(USER_A)
    snapshot = {"amount": Decimal(399), "currency": "KGS", "days": 30, "reviews": 30} | change
    old = _legacy(db, snapshot, plan="starter")
    fresh = _open(client, headers, "creator")
    assert fresh["id"] != str(old.id)
    assert (fresh["amount"], fresh["currency"], fresh["days"], fresh["reviews"]) == (
        399,
        "KGS",
        30,
        30,
    )


def test_old_legacy_payment_after_access_expired(
    client: TestClient, db: Session, auth_headers: AuthHeaders
) -> None:
    """Платёж двухмесячной давности, прежний доступ давно кончился: показывается новый Pro,
    пользователь остаётся на Free, пока админ не подтвердит новый платёж."""
    headers = auth_headers(USER_A)
    old = _legacy(db, LEGACY_1000, created_at=NOW - dt.timedelta(days=60))
    db.add(
        AccessPeriod(
            user_id=USER_A,
            plan="pro",
            starts_at=NOW - dt.timedelta(days=90),
            ends_at=NOW - dt.timedelta(days=60),
            reviews_limit=30,
            granted_by="script",
        )
    )
    db.commit()
    before = client.get("/api/v1/billing", headers=headers).json()
    assert before["access"]["active"] is False and before["payment"]["id"] == str(old.id)

    fresh = _open(client, headers, "pro")

    after = client.get("/api/v1/billing", headers=headers).json()
    assert after["payment"]["id"] == fresh["id"] and after["payment"]["amount"] == 699
    assert after["access"]["active"] is False
    me = client.get("/api/v1/me", headers=headers).json()
    assert me["plan"] == "free"


@pytest.mark.parametrize(
    ("snapshot", "segments", "total_days"),
    [(LEGACY_1000, 1, 30), (LEGACY_140, 12, 365)],
    ids=["1000KGS-30d", "140USD-365d"],
)
def test_sent_legacy_payment_stays_and_grants_only_its_own_snapshot(
    client: TestClient,
    db: Session,
    auth_headers: AuthHeaders,
    snapshot: dict[str, Any],
    segments: int,
    total_days: int,
) -> None:
    """Старый платёж уже у админа: тариф не меняется (409), а подтверждение выдаёт то, что было
    в сообщении админу (срок и 30 проверок), а не новое предложение Pro на 100 проверок."""
    headers = auth_headers(USER_A)
    old = _legacy(db, snapshot, message_id=555)
    old_id = old.id

    assert (
        client.post("/api/v1/payments", headers=headers, json={"offer": "pro"}).status_code == 409
    )
    assert (
        client.post("/api/v1/payments", headers=headers, json={"offer": "creator"}).status_code
        == 409
    )
    assert _press(client, f"approve_{old_id}") == 200

    periods = _periods(db)
    assert len(periods) == segments
    assert {p.reviews_limit for p in periods} == {30}
    assert {p.plan for p in periods} == {"pro"}
    span = periods[-1].ends_at - periods[0].starts_at
    assert span == dt.timedelta(days=total_days)
