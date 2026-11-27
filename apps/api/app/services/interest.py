"""«Хочу, сообщите» на страницах будущих разделов: одна запись на пользователя и раздел."""

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import FeatureInterest
from app.schemas.me import Feature


def list_interest(db: Session, user_id: uuid.UUID) -> list[Feature]:
    rows = db.scalars(
        select(FeatureInterest.feature)
        .where(FeatureInterest.user_id == user_id)
        .order_by(FeatureInterest.feature)
    ).all()
    known: dict[str, Feature] = {"calendar": "calendar", "brand": "brand"}
    return [known[row] for row in rows if row in known]


def add_interest(db: Session, user_id: uuid.UUID, feature: Feature) -> None:
    exists = db.scalar(
        select(FeatureInterest.id).where(
            FeatureInterest.user_id == user_id, FeatureInterest.feature == feature
        )
    )
    if exists is not None:
        return
    db.add(FeatureInterest(user_id=user_id, feature=feature))
    try:
        db.commit()
    except IntegrityError:
        # Два одновременных нажатия: вторую запись не пустил уникальный индекс.
        db.rollback()
