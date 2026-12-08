"""Модели БД. Таблицы clips, brand_kits и connected_accounts добавятся миграциями на этапах
8-10; brand_profiles и scheduled_posts — миграция 0010 (30.11.2026).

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
    Time,
    UniqueConstraint,
    Uuid,
    false,
    func,
    text,
    true,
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
        CheckConstraint("version_number >= 1", name="version_number"),
        Index("ix_videos_project_id_version_number", "project_id", "version_number"),
        # Один загруженный файл нельзя зарегистрировать дважды.
        UniqueConstraint("storage_path", name="uq_videos_storage_path"),
        Index("ix_videos_user_id_content_sha256", "user_id", "content_sha256"),
        Index(
            "ix_videos_source_delete_after",
            "source_delete_after",
            postgresql_where=text("source_deleted_at IS NULL"),
            sqlite_where=text("source_deleted_at IS NULL"),
        ),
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
    # SHA-256 содержимого: кеш отчёта внутри одного пользователя и сравнение версий.
    content_sha256: Mapped[str | None] = mapped_column(Text)
    # Хеш, посчитанный браузером при загрузке версии: только для подсказки «уже проверялся».
    declared_sha256: Mapped[str | None] = mapped_column(Text)
    version_number: Mapped[int] = mapped_column(Integer, server_default="1")
    # Исходник удаляется из хранилища после этого момента (48 часов после проверки).
    source_delete_after: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    source_deleted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    # Обложка (кадр ролика) в бакете covers: живёт после удаления исходника, удаляется с
    # проектом. Пусто у проверок до 26.11.2026 и если кадр не получилось сделать.
    cover_path: Mapped[str | None] = mapped_column(Text)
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


JOB_STATUSES = ("queued", "running", "succeeded", "failed", "cancelled")
ACTIVE_JOB_STATUSES = ("queued", "running")
_ACTIVE_JOB_WHERE = "status IN ('queued', 'running')"


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint("progress BETWEEN 0 AND 100", name="progress"),
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')", name="status"
        ),
        Index(
            "ix_jobs_queue",
            "created_at",
            postgresql_where=text("status = 'queued'"),
            sqlite_where=text("status = 'queued'"),
        ),
        # Одна активная задача на видео: двойное нажатие «Проверить» не запустит две оплаты.
        Index(
            "uq_jobs_active_video",
            "video_id",
            unique=True,
            postgresql_where=text(_ACTIVE_JOB_WHERE),
            sqlite_where=text(_ACTIVE_JOB_WHERE),
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = _owner()
    video_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("videos.id", ondelete="CASCADE")
    )
    kind: Mapped[str] = mapped_column(Text, server_default="review")
    step: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="queued")
    attempt: Mapped[int] = mapped_column(Integer, server_default="0")
    # Воркер обновляет отметку, пока работает; зависшую задачу возвращают в очередь.
    heartbeat_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    payload: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    progress: Mapped[int] = mapped_column(SmallInteger, server_default="0")
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = _created_at()


class Report(Base):
    """Отчёт проверки. Неизменяемый: в PostgreSQL UPDATE запрещён триггером (миграция 0004)."""

    __tablename__ = "reports"
    __table_args__ = (
        CheckConstraint("score IS NULL OR score BETWEEN 0 AND 100", name="score"),
        Index("ix_reports_cache", "user_id", "content_sha256", "rubric_version", "scoring_version"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    video_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("videos.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = _owner()
    score: Mapped[int | None] = mapped_column(SmallInteger)
    verdict: Mapped[str | None] = mapped_column(Text)
    subscores: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    # Версии моделей ИИ и рубрики, которыми получен отчёт.
    model_versions: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    # Отчёт целиком (ReviewReport) и входы для пересчёта формулы без платных вызовов:
    # метрики пайплайна, метрики речи и ответ ИИ. Слова речи лежат в transcripts.
    report: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    inputs: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    content_sha256: Mapped[str | None] = mapped_column(Text)
    rubric_version: Mapped[str | None] = mapped_column(Text)
    scoring_version: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(Text)
    # Отпечаток профиля канала, с которым сделан отчёт (кеш; миграция 0010). None — без профиля.
    context_hash: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = _created_at()


USER_NOTE_KEYS = ("platform", "niche", "goal", "style", "frequent_mistakes")
CHAT_MESSAGE_MAX_CHARS = 8000
USER_NOTE_MAX_CHARS = 500
# В моделях length(): их CHECK нужны тестам на SQLite; в PostgreSQL ограничения задаёт
# миграция 0005 через char_length (для text обе функции считают символы).
_GREETING_WHERE = "meta ->> 'kind' = 'greeting'"
_GREETING_WHERE_SQLITE = "json_extract(meta, '$.kind') = 'greeting'"


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant', 'tool')", name="role"),
        CheckConstraint(f"length(content) <= {CHAT_MESSAGE_MAX_CHARS}", name="content_length"),
        Index("ix_chat_messages_user_id_created_at", "user_id", "created_at"),
        Index(
            "ix_chat_messages_user_id_project_id_created_at", "user_id", "project_id", "created_at"
        ),
        # Одно приветствие на отчёт: двойное открытие панели не создаст второе.
        Index(
            "uq_chat_messages_greeting_report",
            "report_id",
            unique=True,
            postgresql_where=text(_GREETING_WHERE),
            sqlite_where=text(_GREETING_WHERE_SQLITE),
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(_USER_FK, ondelete="CASCADE"))
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="CASCADE")
    )
    role: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    report_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("reports.id", ondelete="SET NULL")
    )
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agent_runs.id", ondelete="SET NULL")
    )
    # kind (greeting/answer/user), проверенные ссылки, флаг замены фильтром.
    meta: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    created_at: Mapped[dt.datetime] = _created_at()


class UserNote(Base):
    __tablename__ = "user_notes"
    __table_args__ = (
        UniqueConstraint("user_id", "key", name="uq_user_notes_user_id_key"),
        CheckConstraint(
            "key IN ('platform', 'niche', 'goal', 'style', 'frequent_mistakes')", name="key"
        ),
        CheckConstraint(f"length(value) <= {USER_NOTE_MAX_CHARS}", name="value_length"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(_USER_FK, ondelete="CASCADE"))
    key: Mapped[str] = mapped_column(Text)
    value: Mapped[str] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = _created_at()
    updated_at: Mapped[dt.datetime] = _updated_at()


AGENT_RUN_STATUSES = ("running", "completed", "failed", "cancelled", "blocked")


class AgentRun(Base):
    """Один ответ тренера: расход, шаги, учёт в дневном лимите."""

    __tablename__ = "agent_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'completed', 'failed', 'cancelled', 'blocked')", name="status"
        ),
        CheckConstraint("kind IN ('chat', 'greeting')", name="kind"),
        CheckConstraint("provider IN ('gemini', 'anthropic')", name="provider"),
        Index("ix_agent_runs_user_id_created_at", "user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = _owner()
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="SET NULL")
    )
    provider: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text, server_default="chat")
    # Только имена инструментов и итог (ok/error), без аргументов и содержимого.
    tool_calls: Mapped[list[dict[str, Any]]] = mapped_column(JsonType, default=list)
    # Учитывается ли запуск в дневном лимите сообщений.
    counted: Mapped[bool] = mapped_column(Boolean, server_default=true())
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    model: Mapped[str] = mapped_column(Text)
    input_tokens: Mapped[int] = mapped_column(Integer, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, server_default="0")
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), server_default="0")
    steps: Mapped[int] = mapped_column(SmallInteger, server_default="0")
    status: Mapped[str] = mapped_column(Text, server_default="running")
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = _created_at()


class AgentAction(Base):
    """Карточка подтверждения: платное действие тренера выполняется только кнопкой."""

    __tablename__ = "agent_actions"
    __table_args__ = (
        CheckConstraint("kind IN ('recheck', 'log_result')", name="kind"),
        CheckConstraint("status IN ('pending', 'confirmed', 'declined', 'expired')", name="status"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = _owner()
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agent_runs.id", ondelete="SET NULL"), index=True
    )
    kind: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = _created_at()


USAGE_EVENT_KINDS = (
    "review",
    "review_cached",
    "compare_versions",
    "export_markers",
    "share_link",
)


class UsageEvent(Base):
    """Журнал засчитанных действий (неизменяемый; в PostgreSQL UPDATE запрещён триггером)."""

    __tablename__ = "usage_events"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('review', 'review_cached', 'compare_versions', 'export_markers', "
            "'share_link', 'payment_submitted', 'access_granted')",
            name="kind",
        ),
        CheckConstraint(PLAN_CHECK, name="plan"),
        Index("ix_usage_events_user_id_kind_created_at", "user_id", "kind", "created_at"),
        # Одна строка на задачу: повтор задачи воркером не спишет проверку дважды.
        Index(
            "uq_usage_events_job_id",
            "job_id",
            unique=True,
            postgresql_where=text("job_id IS NOT NULL"),
            sqlite_where=text("job_id IS NOT NULL"),
        ),
        Index(
            "uq_usage_events_subject",
            "user_id",
            "kind",
            "subject_key",
            unique=True,
            postgresql_where=text("subject_key IS NOT NULL"),
            sqlite_where=text("subject_key IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(_USER_FK, ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(Text)
    # Засчитано ли в лимит тарифа (повтор из кеша — нет).
    billed: Mapped[bool] = mapped_column(Boolean)
    plan: Mapped[str] = mapped_column(Text)
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("jobs.id", ondelete="SET NULL")
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="SET NULL")
    )
    subject_key: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = _created_at()


class FreeAllowance(Base):
    """Бесплатные проверки по почте (этап 11): sha256(нормализованная почта + соль)."""

    __tablename__ = "free_allowances"
    __table_args__ = (CheckConstraint("reviews_used >= 0", name="reviews_used"),)

    email_hash: Mapped[str] = mapped_column(Text, primary_key=True)
    reviews_used: Mapped[int] = mapped_column(Integer, server_default="0")
    created_at: Mapped[dt.datetime] = _created_at()
    updated_at: Mapped[dt.datetime] = _updated_at()


FEATURES = ("calendar", "brand")


class FeatureInterest(Base):
    """«Хочу, сообщите» на странице будущего раздела: одна запись на пользователя и раздел."""

    __tablename__ = "feature_interest"
    __table_args__ = (
        CheckConstraint("feature IN ('calendar', 'brand')", name="feature"),
        UniqueConstraint("user_id", "feature", name="uq_feature_interest_user_id_feature"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(_USER_FK, ondelete="CASCADE"))
    feature: Mapped[str] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = _created_at()


class UpsellEvent(Base):
    """Подсказка о тарифе в момент ценности (показ — этап 11). Каждая один раз."""

    __tablename__ = "upsell_events"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('first_report', 'score_improved', 'one_free_left', 'paywall')", name="kind"
        ),
        UniqueConstraint(
            "user_id", "kind", "dedupe_key", name="uq_upsell_events_user_id_kind_dedupe_key"
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(_USER_FK, ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(Text)
    dedupe_key: Mapped[str] = mapped_column(Text, server_default="")
    context: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    shown_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    dismissed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    clicked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = _created_at()


class ReportShare(Base):
    """Публичная ссылка на отчёт: хранится только хеш токена; видео по ссылке нет."""

    __tablename__ = "report_shares"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_report_shares_token_hash"),
        CheckConstraint("view_count >= 0", name="view_count"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = _owner()
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    report_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("reports.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    view_count: Mapped[int] = mapped_column(Integer, server_default="0")
    last_viewed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = _created_at()


class Result(Base):
    """Фактические просмотры после публикации (вводит пользователь)."""

    __tablename__ = "results"
    __table_args__ = (
        CheckConstraint("views_48h IS NULL OR views_48h >= 0", name="views_48h"),
        CheckConstraint("views_7d IS NULL OR views_7d >= 0", name="views_7d"),
        CheckConstraint(
            "platform IN ('tiktok', 'youtube_shorts', 'instagram_reels')", name="platform"
        ),
        UniqueConstraint("video_id", "platform", name="uq_results_video_id_platform"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    video_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("videos.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = _owner()
    report_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("reports.id", ondelete="SET NULL")
    )
    platform: Mapped[str] = mapped_column(Text)
    published_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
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


PAYMENT_STATUSES = ("pending", "approved", "rejected")


class Payment(Base):
    """Оплата по QR (миграция 0008). user_id обнуляется при удалении аккаунта: сумма, дата,
    код и статус остаются для учёта."""

    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("amount > 0", name="amount"),
        CheckConstraint("days > 0", name="days"),
        CheckConstraint("reviews > 0", name="reviews"),
        CheckConstraint("status IN ('pending', 'approved', 'rejected')", name="status"),
        CheckConstraint("provider IN ('manual_qr', 'script')", name="provider"),
        CheckConstraint("(status = 'pending') = (decided_at IS NULL)", name="decided"),
        UniqueConstraint("payment_code", name="uq_payments_payment_code"),
        Index(
            "uq_payments_one_pending",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
            sqlite_where=text("status = 'pending'"),
        ),
        Index("ix_payments_user_id_created_at", "user_id", "created_at"),
        Index("ix_payments_status_created_at", "status", "created_at"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey(_USER_FK, ondelete="SET NULL")
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(Text, server_default="KGS")
    plan: Mapped[str] = mapped_column(Text)
    days: Mapped[int] = mapped_column(Integer)
    reviews: Mapped[int] = mapped_column(Integer)
    payment_code: Mapped[str] = mapped_column(Text)
    receipt_path: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    provider: Mapped[str] = mapped_column(Text, server_default="manual_qr")
    telegram_message_id: Mapped[int | None] = mapped_column(BigInteger)
    decided_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = _created_at()
    updated_at: Mapped[dt.datetime] = _updated_at()


class AccessPeriod(Base):
    """Оплаченный доступ на срок с лимитом проверок (миграция 0008)."""

    __tablename__ = "access_periods"
    __table_args__ = (
        CheckConstraint("ends_at > starts_at", name="dates"),
        CheckConstraint("reviews_limit > 0", name="limit"),
        CheckConstraint("reviews_used >= 0 AND reviews_used <= reviews_limit", name="used"),
        CheckConstraint("granted_by IN ('telegram', 'script')", name="granted_by"),
        Index(
            "uq_access_periods_payment_id",
            "payment_id",
            unique=True,
            postgresql_where=text("payment_id IS NOT NULL"),
            sqlite_where=text("payment_id IS NOT NULL"),
        ),
        Index("ix_access_periods_user_id_ends_at", "user_id", "ends_at"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(_USER_FK, ondelete="CASCADE"))
    plan: Mapped[str] = mapped_column(Text)
    starts_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    reviews_limit: Mapped[int] = mapped_column(Integer)
    reviews_used: Mapped[int] = mapped_column(Integer, server_default="0")
    payment_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("payments.id", ondelete="SET NULL")
    )
    granted_by: Mapped[str] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = _created_at()


BRAND_NICHES = (
    "games",
    "education",
    "beauty",
    "business",
    "humor",
    "travel",
    "food",
    "sport",
    "lifestyle",
    "expert",
    "other",
)
BRAND_TONES = ("friendly", "provocative", "calm_expert", "energetic", "humorous", "other")
BRAND_GOALS = ("followers", "sales", "reach", "other")
POST_PLATFORMS = ("tiktok", "instagram_reels", "youtube_shorts")
POST_STATUSES = ("planned", "published")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


class BrandProfile(Base):
    """Профиль канала («Бренд»): одна строка на пользователя (миграция 0010)."""

    __tablename__ = "brand_profiles"
    __table_args__ = (
        CheckConstraint(f"niche IS NULL OR niche IN ({_in(BRAND_NICHES)})", name="niche"),
        CheckConstraint(f"tone IS NULL OR tone IN ({_in(BRAND_TONES)})", name="tone"),
        CheckConstraint(f"goal IS NULL OR goal IN ({_in(BRAND_GOALS)})", name="goal"),
        CheckConstraint("length(niche_details) <= 200", name="niche_details"),
        CheckConstraint("length(audience) <= 400", name="audience"),
        CheckConstraint("length(tone_details) <= 200", name="tone_details"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey(_USER_FK, ondelete="CASCADE"), primary_key=True
    )
    niche: Mapped[str | None] = mapped_column(Text)
    niche_details: Mapped[str] = mapped_column(Text, server_default="", default="")
    audience: Mapped[str] = mapped_column(Text, server_default="", default="")
    tone: Mapped[str | None] = mapped_column(Text)
    tone_details: Mapped[str] = mapped_column(Text, server_default="", default="")
    goal: Mapped[str | None] = mapped_column(Text)
    platforms: Mapped[list[str]] = mapped_column(JsonType, default=list)
    created_at: Mapped[dt.datetime] = _created_at()
    updated_at: Mapped[dt.datetime] = _updated_at()


class ScheduledPost(Base):
    """Пункт контент-плана: публикация проекта или слот под идею на дату (миграция 0010)."""

    __tablename__ = "scheduled_posts"
    __table_args__ = (
        CheckConstraint(f"platform IN ({_in(POST_PLATFORMS)})", name="platform"),
        CheckConstraint(f"status IN ({_in(POST_STATUSES)})", name="status"),
        CheckConstraint("length(title) <= 120", name="title"),
        CheckConstraint("length(note) <= 500", name="note"),
        CheckConstraint("project_id IS NOT NULL OR length(trim(title)) > 0", name="subject"),
        Index("ix_scheduled_posts_user_id_planned_date", "user_id", "planned_date"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(_USER_FK, ondelete="CASCADE"))
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(Text, server_default="", default="")
    note: Mapped[str] = mapped_column(Text, server_default="", default="")
    platform: Mapped[str] = mapped_column(Text)
    planned_date: Mapped[dt.date] = mapped_column(Date)
    planned_time: Mapped[dt.time | None] = mapped_column(Time)
    status: Mapped[str] = mapped_column(Text, server_default="planned", default="planned")
    created_at: Mapped[dt.datetime] = _created_at()
    updated_at: Mapped[dt.datetime] = _updated_at()
