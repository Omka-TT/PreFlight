"""Лимит сообщений тренеру и потолок токенов диалога (решение владельца 16.12.2026).

Лимит считается не в сутках, а в окне:
- с оплаченным доступом — действующий период (`access_periods`, тот же, что у счёта проверок:
  самый высокий тариф): сообщения с начала периода; новый период (продление, переход на Pro,
  следующий помесячный отрезок) — новый лимит;
- без оплаченного доступа — календарный месяц UTC; если в этом месяце кончился оплаченный
  период, окно начинается с его конца (сообщения платного периода бесплатный лимит не тратят).
Часовой пояс пользователя на окно не влияет: всё в UTC.

Одно засчитанное сообщение — один запуск `agent_runs` с `counted = true`, сколько бы вызовов
модели (повторы, запасная модель, переписывание) он ни сделал. Запуск, упавший без ответа,
снимает отметку (`counted = false`, см. `loop._finish_failed`). Ответы кодом и приветствие
не засчитываются.

Проверка лимита и запись запуска — одна транзакция под блокировкой строки профиля
(SELECT … FOR UPDATE): параллельные запросы одного пользователя выстраиваются в очередь, и
второй видит запуск первого.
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
from app.db.models import AccessPeriod, AgentRun, ChatMessage, Profile
from app.services.entitlements import current_period
from app.services.profiles import get_or_create_profile

RunKind = Literal["chat", "greeting"]
CoachWindow = Literal["month", "period"]


@dataclass(frozen=True)
class CoachUsage:
    used: int
    limit: int
    # Начало окна счёта и когда лимит обновится (UTC).
    window_start: dt.datetime
    resets_at: dt.datetime
    # month — календарный месяц (без оплаты), period — оплаченный период.
    window: CoachWindow
    plan: str
    # Переключатель разработки LIMITS_DISABLED: лимит не действует, счётчик идёт.
    unlimited: bool = False

    @property
    def left(self) -> int:
        return max(self.limit - self.used, 0)


def _utc(value: dt.datetime) -> dt.datetime:
    # SQLite в тестах возвращает время без пояса; в PostgreSQL оно уже с поясом.
    return value.replace(tzinfo=dt.UTC) if value.tzinfo is None else value.astimezone(dt.UTC)


def month_start(moment: dt.datetime) -> dt.datetime:
    utc = _utc(moment)
    return utc.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def next_month_start(moment: dt.datetime) -> dt.datetime:
    start = month_start(moment)
    return (
        start.replace(year=start.year + 1, month=1)
        if start.month == 12
        else start.replace(month=start.month + 1)
    )


def coach_window(
    db: Session, user: AuthenticatedUser, plans: PlansConfig, now: dt.datetime
) -> tuple[str, CoachWindow, dt.datetime, dt.datetime]:
    """Тариф, вид окна, начало окна и момент обновления лимита."""
    profile = get_or_create_profile(db, user.id, user.email)
    moment = _utc(now)
    period = current_period(db, user.id, moment)
    if period is not None:
        return period.plan, "period", _utc(period.starts_at), _utc(period.ends_at)
    start = month_start(moment)
    last_paid_end = db.scalar(
        select(func.max(AccessPeriod.ends_at)).where(
            AccessPeriod.user_id == user.id,
            AccessPeriod.ends_at <= moment,
            AccessPeriod.ends_at > start,
        )
    )
    if last_paid_end is not None:
        start = max(start, _utc(last_paid_end))
    # Тариф без периода — из профиля (старые ручные отметки); у новых аккаунтов free.
    return profile.plan, "month", start, next_month_start(moment)


def coach_usage(
    db: Session, user: AuthenticatedUser, plans: PlansConfig, now: dt.datetime
) -> CoachUsage:
    plan, window, start, resets_at = coach_window(db, user, plans, now)
    used = db.scalar(
        select(func.count(AgentRun.id)).where(
            AgentRun.user_id == user.id,
            AgentRun.counted.is_(True),
            AgentRun.created_at >= start,
        )
    )
    return CoachUsage(
        used=int(used or 0),
        limit=plans.limits_for(plan).coach_messages,
        window_start=start,
        resets_at=resets_at,
        window=window,
        plan=plan,
        unlimited=limits_disabled(),
    )


def usage_payload(usage: CoachUsage) -> dict[str, object]:
    """Остаток для клиента (событие потока и /agent/conversation)."""
    return {
        "used": usage.used,
        "limit": usage.limit,
        "left": usage.left,
        "window": usage.window,
        "resets_at": usage.resets_at.isoformat(),
        "unlimited": usage.unlimited,
    }


def limit_message(usage: CoachUsage) -> str:
    return (
        f"Сообщения тренеру закончились ({usage.limit} из {usage.limit}). Лимит обновится "
        f"{usage.resets_at:%d.%m.%Y} (UTC), либо можно улучшить тариф"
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

    ServiceError 429 — лимит сообщений окна, 409 — диалог слишком длинный.
    """
    get_or_create_profile(db, user.id, user.email)
    # Блокировка строки профиля до конца транзакции: сериализует запросы пользователя.
    db.execute(select(Profile.id).where(Profile.id == user.id).with_for_update())
    moment = now()
    counted = kind == "chat"
    if counted:
        usage = coach_usage(db, user, plans, moment)
        if usage.used >= usage.limit and not usage.unlimited:
            db.rollback()
            raise ServiceError(429, limit_message(usage))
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
