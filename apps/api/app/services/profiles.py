"""Профиль и расход минут. Все запросы фильтруются по user_id из токена."""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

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
