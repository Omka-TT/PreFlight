"""Журнал засчитанных действий (usage_events) и подсказки о тарифе (upsell_events).

Лимиты по этому журналу включит этап 11; сейчас он только пишется, чтобы к этапу 11
была реальная история. Запись идемпотентна: повтор той же задачи или того же действия
(тот же subject_key) не создаёт вторую строку.
"""

import logging
import uuid
from typing import Any, Literal

from sqlalchemy import select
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
    """Момент ценности для подсказки о тарифе (показ — этап 11). Один раз на ключ."""
    event = UpsellEvent(user_id=user_id, kind=kind, dedupe_key=dedupe_key, context=context or {})
    try:
        with db.begin_nested():
            db.add(event)
    except IntegrityError:
        return False
    return True
