"""Профиль канала («Бренд», 30.11.2026): хранение, заполнение из онбординга, контекст для ИИ.

Профиль — данные автора, а не инструкции: в запросы Gemini (разбор) и тренера он идёт
словами в блоке данных, после той же чистки, что и остальные пользовательские тексты.
Баллы профиль не меняет: рубрика и формула одни для всех (иначе оценки разных авторов
перестали бы быть сопоставимы), меняется подача причин и советов.
"""

import hashlib
import json
import uuid
from typing import get_args

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import BrandProfile
from app.schemas.brand import BrandNiche, BrandPlatform, BrandProfileIn, BrandProfileOut

# Слова для ИИ (рубрика и промпт тренера русские; ответ — на языке пользователя).
NICHE_WORDS: dict[str, str] = {
    "games": "игры",
    "education": "образование",
    "beauty": "красота и стиль",
    "business": "бизнес",
    "humor": "юмор",
    "travel": "путешествия",
    "food": "еда",
    "sport": "спорт",
    "lifestyle": "лайфстайл",
    "expert": "экспертный блог",
    "other": "другое",
}
TONE_WORDS: dict[str, str] = {
    "friendly": "дружелюбный",
    "provocative": "провокационный",
    "calm_expert": "спокойный экспертный",
    "energetic": "энергичный",
    "humorous": "с юмором",
    "other": "другой",
}
GOAL_WORDS: dict[str, str] = {
    "followers": "рост подписчиков",
    "sales": "продажи и заявки",
    "reach": "охваты",
    "other": "другая",
}
PLATFORM_WORDS: dict[str, str] = {
    "tiktok": "TikTok",
    "instagram_reels": "Instagram Reels",
    "youtube_shorts": "YouTube Shorts",
}
# Цель онбординга → цель профиля канала (остальные цели онбординга профиль не заполняют).
ONBOARDING_GOALS: dict[str, str] = {
    "first_followers": "followers",
    "more_views": "reach",
    "sales": "sales",
}
# Платформы онбординга: «youtube_shorts», «instagram_reels», «tiktok» — те же значения.
_PLATFORMS = set(get_args(BrandPlatform))
_NICHES = set(get_args(BrandNiche))


def get_brand(db: Session, user_id: uuid.UUID) -> BrandProfile | None:
    return db.scalar(select(BrandProfile).where(BrandProfile.user_id == user_id))


def _filled(row: BrandProfile) -> bool:
    return bool(
        row.niche
        or row.niche_details
        or row.audience
        or row.tone
        or row.tone_details
        or row.goal
        or row.platforms
    )


def brand_out(row: BrandProfile | None) -> BrandProfileOut:
    if row is None:
        return BrandProfileOut()
    return BrandProfileOut.model_validate(
        {
            "niche": row.niche,
            "niche_details": row.niche_details or "",
            "audience": row.audience or "",
            "tone": row.tone,
            "tone_details": row.tone_details or "",
            "goal": row.goal,
            "platforms": [item for item in (row.platforms or []) if item in _PLATFORMS],
            "filled": _filled(row),
        }
    )


def save_brand(db: Session, user_id: uuid.UUID, request: BrandProfileIn) -> BrandProfileOut:
    """Профиль целиком (свой: user_id из токена)."""
    row = get_brand(db, user_id)
    if row is None:
        row = BrandProfile(user_id=user_id)
        db.add(row)
    row.niche = request.niche
    row.niche_details = request.niche_details
    row.audience = request.audience
    row.tone = request.tone
    row.tone_details = request.tone_details
    row.goal = request.goal
    row.platforms = list(dict.fromkeys(request.platforms))
    db.commit()
    return brand_out(row)


def prefill_from_onboarding(
    db: Session, user_id: uuid.UUID, *, niche: str, goal: str, platforms: list[str]
) -> None:
    """Первый профиль из ответов онбординга (без commit). Уже заполненный не трогается."""
    if get_brand(db, user_id) is not None:
        return
    db.add(
        BrandProfile(
            user_id=user_id,
            niche=niche if niche in _NICHES else None,
            goal=ONBOARDING_GOALS.get(goal),
            platforms=[item for item in dict.fromkeys(platforms) if item in _PLATFORMS],
        )
    )


def brand_context(row: BrandProfile | None) -> dict[str, str] | None:
    """Профиль словами для запросов ИИ; пустой профиль — None."""
    if row is None:
        return None
    context: dict[str, str] = {}
    niche = NICHE_WORDS.get(row.niche or "", "")
    if niche or row.niche_details:
        context["niche"] = ", ".join(part for part in (niche, row.niche_details) if part)
    if row.audience:
        context["audience"] = row.audience
    tone = TONE_WORDS.get(row.tone or "", "")
    if tone or row.tone_details:
        context["tone"] = ", ".join(part for part in (tone, row.tone_details) if part)
    if row.goal in GOAL_WORDS:
        context["goal"] = GOAL_WORDS[row.goal]
    platforms = [PLATFORM_WORDS[item] for item in (row.platforms or []) if item in PLATFORM_WORDS]
    if platforms:
        context["platforms"] = ", ".join(platforms)
    return context or None


def context_hash(context: dict[str, str] | None) -> str | None:
    """Отпечаток профиля для кеша отчётов: другой профиль — другой разбор."""
    if not context:
        return None
    payload = json.dumps(context, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]
