"""Согласие с условиями и три шага после регистрации (платформа, ниша, цель).

Ответы пишутся в user_notes словами: их читает тренер как заметки пользователя.
Варианты — коды (схема OnboardingRequest), подписи — здесь; в интерфейсе те же подписи в
messages/ru.json (раздел onboarding).
"""

import datetime as dt
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import UserNote
from app.schemas.me import Goal, Niche, OnboardingRequest, Platform
from app.services import brand as brand_service
from app.services.profiles import get_or_create_profile

PLATFORM_LABELS: dict[Platform, str] = {
    "tiktok": "TikTok",
    "youtube_shorts": "YouTube Shorts",
    "instagram_reels": "Instagram Reels",
}
NICHE_LABELS: dict[Niche, str] = {
    "games": "игры",
    "education": "образование",
    "beauty": "красота и стиль",
    "business": "бизнес",
    "humor": "юмор",
    "travel": "путешествия",
    "food": "еда",
    "sport": "спорт",
    "other": "другое",
}
GOAL_LABELS: dict[Goal, str] = {
    "first_followers": "первые подписчики",
    "more_views": "больше просмотров",
    "better_quality": "лучше качество роликов",
    "sales": "продажи через ролики",
    "try": "просто попробовать",
}


def accept_terms(db: Session, user_id: uuid.UUID, email: str | None, now: dt.datetime) -> None:
    """Согласие с условиями и политикой. Повтор не сдвигает дату первого согласия."""
    profile = get_or_create_profile(db, user_id, email)
    if profile.terms_accepted_at is None:
        profile.terms_accepted_at = now
        db.commit()


def set_display_name(
    db: Session, user_id: uuid.UUID, email: str | None, name: str | None
) -> str | None:
    """Имя из «Настроек»; пустое — стереть (тогда показывается почта)."""
    profile = get_or_create_profile(db, user_id, email)
    profile.display_name = name
    db.commit()
    return profile.display_name


def complete_onboarding(
    db: Session,
    user_id: uuid.UUID,
    email: str | None,
    request: OnboardingRequest,
    now: dt.datetime,
) -> None:
    """Согласие, ответы и отметка «онбординг пройден» — одной транзакцией."""
    profile = get_or_create_profile(db, user_id, email)
    if profile.terms_accepted_at is None:
        profile.terms_accepted_at = now
    profile.data_improvement_consent = request.data_improvement_consent
    answers = {
        "platform": ", ".join(PLATFORM_LABELS[item] for item in request.platforms),
        "niche": NICHE_LABELS[request.niche],
        "goal": GOAL_LABELS[request.goal],
    }
    existing = {
        note.key: note
        for note in db.scalars(
            select(UserNote).where(UserNote.user_id == user_id, UserNote.key.in_(answers))
        )
    }
    for key, value in answers.items():
        note = existing.get(key)
        if note is None:
            db.add(UserNote(user_id=user_id, key=key, value=value))
        else:
            note.value = value
            note.updated_at = now
    # Профиль канала («Бренд») — из тех же ответов, если его ещё нет.
    brand_service.prefill_from_onboarding(
        db, user_id, niche=request.niche, goal=request.goal, platforms=list(request.platforms)
    )
    if request.display_name:
        profile.display_name = request.display_name
    profile.onboarding_completed = True
    db.commit()
