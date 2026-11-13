"""Модели БД (этап 1). Таблицы clips, brand_kits, connected_accounts и scheduled_posts
добавятся миграциями на этапах 8-10.

Бэкенд подключается к БД напрямую и обходит RLS, поэтому каждый запрос обязан
фильтровать строки по владельцу (user_id из проверенного токена).
"""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    SmallInteger,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    false,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

# JSONB в PostgreSQL; обычный JSON в SQLite, на котором идут тесты.
JsonType = JSON().with_variant(JSONB(), "postgresql")

PLAN_CHECK = "plan IN ('free', 'starter', 'pro')"


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


# Таблица Supabase Auth. Описана только ради внешних ключей: Alembic её не создаёт
# и не меняет (схема auth исключена в migrations/env.py).
auth_users = Table(
    "users",
    Base.metadata,
    Column("id", Uuid, primary_key=True),
    schema="auth",
)

_USER_FK = "auth.users.id"


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(Uuid, primary_key=True, default=uuid.uuid4)


def _owner() -> Mapped[uuid.UUID]:
    return mapped_column(Uuid, ForeignKey(_USER_FK, ondelete="CASCADE"), index=True)


def _created_at() -> Mapped[dt.datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


def _updated_at() -> Mapped[dt.datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Profile(Base):
    __tablename__ = "profiles"
    __table_args__ = (CheckConstraint(PLAN_CHECK, name="plan"),)

    # Совпадает с auth.users.id; строка создаётся триггером при регистрации.
    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey(_USER_FK, ondelete="CASCADE"), primary_key=True
    )
    email: Mapped[str | None] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    plan: Mapped[str] = mapped_column(Text, server_default="free")
    locale: Mapped[str] = mapped_column(Text, server_default="ru")
    onboarding_completed: Mapped[bool] = mapped_column(Boolean, server_default=false())
    terms_accepted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    data_improvement_consent: Mapped[bool] = mapped_column(Boolean, server_default=false())
    created_at: Mapped[dt.datetime] = _created_at()
    updated_at: Mapped[dt.datetime] = _updated_at()


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint("mode IN ('review', 'clipping')", name="mode"),
        CheckConstraint("source_type IN ('upload', 'youtube')", name="source_type"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = _owner()
    mode: Mapped[str] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text, server_default="")
    status: Mapped[str] = mapped_column(Text, server_default="created")
    # Длительность исходника в секундах.
    duration: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    # Опции запуска с главного экрана: язык, длина клипов, тема-подсказка, диапазон.
    options: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    # Когда пользователь подтвердил права на видео по ссылке.
    rights_confirmed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = _created_at()
    deleted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class Video(Base):
    __tablename__ = "videos"
    __table_args__ = (
        CheckConstraint("size_bytes IS NULL OR size_bytes >= 0", name="size_bytes"),
        # Один загруженный файл нельзя зарегистрировать дважды.
        UniqueConstraint("storage_path", name="uq_videos_storage_path"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = _owner()
    # Пусто, пока файл не загружен, и после удаления исходника по расписанию.
    storage_path: Mapped[str | None] = mapped_column(Text)
    original_filename: Mapped[str | None] = mapped_column(Text)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    content_type: Mapped[str | None] = mapped_column(Text)
    version_of: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("videos.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(Text, server_default="created")
    duration: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    created_at: Mapped[dt.datetime] = _created_at()
    deleted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class Transcript(Base):
    __tablename__ = "transcripts"

    video_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("videos.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = _owner()
    language: Mapped[str | None] = mapped_column(Text)
    # Список слов с тайм-кодами: [{"word": "...", "start": 0.0, "end": 0.4}, ...]
    words: Mapped[list[dict[str, Any]]] = mapped_column(JsonType, default=list)
    created_at: Mapped[dt.datetime] = _created_at()


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (CheckConstraint("progress BETWEEN 0 AND 100", name="progress"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = _owner()
    step: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    progress: Mapped[int] = mapped_column(SmallInteger, server_default="0")
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = _created_at()


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (CheckConstraint("score IS NULL OR score BETWEEN 0 AND 100", name="score"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    video_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("videos.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = _owner()
    score: Mapped[int | None] = mapped_column(SmallInteger)
    verdict: Mapped[str | None] = mapped_column(Text)
    subscores: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    criteria: Mapped[list[dict[str, Any]]] = mapped_column(JsonType, default=list)
    advice: Mapped[list[dict[str, Any]]] = mapped_column(JsonType, default=list)
    # Версии моделей ИИ и рубрики, которыми получен отчёт.
    model_versions: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    created_at: Mapped[dt.datetime] = _created_at()


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant', 'tool')", name="role"),
        Index("ix_chat_messages_user_id_created_at", "user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(_USER_FK, ondelete="CASCADE"))
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="CASCADE")
    )
    role: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = _created_at()


class UserNote(Base):
    __tablename__ = "user_notes"
    __table_args__ = (UniqueConstraint("user_id", "key", name="uq_user_notes_user_id_key"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(_USER_FK, ondelete="CASCADE"))
    key: Mapped[str] = mapped_column(Text)
    value: Mapped[str] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = _created_at()
    updated_at: Mapped[dt.datetime] = _updated_at()


class AgentRun(Base):
    __tablename__ = "agent_runs"

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = _owner()
    model: Mapped[str] = mapped_column(Text)
    input_tokens: Mapped[int] = mapped_column(Integer, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, server_default="0")
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), server_default="0")
    steps: Mapped[int] = mapped_column(SmallInteger, server_default="0")
    status: Mapped[str] = mapped_column(Text, server_default="completed")
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = _created_at()


class Result(Base):
    """Фактические просмотры после публикации (вводит пользователь)."""

    __tablename__ = "results"
    __table_args__ = (
        CheckConstraint("views_48h IS NULL OR views_48h >= 0", name="views_48h"),
        CheckConstraint("views_7d IS NULL OR views_7d >= 0", name="views_7d"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    video_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("videos.id", ondelete="CASCADE"), unique=True
    )
    user_id: Mapped[uuid.UUID] = _owner()
    views_48h: Mapped[int | None] = mapped_column(BigInteger)
    views_7d: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[dt.datetime] = _created_at()
    updated_at: Mapped[dt.datetime] = _updated_at()


class Subscription(Base):
    __tablename__ = "subscriptions"
    __table_args__ = (CheckConstraint(PLAN_CHECK, name="plan"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey(_USER_FK, ondelete="CASCADE"), unique=True
    )
    plan: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    provider: Mapped[str | None] = mapped_column(Text)
    provider_customer_id: Mapped[str | None] = mapped_column(Text)
    provider_subscription_id: Mapped[str | None] = mapped_column(Text)
    current_period_end: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = _created_at()
    updated_at: Mapped[dt.datetime] = _updated_at()


class UsageCounter(Base):
    __tablename__ = "usage_counters"
    __table_args__ = (
        CheckConstraint("minutes_used >= 0", name="minutes_used"),
        CheckConstraint("messages_used >= 0", name="messages_used"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey(_USER_FK, ondelete="CASCADE"), primary_key=True
    )
    # Первый день расчётного месяца (UTC).
    period: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    minutes_used: Mapped[Decimal] = mapped_column(Numeric(10, 2), server_default="0")
    messages_used: Mapped[int] = mapped_column(Integer, server_default="0")
