"""Дневной лимит сообщений и потолок токенов диалога.

Проверка лимита и запись запуска в agent_runs — одна транзакция под блокировкой строки
профиля (SELECT … FOR UPDATE): два параллельных запроса одного пользователя выстраиваются
в очередь, и второй видит запуск первого. Сутки считаются по UTC.
"""

import datetime as dt
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.agent_config import AgentConfig, AgentProvider
from app.core.config import limits_disabled
from app.core.errors import ServiceError
from app.core.plans import PlansConfig
from app.core.security import AuthenticatedUser
from app.db.models import AgentRun, ChatMessage, Profile
from app.services.entitlements import effective_plan
from app.services.profiles import get_or_create_profile

RunKind = Literal["chat", "greeting"]


@dataclass(frozen=True)
class DailyUsage:
    used: int
    limit: int
    # Переключатель разработки LIMITS_DISABLED: лимит не действует, счётчик идёт.
    unlimited: bool = False

    @property
    def left(self) -> int:
        return max(self.limit - self.used, 0)


def day_start(moment: dt.datetime) -> dt.datetime:
    utc = moment.astimezone(dt.UTC)
    return utc.replace(hour=0, minute=0, second=0, microsecond=0)


def daily_limit(db: Session, user: AuthenticatedUser, plans: PlansConfig) -> int:
    profile = get_or_create_profile(db, user.id, user.email)
    plan = effective_plan(db, user.id, profile.plan, dt.datetime.now(dt.UTC))
    return plans.limits_for(plan).coach_messages_per_day


def daily_usage(
    db: Session, user: AuthenticatedUser, plans: PlansConfig, now: dt.datetime
) -> DailyUsage:
    used = db.scalar(
        select(func.count(AgentRun.id)).where(
            AgentRun.user_id == user.id,
            AgentRun.counted.is_(True),
            AgentRun.created_at >= day_start(now),
        )
    )
    return DailyUsage(
        used=int(used or 0), limit=daily_limit(db, user, plans), unlimited=limits_disabled()
    )


def conversation_tokens(db: Session, user_id: uuid.UUID, project_id: uuid.UUID | None) -> int:
    """Токены запусков, чьи сообщения сейчас в диалоге (после очистки диалога — с нуля)."""
    project_filter = (
        ChatMessage.project_id.is_(None)
        if project_id is None
        else ChatMessage.project_id == project_id
    )
    run_ids = (
        select(ChatMessage.agent_run_id)
        .where(
            ChatMessage.user_id == user_id,
            project_filter,
            ChatMessage.agent_run_id.is_not(None),
        )
        .distinct()
    )
    total = db.scalar(
        select(func.coalesce(func.sum(AgentRun.input_tokens + AgentRun.output_tokens), 0)).where(
            AgentRun.user_id == user_id, AgentRun.id.in_(run_ids)
        )
    )
    return int(total or 0)


def reserve_run(
    db: Session,
    user: AuthenticatedUser,
    *,
    plans: PlansConfig,
    config: AgentConfig,
    provider: AgentProvider,
    model: str,
    project_id: uuid.UUID | None,
    kind: RunKind,
    now: Callable[[], dt.datetime],
) -> AgentRun:
    """Проверяет лимиты и создаёт запуск. Коммит делает вызывающий код (вместе с сообщением).

    ServiceError 429 — дневной лимит, 409 — диалог слишком длинный.
    """
    get_or_create_profile(db, user.id, user.email)
    # Блокировка строки профиля до конца транзакции: сериализует запросы пользователя.
    db.execute(select(Profile.id).where(Profile.id == user.id).with_for_update())
    moment = now()
    counted = kind == "chat"
    if counted:
        usage = daily_usage(db, user, plans, moment)
        if usage.used >= usage.limit and not usage.unlimited:
            db.rollback()
            raise ServiceError(
                429,
                f"Сообщения тренеру на сегодня закончились ({usage.limit} из {usage.limit}). "
                "Лимит обновится в 00:00 UTC, либо можно улучшить тариф",
            )
    if conversation_tokens(db, user.id, project_id) >= config.limits.max_tokens_per_conversation:
        db.rollback()
        raise ServiceError(
            409, "Диалог стал слишком длинным. Очисти его кнопкой «Новый диалог» и продолжим"
        )
    run = AgentRun(
        user_id=user.id,
        project_id=project_id,
        provider=provider,
        kind=kind,
        model=model,
        status="running",
        counted=counted,
        tool_calls=[],
        created_at=moment,
    )
    db.add(run)
    db.flush()
    return run
