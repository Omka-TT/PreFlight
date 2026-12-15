"""Гонки оплаты на настоящем PostgreSQL и настоящих параллельных потоках (аудит b33a3b9, C1).

Основные тесты (`test_payment_races.py`) идут на SQLite и воспроизводят гонку внутри
подменного Telegram. Здесь — то же на PostgreSQL: блокировки строк, READ COMMITTED и
частичный уникальный индекс `uq_payments_one_pending` ведут себя как в production.

Запуск только на отдельной пустой локальной базе (не Supabase): все таблицы в ней
создаются и удаляются.

    $env:PREFLIGHT_TEST_PG_URL = "postgresql+psycopg://postgres@127.0.0.1:55432/preflight_test"
    python -m pytest tests/test_payment_races_pg.py
"""

import datetime as dt
import os
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from typing import Any, Literal

import pytest
from sqlalchemy import Engine, create_engine, event, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.plans import get_plans
from app.db.models import AccessPeriod, Base, Payment, Profile, auth_users
from app.services import billing as billing_service
from app.services.billing import BillingError
from app.services.telegram import TelegramError
from tests.conftest import FakeStorage

PG_URL = os.environ.get("PREFLIGHT_TEST_PG_URL", "")
ADMIN = 777
NOW = dt.datetime(2026, 12, 15, 12, 0, tzinfo=dt.UTC)

pytestmark = pytest.mark.skipif(
    not PG_URL, reason="нужна локальная PostgreSQL: PREFLIGHT_TEST_PG_URL"
)


@pytest.fixture(scope="module")
def factory() -> Iterator[sessionmaker[Session]]:
    assert "supabase" not in PG_URL, "только локальная тестовая база"
    engine: Engine = create_engine(PG_URL, pool_size=20, max_overflow=0)
    with engine.begin() as conn:
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS auth"))
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    try:
        yield sessionmaker(bind=engine, expire_on_commit=False)
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def _new_user(factory: sessionmaker[Session]) -> uuid.UUID:
    user_id = uuid.uuid4()
    with factory() as db:
        db.execute(auth_users.insert().values(id=user_id))
        db.add(Profile(id=user_id, email=f"{user_id.hex[:8]}@example.com"))
        db.commit()
    return user_id


class SlowTelegram:
    """Telegram, который отвечает с задержкой: окно, в котором раньше была гонка."""

    def __init__(self, delay: float, *, no_reply: bool = False) -> None:
        self.delay = delay
        self.no_reply = no_reply  # доставил, но ответ потерялся
        self.sent: list[str] = []
        self.lock = threading.Lock()

    def send_payment(
        self,
        chat_id: int,
        text: str,
        buttons: list[tuple[str, str]],
        photo: bytes | None,
        photo_name: str | None = None,
    ) -> int:
        time.sleep(self.delay)
        with self.lock:
            self.sent.append(text)
            message_id = 1000 + len(self.sent)
        if self.no_reply:
            raise TelegramError("Telegram не ответил", maybe_delivered=True)
        return message_id

    def close_payment(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    def answer_callback(self, *_args: Any) -> None:
        return None

    def get_updates(self, *_args: Any) -> list[dict[str, Any]]:
        return []


def _in_parallel(*tasks: Callable[[], Any], names: list[str] | None = None) -> list[Any]:
    """Запустить задачи одновременно (общий барьер); результат или исключение каждой."""
    barrier = threading.Barrier(len(tasks))
    results: list[Any] = [None] * len(tasks)

    def run(index: int, task: Callable[[], Any]) -> None:
        barrier.wait()
        try:
            results[index] = task()
        except Exception as exc:  # результат проверяет тест
            results[index] = exc

    threads = [
        threading.Thread(target=run, args=(i, t), name=names[i] if names else None)
        for i, t in enumerate(tasks)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return results


def _open(
    factory: sessionmaker[Session],
    user_id: uuid.UUID,
    offer: str,
    replaces: uuid.UUID | Literal["any"] | None = "any",
) -> uuid.UUID:
    with factory() as db:
        payment = billing_service.open_payment(
            db,
            user_id,
            get_plans(),
            offer,  # type: ignore[arg-type]
            NOW,
            replaces,
        )
        return payment.id


def _submit(
    factory: sessionmaker[Session],
    telegram: SlowTelegram,
    user_id: uuid.UUID,
    payment_id: uuid.UUID,
    *,
    resend: bool = False,
) -> Payment:
    with factory() as db:
        return billing_service.submit(
            db,
            FakeStorage(),
            telegram,
            get_plans(),
            ADMIN,
            user_id,
            payment_id,
            NOW,
            resend=resend,
        )


def _engine(factory: sessionmaker[Session]) -> Engine:
    bind = factory.kw["bind"]
    assert isinstance(bind, Engine)
    return bind


def _wait_for_lock_waiter(engine: Engine, timeout: float = 10.0) -> None:
    """Ждать, пока другой сеанс встанет в ожидание блокировки строки (pg_stat_activity)."""
    deadline = time.monotonic() + timeout
    with engine.connect() as conn:
        while time.monotonic() < deadline:
            waiting = conn.execute(
                text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE datname = current_database() AND wait_event_type = 'Lock'"
                )
            ).scalar_one()
            if waiting:
                return
            # pg_stat_activity — снимок на транзакцию: без её конца новый ожидающий не виден.
            conn.rollback()
            time.sleep(0.005)
    raise AssertionError("второй запрос так и не встал в ожидание блокировки")


@contextmanager
def _hold_lock_after(
    factory: sessionmaker[Session], thread_name: str, marker: str
) -> Iterator[threading.Event]:
    """Поток thread_name, выполнив UPDATE с marker, держит строку (транзакция не закрыта),
    пока второй поток не встанет в очередь за той же блокировкой. Так порядок гонки задаётся
    явно, а не удачным расписанием потоков."""
    engine = _engine(factory)
    reached = threading.Event()

    def after(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        if threading.current_thread().name == thread_name and marker in statement:
            reached.set()
            _wait_for_lock_waiter(engine)

    event.listen(engine, "after_cursor_execute", after)
    try:
        yield reached
    finally:
        event.remove(engine, "after_cursor_execute", after)


def _after(reached: threading.Event, task: Callable[[], Any]) -> Callable[[], Any]:
    def run() -> Any:
        assert reached.wait(10), "первый поток не дошёл до блокировки"
        return task()

    return run


@pytest.mark.parametrize(("first", "second"), [("creator", "pro"), ("pro", "creator")])
def test_switch_during_slow_telegram_is_rejected(
    factory: sessionmaker[Session], first: str, second: str
) -> None:
    user_id = _new_user(factory)
    payment_id = _open(factory, user_id, first)
    telegram = SlowTelegram(delay=0.5)

    def late_switch() -> uuid.UUID:
        time.sleep(0.2)  # «Я оплатил» уже ждёт Telegram
        return _open(factory, user_id, second)

    sent, switched = _in_parallel(
        lambda: _submit(factory, telegram, user_id, payment_id), late_switch
    )

    assert isinstance(sent, Payment) and billing_service.is_submitted(sent)
    assert isinstance(switched, BillingError) and switched.status == 409
    offer = get_plans().billing.offers[first]  # type: ignore[index]
    assert f"Сумма: {offer.price} KGS" in telegram.sent[0]
    with factory() as db:
        assert billing_service.decide(db, payment_id, "approve", "test", NOW) is not None
        period = db.scalars(select(AccessPeriod).where(AccessPeriod.user_id == user_id)).one()
        assert (period.plan, period.reviews_limit) == (offer.plan, offer.reviews)


# Маркеры UPDATE: замена платежа (open_payment) и закрепление «отправляется» (submit).
SUPERSEDE_SQL = "SET status="
CLAIM_SQL = "receipt_path="


@pytest.mark.parametrize("run", range(3))
def test_switch_holding_the_row_wins_and_payment_is_not_sent(
    factory: sessionmaker[Session], run: int
) -> None:
    """Порядок 1: выбор Pro уже заменяет Creator (строка заблокирована), «Я оплатил» по
    Creator ждёт блокировку. После фиксации «Я оплатил» видит замену: 409, админу ничего."""
    user_id = _new_user(factory)
    creator_id = _open(factory, user_id, "creator")
    telegram = SlowTelegram(delay=0)

    with _hold_lock_after(factory, "switch", SUPERSEDE_SQL) as reached:
        switched, sent = _in_parallel(
            partial(_open, factory, user_id, "pro", creator_id),
            _after(reached, partial(_submit, factory, telegram, user_id, creator_id)),
            names=["switch", "submit"],
        )

    assert isinstance(switched, uuid.UUID) and switched != creator_id
    assert isinstance(sent, BillingError) and sent.message == billing_service.PAYMENT_REPLACED
    assert telegram.sent == []
    with factory() as db:
        old = db.get(Payment, creator_id)
        new = db.get(Payment, switched)
        assert old is not None and new is not None
        assert (old.status, old.decided_by, old.telegram_message_id) == (
            "rejected",
            "superseded",
            None,
        )
        assert (new.status, new.plan, int(new.amount)) == ("pending", "pro", 699)
        # Заменённый платёж не подтвердить.
        assert billing_service.decide(db, creator_id, "approve", "test", NOW) is None
        assert (
            db.scalar(
                select(func.count())
                .select_from(AccessPeriod)
                .where(AccessPeriod.user_id == user_id)
            )
            == 0
        )


@pytest.mark.parametrize("run", range(3))
def test_submit_holding_the_row_wins_and_switch_is_refused(
    factory: sessionmaker[Session], run: int
) -> None:
    """Порядок 2: «Я оплатил» уже закрепляет Creator (строка заблокирована), выбор Pro ждёт.
    После фиксации замена не проходит (платёж «отправляется»): 409, админ получает Creator,
    подтверждение выдаёт Creator."""
    user_id = _new_user(factory)
    creator_id = _open(factory, user_id, "creator")
    telegram = SlowTelegram(delay=0)

    with _hold_lock_after(factory, "submit", CLAIM_SQL) as reached:
        sent, switched = _in_parallel(
            partial(_submit, factory, telegram, user_id, creator_id),
            _after(reached, partial(_open, factory, user_id, "pro", creator_id)),
            names=["submit", "switch"],
        )

    assert isinstance(sent, Payment) and billing_service.is_submitted(sent)
    assert isinstance(switched, BillingError) and switched.status == 409
    assert len(telegram.sent) == 1 and "Сумма: 399 KGS" in telegram.sent[0]
    with factory() as db:
        stored = db.get(Payment, creator_id)
        assert stored is not None
        assert (stored.status, stored.plan, int(stored.amount)) == ("pending", "starter", 399)
        pending = db.scalar(
            select(func.count())
            .select_from(Payment)
            .where(Payment.user_id == user_id, Payment.status == "pending")
        )
        assert pending == 1
        assert billing_service.decide(db, creator_id, "approve", "test", NOW) is not None
        period = db.scalars(select(AccessPeriod).where(AccessPeriod.user_id == user_id)).one()
        assert (period.plan, period.reviews_limit) == ("starter", 30)


def test_two_devices_choosing_pro_at_once_get_one_payment(
    factory: sessionmaker[Session],
) -> None:
    """Оба устройства видели Creator и одновременно выбирают Pro: первое заменяет Creator,
    второе ждёт блокировку строки и после неё получает тот же платёж Pro — второго платежа
    и второй замены нет."""
    user_id = _new_user(factory)
    base_id = _open(factory, user_id, "creator")

    with _hold_lock_after(factory, "phone", SUPERSEDE_SQL) as reached:
        phone, laptop = _in_parallel(
            partial(_open, factory, user_id, "pro", base_id),
            _after(reached, partial(_open, factory, user_id, "pro", base_id)),
            names=["phone", "laptop"],
        )

    assert isinstance(phone, uuid.UUID) and laptop == phone
    with factory() as db:
        current = db.scalars(
            select(Payment).where(Payment.user_id == user_id, Payment.status == "pending")
        ).one()
        assert (current.id, current.plan) == (phone, "pro")


def test_late_choice_after_new_payment_is_refused(factory: sessionmaker[Session]) -> None:
    """Устройство со старой картиной (видело Creator, уже заменённый на Pro) выбирает Creator
    снова: 409, платёж Pro не тронут."""
    user_id = _new_user(factory)
    base_id = _open(factory, user_id, "creator")
    pro_id = _open(factory, user_id, "pro", base_id)
    with pytest.raises(BillingError) as caught:
        _open(factory, user_id, "creator", base_id)
    assert caught.value.message == billing_service.CHOICE_CHANGED
    with factory() as db:
        stored = db.get(Payment, pro_id)
        assert stored is not None and stored.status == "pending"


def test_parallel_resends_after_unknown_send_one_message(factory: sessionmaker[Session]) -> None:
    """Доставка неизвестна; пользователь жмёт «Отправить ещё раз» в двух вкладках сразу —
    одно повторное сообщение, второй запрос получает 409 или уже доставленный платёж."""
    user_id = _new_user(factory)
    payment_id = _open(factory, user_id, "pro")
    lost = SlowTelegram(delay=0, no_reply=True)
    unknown = _submit(factory, lost, user_id, payment_id)
    assert billing_service.delivery_state(unknown, NOW) == "unknown"

    telegram = SlowTelegram(delay=0.3)
    results = _in_parallel(
        *[partial(_submit, factory, telegram, user_id, payment_id, resend=True)] * 3
    )

    assert len(telegram.sent) == 1 and telegram.sent[0].startswith("🔁")
    assert all(
        (isinstance(r, Payment)) or (isinstance(r, BillingError) and r.status == 409)
        for r in results
    )
    with factory() as db:
        stored = db.get(Payment, payment_id)
        assert stored is not None and billing_service.is_submitted(stored)


def test_parallel_submits_send_one_message(factory: sessionmaker[Session]) -> None:
    user_id = _new_user(factory)
    payment_id = _open(factory, user_id, "pro")
    telegram = SlowTelegram(delay=0.3)

    results = _in_parallel(*[lambda: _submit(factory, telegram, user_id, payment_id)] * 4)

    assert len(telegram.sent) == 1
    ok = [r for r in results if isinstance(r, Payment)]
    busy = [r for r in results if isinstance(r, BillingError)]
    assert len(ok) + len(busy) == 4 and ok
    assert all(r.status == 409 and r.message == billing_service.SENDING_NOW for r in busy)


def test_parallel_opens_leave_one_pending_payment(factory: sessionmaker[Session]) -> None:
    user_id = _new_user(factory)
    _open(factory, user_id, "creator")

    results = _in_parallel(
        *[(lambda o=o: _open(factory, user_id, o)) for o in ["pro", "creator"] * 4]
    )

    assert not [r for r in results if isinstance(r, Exception)]
    with factory() as db:
        pending = list(
            db.scalars(
                select(Payment).where(Payment.user_id == user_id, Payment.status == "pending")
            )
        )
        assert len(pending) == 1
        superseded = db.scalar(
            select(func.count())
            .select_from(Payment)
            .where(Payment.user_id == user_id, Payment.decided_by == "superseded")
        )
        assert superseded is not None and superseded >= 1


def test_double_approve_in_parallel_grants_once(factory: sessionmaker[Session]) -> None:
    user_id = _new_user(factory)
    payment_id = _open(factory, user_id, "creator")
    _submit(factory, SlowTelegram(0), user_id, payment_id)

    def approve() -> Payment | None:
        with factory() as db:
            return billing_service.decide(db, payment_id, "approve", "test", NOW)

    results = _in_parallel(approve, approve, approve)

    assert sum(1 for r in results if isinstance(r, Payment)) == 1
    with factory() as db:
        count = db.scalar(
            select(func.count()).select_from(AccessPeriod).where(AccessPeriod.user_id == user_id)
        )
        assert count == 1
