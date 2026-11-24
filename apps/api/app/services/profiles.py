"""Профиль и расход минут. Все запросы фильтруются по user_id из токена."""

import datetime as dt
import uuid
from decimal import ROUND_CEILING, Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import limits_disabled
from app.core.errors import ServiceError
from app.core.plans import PlansConfig
from app.core.security import AuthenticatedUser
from app.db.models import Profile, UsageCounter


def current_period(today: dt.date | None = None) -> dt.date:
    """Первый день текущего расчётного месяца (UTC)."""
    day = today or dt.datetime.now(dt.UTC).date()
    return day.replace(day=1)


def get_or_create_profile(db: Session, user_id: uuid.UUID, email: str | None) -> Profile:
    """Профиль обычно создаёт триггер БД; здесь страховка для старых аккаунтов."""
    profile = db.get(Profile, user_id)
    if profile is not None:
        return profile

    profile = Profile(id=user_id, email=email)
    db.add(profile)
    try:
        db.commit()
    except IntegrityError:
        # Параллельный запрос успел создать строку раньше.
        db.rollback()
        existing = db.get(Profile, user_id)
        if existing is None:
            raise
        return existing
    db.refresh(profile)
    return profile


def get_minutes_used(db: Session, user_id: uuid.UUID, period: dt.date) -> Decimal:
    value = db.scalar(
        select(UsageCounter.minutes_used).where(
            UsageCounter.user_id == user_id,
            UsageCounter.period == period,
        )
    )
    return value if value is not None else Decimal(0)


def minutes_limit(db: Session, user_id: uuid.UUID, email: str | None, plans: PlansConfig) -> int:
    profile = get_or_create_profile(db, user_id, email)
    return plans.limits_for(profile.plan).minutes_per_month


def check_minutes_available(db: Session, user: AuthenticatedUser, plans: PlansConfig) -> None:
    """Лимит проверяется до дорогих операций: без минут загрузка и проверка не начинаются.

    Переключатель разработки LIMITS_DISABLED снимает проверку (минуты всё равно считаются).
    """
    if limits_disabled():
        return
    limit = minutes_limit(db, user.id, user.email, plans)
    used = get_minutes_used(db, user.id, current_period())
    if used >= limit:
        raise ServiceError(
            403,
            f"Минуты обработки на этот месяц закончились ({limit} из {limit}). "
            "Они обновятся в начале следующего месяца, либо можно улучшить тариф",
        )


def billed_minutes(duration_sec: float) -> Decimal:
    """1 кредит = 1 минута исходного видео; списание с точностью до сотой минуты, вверх."""
    return (Decimal(str(duration_sec)) / 60).quantize(Decimal("0.01"), rounding=ROUND_CEILING)


def charge_minutes(db: Session, user_id: uuid.UUID, minutes: Decimal, period: dt.date) -> None:
    """Прибавляет минуты к счётчику месяца. Коммит делает вызывающий код вместе с отчётом."""
    counter = db.get(UsageCounter, (user_id, period), with_for_update=True)
    if counter is None:
        db.add(UsageCounter(user_id=user_id, period=period, minutes_used=minutes))
        return
    counter.minutes_used = counter.minutes_used + minutes
