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
from functools import partial
from typing import Any

import pytest
from sqlalchemy import Engine, create_engine, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.plans import get_plans
from app.db.models import AccessPeriod, Base, Payment, Profile, auth_users
from app.services import billing as billing_service
from app.services.billing import BillingError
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

    def __init__(self, delay: float) -> None:
        self.delay = delay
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
            return 1000 + len(self.sent)

    def close_payment(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    def answer_callback(self, *_args: Any) -> None:
        return None

    def get_updates(self, *_args: Any) -> list[dict[str, Any]]:
        return []


def _in_parallel(*tasks: Callable[[], Any]) -> list[Any]:
    """Запустить задачи одновременно (общий барьер); результат или исключение каждой."""
    barrier = threading.Barrier(len(tasks))
    results: list[Any] = [None] * len(tasks)

    def run(index: int, task: Callable[[], Any]) -> None:
        barrier.wait()
        try:
            results[index] = task()
        except Exception as exc:  # результат проверяет тест
            results[index] = exc

    threads = [threading.Thread(target=run, args=(i, t)) for i, t in enumerate(tasks)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return results


def _open(factory: sessionmaker[Session], user_id: uuid.UUID, offer: str) -> uuid.UUID:
    with factory() as db:
        payment = billing_service.open_payment(db, user_id, get_plans(), offer, NOW)  # type: ignore[arg-type]
        return payment.id


def _submit(
    factory: sessionmaker[Session],
    telegram: SlowTelegram,
    user_id: uuid.UUID,
    payment_id: uuid.UUID,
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
        )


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


def test_simultaneous_submit_and_switch_never_mismatch(factory: sessionmaker[Session]) -> None:
    """30 раз одновременно «Я оплатил» (Creator) и выбор Pro. Допустимы только два исхода:
    ушёл Creator и выбор Pro получил 409, либо Pro заменил платёж, а Creator админу не ушёл.
    Ни разу админ не видит одну сумму при другом тарифе в базе."""
    creator = get_plans().billing.offers["creator"]
    outcomes: set[str] = set()
    for _ in range(30):
        user_id = _new_user(factory)
        payment_id = _open(factory, user_id, "creator")
        telegram = SlowTelegram(delay=0.01)
        sent, switched = _in_parallel(
            partial(_submit, factory, telegram, user_id, payment_id),
            partial(_open, factory, user_id, "pro"),
        )
        with factory() as db:
            stored = db.get(Payment, payment_id)
            assert stored is not None
            # Снимок платежа не менялся никогда.
            assert (stored.plan, int(stored.amount)) == (creator.plan, creator.price)
            if isinstance(sent, Payment):
                assert isinstance(switched, BillingError) and switched.status == 409
                assert len(telegram.sent) == 1 and f"Сумма: {creator.price} KGS" in telegram.sent[0]
                assert stored.status == "pending" and billing_service.is_submitted(stored)
                outcomes.add("sent")
            else:
                assert isinstance(sent, BillingError) and sent.status == 409
                assert isinstance(switched, uuid.UUID) and switched != payment_id
                assert telegram.sent == []
                assert (stored.status, stored.decided_by) == ("rejected", "superseded")
                outcomes.add("switched")
            pending = db.scalar(
                select(func.count())
                .select_from(Payment)
                .where(Payment.user_id == user_id, Payment.status == "pending")
            )
            assert pending == 1
    assert outcomes  # хотя бы один исход; оба — если планировщик их перемешал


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
