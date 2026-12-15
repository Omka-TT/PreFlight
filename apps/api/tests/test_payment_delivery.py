"""Доставка уведомления админу и устаревший выбор тарифа (follow-up аудита 28c9853, W1-W4).

W2/W4: Telegram ответил — «доставлено»; точно не выполнил запрос — «не отправлено» (можно
повторить и сменить тариф); таймаут, обрыв или сбой посреди отправки — «доставка
неизвестна»: ничего не отправляется само, тариф не меняется, пользователь может явно
отправить уведомление ещё раз (админ видит пометку «повторно»), админ может решить платёж
по любому из сообщений — доступ выдаётся один раз.

W3: заменить можно только платёж, который клиент видел при выборе (`replaces`); опоздавший
запрос получает 409 и ничего не меняет.

W1: ответы с этими ошибками приходят на языке запроса.
"""

import datetime as dt
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.db.models import AccessPeriod, Payment
from app.main import app
from app.routers import payments as payments_router
from app.services import billing as billing_service
from app.services import usage as usage_service
from app.services.telegram import TelegramError
from tests.conftest import AuthHeaders
from tests.test_billing import (
    NOW,
    USER_A,
    USER_B,
    FakeTelegram,
    _press,
    telegram,  # noqa: F401 — фикстура
)

pytestmark = pytest.mark.usefixtures("telegram")

EN = {"Accept-Language": "en"}
KY = {"Accept-Language": "ky"}


class FlakyTelegram(FakeTelegram):
    """Telegram с управляемым исходом следующей отправки."""

    def __init__(self, base: FakeTelegram) -> None:
        super().__init__()
        self.sent = base.sent
        self.answers = base.answers
        self.closed = base.closed
        self.outcome = "ok"  # ok | refused | timeout | delivered_no_reply | crash

    def send_payment(
        self,
        chat_id: int,
        text: str,
        buttons: list[tuple[str, str]],
        photo: bytes | None,
        photo_name: str | None = None,
    ) -> int:
        outcome, self.outcome = self.outcome, "ok"
        if outcome == "refused":
            raise TelegramError("Bad Request: chat not found")
        if outcome == "timeout":
            raise TelegramError("Telegram не ответил", maybe_delivered=True)
        if outcome == "crash":
            raise RuntimeError("процесс прерван посреди запроса")
        message_id = super().send_payment(chat_id, text, buttons, photo, photo_name)
        if outcome == "delivered_no_reply":
            raise TelegramError("Telegram не ответил", maybe_delivered=True)
        return message_id


@pytest.fixture
def tg(telegram: FakeTelegram) -> FlakyTelegram:  # noqa: F811
    fake = FlakyTelegram(telegram)
    app.dependency_overrides[payments_router._telegram] = lambda: fake
    return fake


def _open(
    client: TestClient,
    headers: dict[str, str],
    offer: str = "creator",
    replaces: Any = "omit",
    expect: int = 200,
) -> dict[str, Any]:
    body: dict[str, Any] = {"offer": offer}
    if replaces != "omit":
        body["replaces"] = replaces
    response = client.post("/api/v1/payments", headers=headers, json=body)
    assert response.status_code == expect, response.text
    result: dict[str, Any] = response.json()
    return result


def _submit(
    client: TestClient, headers: dict[str, str], payment_id: str, *, resend: bool = False
) -> Any:
    body = {"resend": True} if resend else None
    return client.post(f"/api/v1/payments/{payment_id}/submit", headers=headers, json=body)


def _periods(db: Session) -> list[AccessPeriod]:
    db.expire_all()
    return list(db.scalars(select(AccessPeriod).where(AccessPeriod.user_id == USER_A)))


def _stored(db: Session, payment_id: str) -> Payment:
    payment = db.get(Payment, uuid.UUID(payment_id), populate_existing=True)
    assert payment is not None
    return payment


# --- W4: исход отправки в Telegram ---------------------------------------------------------


def test_telegram_success_is_sent(
    client: TestClient, db: Session, auth_headers: AuthHeaders, tg: FlakyTelegram
) -> None:
    headers = auth_headers(USER_A)
    payment = _open(client, headers)
    assert payment["delivery"] == "not_sent"
    sent = _submit(client, headers, payment["id"]).json()
    assert (sent["delivery"], sent["submitted"]) == ("sent", True)
    assert _stored(db, payment["id"]).telegram_message_id == 1001


def test_telegram_refusal_means_not_sent_and_plan_can_change(
    client: TestClient, db: Session, auth_headers: AuthHeaders, tg: FlakyTelegram
) -> None:
    headers = auth_headers(USER_A)
    payment = _open(client, headers)
    tg.outcome = "refused"
    failed = _submit(client, headers, payment["id"])
    assert failed.status_code == 503
    assert _stored(db, payment["id"]).telegram_message_id is None
    # Точно не дошло — можно выбрать другой тариф.
    assert _open(client, headers, "pro")["plan"] == "pro"


@pytest.mark.parametrize("outcome", ["timeout", "delivered_no_reply", "crash"])
def test_unknown_delivery_is_not_resent_blindly_and_locks_the_plan(
    client: TestClient,
    db: Session,
    auth_headers: AuthHeaders,
    tg: FlakyTelegram,
    outcome: str,
) -> None:
    headers = auth_headers(USER_A)
    payment = _open(client, headers)
    tg.outcome = outcome
    if outcome == "crash":
        # Непредвиденный сбой посреди запроса к Telegram (в приложении — ответ 500).
        with pytest.raises(RuntimeError):
            _submit(client, headers, payment["id"])
    else:
        response = _submit(client, headers, payment["id"])
        assert response.status_code == 200
        assert response.json()["delivery"] == "unknown"
    delivered = len(tg.sent)
    stored = _stored(db, payment["id"])
    assert stored.telegram_message_id == billing_service.DELIVERY_UNKNOWN
    # «Я оплатил» ещё раз — без отправки: слепой повтор дал бы дубль.
    again = _submit(client, headers, payment["id"])
    assert again.status_code == 200 and again.json()["delivery"] == "unknown"
    assert len(tg.sent) == delivered
    # Сменить тариф нельзя: по этому платежу мог уйти перевод и сообщение админу.
    blocked = client.post("/api/v1/payments", headers=headers | EN, json={"offer": "pro"})
    assert blocked.status_code == 409
    assert "may have already reached the administrator" in blocked.json()["detail"]
    # Чек тоже не меняется.
    receipt = client.post(
        f"/api/v1/payments/{payment['id']}/receipt",
        headers=headers,
        json={"content_type": "image/png", "size_bytes": 10},
    )
    assert receipt.status_code == 409


def test_explicit_resend_after_unknown_marks_duplicate_and_grants_once(
    client: TestClient, db: Session, auth_headers: AuthHeaders, tg: FlakyTelegram
) -> None:
    """Telegram доставил, но ответ потерялся; пользователь отправляет ещё раз — у админа два
    сообщения одного платежа. Подтверждение по старому выдаёт доступ, по второму — «Уже решено»."""
    headers = auth_headers(USER_A)
    payment = _open(client, headers)
    tg.outcome = "delivered_no_reply"
    assert _submit(client, headers, payment["id"]).json()["delivery"] == "unknown"

    resent = _submit(client, headers, payment["id"], resend=True).json()

    assert resent["delivery"] == "sent"
    assert len(tg.sent) == 2
    assert not tg.sent[0]["text"].startswith("🔁")
    assert tg.sent[1]["text"].startswith("🔁 Повторное уведомление")
    # Обе пары кнопок — про один и тот же платёж.
    assert tg.sent[0]["buttons"] == tg.sent[1]["buttons"]
    assert _press(client, f"approve_{payment['id']}") == 200  # кнопка старого сообщения
    assert _press(client, f"approve_{payment['id']}") == 200  # кнопка второго
    assert tg.answers[-1] == "Уже решено"
    periods = _periods(db)
    assert len(periods) == 1 and periods[0].plan == "starter"
    # После решения повторная отправка ничего не шлёт.
    assert _submit(client, headers, payment["id"], resend=True).json()["status"] == "approved"
    assert len(tg.sent) == 2


def test_admin_can_approve_unknown_payment_without_resend(
    client: TestClient, db: Session, auth_headers: AuthHeaders, tg: FlakyTelegram
) -> None:
    headers = auth_headers(USER_A)
    payment = _open(client, headers, "pro")
    tg.outcome = "delivered_no_reply"
    _submit(client, headers, payment["id"])

    # Админ нажимает кнопку на сообщении, которое дошло (номер которого мы не знаем).
    assert _press(client, f"approve_{payment['id']}") == 200
    periods = _periods(db)
    assert [(p.plan, p.reviews_limit) for p in periods] == [("pro", 100)]
    assert tg.closed == []  # номера сообщения нет — править нечего, кнопка ответила
    # Скриптом повторно — ничего.
    assert billing_service.decide(db, uuid.UUID(payment["id"]), "approve", "script", NOW) is None
    assert len(_periods(db)) == 1


def test_database_failure_after_successful_send(
    client: TestClient,
    db: Session,
    auth_headers: AuthHeaders,
    tg: FlakyTelegram,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Сообщение у админа есть, а запись номера в базу упала дважды: ответ 503 «не переводи
    повторно», платёж остаётся «отправляется» и через SENDING_TTL читается как «неизвестно».
    Кнопки админа работают: подтверждение по номеру платежа."""
    headers = auth_headers(USER_A)
    payment = _open(client, headers)

    def broken(*_args: Any, **_kwargs: Any) -> None:
        raise OperationalError("UPDATE", {}, Exception("connection lost"))

    monkeypatch.setattr(usage_service, "record_usage", broken)
    response = client.post(f"/api/v1/payments/{payment['id']}/submit", headers=headers | KY)
    monkeypatch.undo()

    assert response.status_code == 503
    assert "Акчаны кайра которбо" in response.json()["detail"]
    assert len(tg.sent) == 1
    assert _stored(db, payment["id"]).telegram_message_id == billing_service.SENDING
    assert _submit(client, headers, payment["id"]).status_code == 409  # ещё «отправляется»

    db.execute(
        update(Payment)
        .where(Payment.id == uuid.UUID(payment["id"]))
        .values(updated_at=NOW - dt.timedelta(minutes=3))
    )
    db.commit()
    later = client.get("/api/v1/billing", headers=headers).json()["payment"]
    assert later["delivery"] == "unknown"
    assert _press(client, f"approve_{payment['id']}") == 200
    assert len(_periods(db)) == 1


# --- W2: процесс упал ----------------------------------------------------------------------


def test_crash_before_send_leaves_payment_not_sent(
    client: TestClient,
    db: Session,
    auth_headers: AuthHeaders,
    tg: FlakyTelegram,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Сбой до закрепления (чтение чека): платёж точно не отправлен, тариф меняется."""
    headers = auth_headers(USER_A)
    payment = _open(client, headers)

    def crash(*_args: Any) -> None:
        raise RuntimeError("процесс прерван")

    monkeypatch.setattr(billing_service, "_find_receipt", crash)
    with pytest.raises(RuntimeError):
        _submit(client, headers, payment["id"])
    monkeypatch.undo()

    assert _stored(db, payment["id"]).telegram_message_id is None
    assert tg.sent == []
    assert _open(client, headers, "pro")["plan"] == "pro"


@pytest.mark.parametrize("age_sec", [30, 180])
def test_crash_during_send_becomes_unknown_after_ttl(
    client: TestClient, db: Session, auth_headers: AuthHeaders, tg: FlakyTelegram, age_sec: int
) -> None:
    """Процесс упал после закрепления: дошло ли сообщение, неизвестно. Пока свежее —
    «отправляется» (409), после SENDING_TTL — «неизвестно»: без автоповтора, тариф не
    меняется, явная повторная отправка работает, доступ выдаётся один раз."""
    headers = auth_headers(USER_A)
    payment = _open(client, headers)
    db.execute(
        update(Payment)
        .where(Payment.id == uuid.UUID(payment["id"]))
        .values(
            telegram_message_id=billing_service.SENDING,
            updated_at=NOW - dt.timedelta(seconds=age_sec),
        )
    )
    db.commit()

    switch = client.post("/api/v1/payments", headers=headers | EN, json={"offer": "pro"})
    assert switch.status_code == 409
    if age_sec < 120:
        assert switch.json()["detail"] == "The payment is already being sent. Wait a minute"
        assert _submit(client, headers, payment["id"]).status_code == 409
        assert _submit(client, headers, payment["id"], resend=True).status_code == 409
        assert tg.sent == []
        return
    assert "may have already reached" in switch.json()["detail"]
    plain = _submit(client, headers, payment["id"]).json()
    assert plain["delivery"] == "unknown" and tg.sent == []
    resent = _submit(client, headers, payment["id"], resend=True).json()
    assert resent["delivery"] == "sent" and len(tg.sent) == 1
    assert _press(client, f"approve_{payment['id']}") == 200
    assert _press(client, f"approve_{payment['id']}") == 200
    assert len(_periods(db)) == 1


def test_resend_is_ignored_for_not_sent_and_sent(
    client: TestClient, auth_headers: AuthHeaders, tg: FlakyTelegram
) -> None:
    headers = auth_headers(USER_A)
    payment = _open(client, headers)
    # resend на неотправленном — обычная первая отправка, без пометки «повторно».
    first = _submit(client, headers, payment["id"], resend=True).json()
    assert first["delivery"] == "sent" and not tg.sent[0]["text"].startswith("🔁")
    # resend на доставленном — ничего.
    assert _submit(client, headers, payment["id"], resend=True).json()["delivery"] == "sent"
    assert len(tg.sent) == 1


# --- W3: устаревший выбор тарифа -----------------------------------------------------------


@pytest.mark.parametrize(("first", "second"), [("creator", "pro"), ("pro", "creator")])
def test_late_request_cannot_replace_newer_choice(
    client: TestClient, db: Session, auth_headers: AuthHeaders, first: str, second: str
) -> None:
    """Пользователь выбрал first, потом second. Запрос first опоздал: пришёл после second."""
    headers = auth_headers(USER_A)
    # second пришёл первым (клиент не знал платежа — replaces null).
    shown = _open(client, headers, second, replaces=None)
    # Опоздавший first тоже был отправлен без знания платежа — устарел.
    late = client.post(
        "/api/v1/payments", headers=headers | EN, json={"offer": first, "replaces": None}
    )
    assert late.status_code == 409
    assert late.json()["detail"].startswith("The payment was changed in another window")
    assert _stored(db, shown["id"]).status == "pending"
    billing = client.get("/api/v1/billing", headers=headers).json()
    assert billing["payment"]["id"] == shown["id"]


@pytest.mark.parametrize(("first", "second"), [("creator", "pro"), ("pro", "creator")])
def test_in_order_switch_replaces_the_shown_payment(
    client: TestClient, db: Session, auth_headers: AuthHeaders, first: str, second: str
) -> None:
    headers = auth_headers(USER_A)
    one = _open(client, headers, first, replaces=None)
    two = _open(client, headers, second, replaces=one["id"])
    assert two["id"] != one["id"]
    assert (_stored(db, one["id"]).status, _stored(db, one["id"]).decided_by) == (
        "rejected",
        "superseded",
    )
    # Повтор того же запроса (ответ потерялся) — тот же платёж, ничего не заменяется.
    again = _open(client, headers, second, replaces=one["id"])
    assert again["id"] == two["id"]
    # Запрос со старой версией (видел уже заменённый платёж) — 409.
    _open(client, headers, first, replaces=one["id"], expect=409)
    assert _stored(db, two["id"]).status == "pending"


def test_two_devices_need_to_see_the_payment_they_replace(
    client: TestClient, db: Session, auth_headers: AuthHeaders
) -> None:
    headers = auth_headers(USER_A)
    base = _open(client, headers, "creator", replaces=None)
    # Оба устройства видят base. Телефон выбирает Pro; ноутбук по той же картине тоже Pro —
    # совпадает с текущим, тот же платёж.
    phone = _open(client, headers, "pro", replaces=base["id"])
    laptop_same = _open(client, headers, "pro", replaces=base["id"])
    assert laptop_same["id"] == phone["id"]
    # Ноутбук со старой картиной выбирает Creator — 409, платёж телефона цел.
    _open(client, headers, "creator", replaces=base["id"], expect=409)
    assert _stored(db, phone["id"]).status == "pending"
    # Ноутбук обновил страницу (видит платёж телефона) и выбирает Creator — можно.
    laptop = _open(client, headers, "creator", replaces=phone["id"])
    assert laptop["plan"] == "starter"


def test_replaces_validation_and_foreign_ids(client: TestClient, auth_headers: AuthHeaders) -> None:
    headers = auth_headers(USER_A)
    mine = _open(client, headers, "creator", replaces=None)
    # Некорректная версия — 422, ничего не создано и не заменено.
    for bad in ("abc", 12, "", {"id": mine["id"]}):
        response = client.post(
            "/api/v1/payments", headers=headers, json={"offer": "pro", "replaces": bad}
        )
        assert response.status_code == 422, bad
    # Чужой платёж как replaces — 409 (как любой не тот), свой не тронут.
    other = _open(client, auth_headers(USER_B), "pro", replaces=None)
    _open(client, headers, "pro", replaces=other["id"], expect=409)
    billing = client.get("/api/v1/billing", headers=headers).json()
    assert billing["payment"]["id"] == mine["id"]


def test_old_client_without_replaces_keeps_working(
    client: TestClient, auth_headers: AuthHeaders
) -> None:
    """Старый фронтенд (до этого исправления) не шлёт replaces: выбор работает как раньше."""
    headers = auth_headers(USER_A)
    one = _open(client, headers, "creator")
    two = _open(client, headers, "pro")
    assert two["id"] != one["id"] and two["plan"] == "pro"
    no_body = client.post("/api/v1/payments", headers=headers)
    assert no_body.status_code == 200 and no_body.json()["plan"] == "starter"


def test_late_request_after_new_payment_was_paid_and_sent(
    client: TestClient, db: Session, auth_headers: AuthHeaders, tg: FlakyTelegram
) -> None:
    headers = auth_headers(USER_A)
    pro = _open(client, headers, "pro", replaces=None)
    _submit(client, headers, pro["id"])
    for replaces in (None, pro["id"]):
        late = _open(client, headers, "creator", replaces=replaces, expect=409)
        assert late["detail"].startswith("Платёж уже отправлен на проверку")
    assert _stored(db, pro["id"]).status == "pending" and len(tg.sent) == 1


# --- W1: язык ошибок оплаты ----------------------------------------------------------------


def test_payment_conflicts_follow_accept_language(
    client: TestClient, auth_headers: AuthHeaders, tg: FlakyTelegram
) -> None:
    headers = auth_headers(USER_A)
    creator = _open(client, headers, "creator", replaces=None)
    pro = _open(client, headers, "pro", replaces=creator["id"])
    replaced = client.post(f"/api/v1/payments/{creator['id']}/submit", headers=headers | EN)
    assert replaced.json()["detail"] == (
        "The plan or price has changed. Open the payment again to get the current amount and code"
    )
    replaced_ky = client.post(f"/api/v1/payments/{creator['id']}/submit", headers=headers | KY)
    assert replaced_ky.json()["detail"].startswith("Тариф же баа өзгөрдү")
    _submit(client, headers, pro["id"])
    submitted = client.post("/api/v1/payments", headers=headers | EN, json={"offer": "creator"})
    assert submitted.json()["detail"].startswith("The payment has already been sent for review.")
    ru = client.post("/api/v1/payments", headers=headers, json={"offer": "creator"})
    assert ru.json()["detail"] == billing_service.ALREADY_SUBMITTED


# --- Разбор ответов Telegram: точно не выполнено или неизвестно ---------------------------


def _bot(handler: Any) -> Any:
    import httpx

    from app.services.telegram import TelegramBot

    return TelegramBot("test-token", client=httpx.Client(transport=httpx.MockTransport(handler)))


@pytest.mark.parametrize(
    ("kind", "maybe_delivered"),
    [
        ("connect_error", False),
        ("connect_timeout", False),
        ("refused_400", False),
        ("rate_limited_429", False),
        ("read_timeout", True),
        ("remote_protocol", True),
        ("server_502", True),
        ("server_html_500", True),
        ("ok_without_message_id", True),
    ],
)
def test_telegram_errors_say_whether_message_may_exist(kind: str, maybe_delivered: bool) -> None:
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        if kind == "connect_error":
            raise httpx.ConnectError("нет сети", request=request)
        if kind == "connect_timeout":
            raise httpx.ConnectTimeout("не подключились", request=request)
        if kind == "read_timeout":
            raise httpx.ReadTimeout("нет ответа", request=request)
        if kind == "remote_protocol":
            raise httpx.RemoteProtocolError("обрыв", request=request)
        if kind == "refused_400":
            return httpx.Response(400, json={"ok": False, "description": "chat not found"})
        if kind == "rate_limited_429":
            return httpx.Response(429, json={"ok": False, "description": "Too Many Requests"})
        if kind == "server_502":
            return httpx.Response(502, json={"ok": False, "description": "Bad Gateway"})
        if kind == "server_html_500":
            return httpx.Response(500, text="<html>error</html>")
        return httpx.Response(200, json={"ok": True, "result": {}})

    with pytest.raises(TelegramError) as caught:
        _bot(handler).send_payment(1, "текст", [("ok", "approve_x")], None)
    assert caught.value.maybe_delivered is maybe_delivered


def test_telegram_success_returns_message_id() -> None:
    import httpx

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 42}})

    assert _bot(handler).send_payment(1, "текст", [("ok", "approve_x")], None) == 42
