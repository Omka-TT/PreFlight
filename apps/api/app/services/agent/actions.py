"""Карточки подтверждения: платное действие тренера выполняет только кнопка пользователя.

Подтверждение — один атомарный UPDATE … WHERE id, user_id, status='pending',
expires_at > now RETURNING: двойное нажатие выполнит действие один раз, чужая карточка
неотличима от несуществующей (404), просроченная не срабатывает (409).
"""

import datetime as dt
import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.errors import ServiceError
from app.core.locale import Locale
from app.core.plans import PlansConfig
from app.core.security import AuthenticatedUser
from app.db.models import AgentAction
from app.schemas.agent import ActionResultOut
from app.schemas.versions import ResultIn
from app.services import jobs as jobs_service
from app.services import results as results_service

NOT_FOUND = "Карточка не найдена"
USED_OR_EXPIRED = "Карточка уже использована или срок её действия истёк"


def _decide(
    db: Session,
    user: AuthenticatedUser,
    action_id: uuid.UUID,
    status: str,
    now: dt.datetime,
) -> tuple[uuid.UUID, str, dict[str, Any]]:
    row = db.execute(
        update(AgentAction)
        .where(
            AgentAction.id == action_id,
            AgentAction.user_id == user.id,
            AgentAction.status == "pending",
            AgentAction.expires_at > now,
        )
        .values(status=status, decided_at=now)
        .returning(AgentAction.project_id, AgentAction.kind, AgentAction.payload)
    ).first()
    if row is None:
        db.rollback()
        exists = db.scalar(
            select(AgentAction.id).where(
                AgentAction.id == action_id, AgentAction.user_id == user.id
            )
        )
        raise ServiceError(
            404 if exists is None else 409, NOT_FOUND if exists is None else USED_OR_EXPIRED
        )
    return row[0], row[1], dict(row[2] or {})


def confirm_action(
    db: Session,
    user: AuthenticatedUser,
    plans: PlansConfig,
    action_id: uuid.UUID,
    *,
    now: Callable[[], dt.datetime] = jobs_service.utc_now,
    report_language: Locale = "ru",
) -> ActionResultOut:
    moment = now()
    project_id, kind, payload = _decide(db, user, action_id, "confirmed", moment)
    db.commit()
    try:
        if kind == "recheck":
            jobs_service.enqueue_review(
                db, user, plans, project_id, now=now, report_language=report_language
            )
        elif kind == "log_result":
            results_service.save_result(
                db, user, project_id, ResultIn.model_validate(payload), now=moment
            )
    except ServiceError:
        # Действие не выполнено (нет минут, исходник удалён): карточку можно нажать снова.
        db.rollback()
        db.execute(
            update(AgentAction)
            .where(AgentAction.id == action_id, AgentAction.user_id == user.id)
            .values(status="pending", decided_at=None)
        )
        db.commit()
        raise
    return ActionResultOut(id=action_id, status="confirmed", project_id=project_id)


def decline_action(
    db: Session,
    user: AuthenticatedUser,
    action_id: uuid.UUID,
    *,
    now: Callable[[], dt.datetime] = jobs_service.utc_now,
) -> ActionResultOut:
    project_id, _kind, _payload = _decide(db, user, action_id, "declined", now())
    db.commit()
    return ActionResultOut(id=action_id, status="declined", project_id=project_id)
