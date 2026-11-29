"""Журнал засчитанных действий (usage_events) и подсказки о тарифе (upsell_events).

Лимиты по журналу не считаются (его стирает «удалить все мои данные»): проверки —
`services/entitlements.py`. Запись идемпотентна: повтор той же задачи или того же действия
(тот же subject_key) не создаёт вторую строку.
"""

import datetime as dt
import logging
import uuid
from typing import Any, Literal

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Profile, UpsellEvent, UsageEvent

logger = logging.getLogger(__name__)

UsageKind = Literal[
    "review",
    "review_cached",
    "compare_versions",
    "export_markers",
    "share_link",
    "payment_submitted",
    "access_granted",
]
UpsellKind = Literal["first_report", "score_improved", "one_free_left", "paywall"]
# Подсказки, которые видит пользователь («paywall» — только счёт для аналитики).
SHOWN_UPSELLS: tuple[UpsellKind, ...] = ("first_report", "score_improved", "one_free_left")


def _plan_of(db: Session, user_id: uuid.UUID) -> str:
    plan = db.scalar(select(Profile.plan).where(Profile.id == user_id))
    return plan or "free"


def has_event(db: Session, user_id: uuid.UUID, kind: UsageKind) -> bool:
    return (
        db.scalar(
            select(UsageEvent.id)
            .where(UsageEvent.user_id == user_id, UsageEvent.kind == kind)
            .limit(1)
        )
        is not None
    )


def subject_keys(db: Session, user_id: uuid.UUID, kind: UsageKind) -> set[str]:
    rows = db.scalars(
        select(UsageEvent.subject_key).where(UsageEvent.user_id == user_id, UsageEvent.kind == kind)
    )
    return {value for value in rows if value}


def record_usage(
    db: Session,
    user_id: uuid.UUID,
    kind: UsageKind,
    *,
    billed: bool,
    project_id: uuid.UUID | None = None,
    job_id: uuid.UUID | None = None,
    subject_key: str | None = None,
    plan: str | None = None,
    guard_duplicate: bool = True,
) -> bool:
    """Добавляет событие в текущую транзакцию. False — такое событие уже есть.

    plan — тариф, если вызывающий код его уже прочитал (без лишнего запроса).
    guard_duplicate=False — вызывающий код знает, что дубля быть не может: событие
    добавляется без SAVEPOINT (каждый SAVEPOINT — обращение к далёкой базе).
    """
    event = UsageEvent(
        user_id=user_id,
        kind=kind,
        billed=billed,
        plan=plan or _plan_of(db, user_id),
        project_id=project_id,
        job_id=job_id,
        subject_key=subject_key,
    )
    if not guard_duplicate:
        db.add(event)
        return True
    try:
        with db.begin_nested():
            db.add(event)
    except IntegrityError:
        return False
    return True


def record_upsell(
    db: Session,
    user_id: uuid.UUID,
    kind: UpsellKind,
    *,
    dedupe_key: str = "",
    context: dict[str, Any] | None = None,
) -> bool:
    """Момент ценности для подсказки о тарифе. Один раз на ключ: повтор ничего не добавляет."""
    insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    result = db.execute(
        insert(UpsellEvent)
        .values(
            id=uuid.uuid4(),
            user_id=user_id,
            kind=kind,
            dedupe_key=dedupe_key,
            context=context or {},
        )
        .on_conflict_do_nothing(
            index_elements=[UpsellEvent.user_id, UpsellEvent.kind, UpsellEvent.dedupe_key]
        )
    )
    return bool(getattr(result, "rowcount", 0))


UpsellAction = Literal["shown", "dismissed", "clicked"]


def next_upsell(db: Session, user_id: uuid.UUID, now: dt.datetime) -> UpsellEvent | None:
    """Самая старая ещё не показанная подсказка. С оплаченным доступом подсказок нет."""
    from app.services import entitlements

    if entitlements.has_paid_access(db, user_id, now):
        return None
    return db.scalars(
        select(UpsellEvent)
        .where(
            UpsellEvent.user_id == user_id,
            UpsellEvent.kind.in_(SHOWN_UPSELLS),
            UpsellEvent.shown_at.is_(None),
            UpsellEvent.dismissed_at.is_(None),
        )
        .order_by(UpsellEvent.created_at)
        .limit(1)
    ).first()


def mark_upsell(
    db: Session, user_id: uuid.UUID, event_id: uuid.UUID, action: UpsellAction, now: dt.datetime
) -> bool:
    """Отметка показа, закрытия или нажатия. Чужая или несуществующая подсказка — False."""
    column = {"shown": "shown_at", "dismissed": "dismissed_at", "clicked": "clicked_at"}[action]
    values: dict[str, Any] = {column: now}
    if action != "shown":
        # Закрыта или нажата — значит, и показана.
        values["shown_at"] = func.coalesce(UpsellEvent.shown_at, now)
    result = db.execute(
        update(UpsellEvent)
        .where(UpsellEvent.id == event_id, UpsellEvent.user_id == user_id)
        .values(**values)
    )
    db.commit()
    return bool(getattr(result, "rowcount", 0))
