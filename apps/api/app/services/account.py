"""«Удалить все мои данные» и удаление аккаунта (решение владельца 26-27.11.2026).

Удаляются: видео и обложки в хранилище, проекты с версиями, отчётами, словами речи, задачами,
ссылками и результатами, чаты и запуски тренера, карточки, заметки, «Хочу, сообщите», журнал
`usage_events` и подсказки о тарифе. Остаются: `free_allowances` (хеш почты без привязки к
аккаунту — иначе удаление давало бы новые бесплатные проверки), счётчик минут месяца
(`usage_counters`, иначе удаление обнуляло бы лимит) и профиль (тариф, согласие). Записи об
оплатах будут храниться без привязки к аккаунту (дни 4-5).

Порядок: сначала файлы одним запросом на бакет, потом строки одной транзакцией. Хранилище не
ответило — не удаляется ничего: повтор безопасен.
"""

import logging
import uuid
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

import httpx
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.core.config import ConfigurationError, get_settings
from app.db.models import (
    AgentAction,
    AgentRun,
    BrandProfile,
    ChatMessage,
    FeatureInterest,
    Job,
    Profile,
    Project,
    Report,
    ReportShare,
    Result,
    ScheduledPost,
    Transcript,
    UpsellEvent,
    UsageEvent,
    UserNote,
    Video,
)
from app.services.billing import delete_receipts
from app.services.storage import CoverStorage, Storage, StorageError

logger = logging.getLogger(__name__)


class DataDeletionFailed(Exception):
    """Хранилище или служба входа не ответили: данные не тронуты (или аккаунт не удалён)."""


class AuthAdmin(Protocol):
    def delete_user(self, user_id: uuid.UUID) -> None:
        """Удаляет пользователя Supabase Auth; строки с ON DELETE CASCADE уходят вместе с ним."""
        ...


class SupabaseAuthAdmin:
    """Admin API Supabase Auth с ключом service role (только бэкенд)."""

    def __init__(self, auth_url: str, service_key: str, client: httpx.Client | None = None):
        self._url = auth_url.rstrip("/")
        self._client = client or httpx.Client(timeout=15.0)
        self._headers = {"apikey": service_key, "Authorization": f"Bearer {service_key}"}

    def delete_user(self, user_id: uuid.UUID) -> None:
        try:
            response = self._client.delete(
                f"{self._url}/admin/users/{user_id}", headers=self._headers
            )
        except httpx.TransportError as exc:
            raise DataDeletionFailed("Служба входа недоступна") from exc
        # 404 — пользователя уже нет: результат тот же.
        if response.status_code not in (httpx.codes.OK, httpx.codes.NO_CONTENT, 404):
            logger.error("Удаление аккаунта отклонено", extra={"status": response.status_code})
            raise DataDeletionFailed(f"Служба входа ответила кодом {response.status_code}")


@dataclass(frozen=True)
class DeletionSummary:
    projects: int
    files: int


def delete_all_data(
    db: Session,
    storage: Storage,
    covers: CoverStorage,
    user_id: uuid.UUID,
    receipts: CoverStorage | None = None,
) -> DeletionSummary:
    videos = db.execute(
        select(Video.storage_path, Video.cover_path).where(Video.user_id == user_id)
    ).all()
    sources = [path for path, _cover in videos if path]
    cover_paths = [cover for _path, cover in videos if cover]
    projects = db.scalar(select(func.count()).where(Project.user_id == user_id)) or 0
    # Соединение на время запросов к хранилищу не держим.
    db.commit()
    try:
        for path in sources:
            storage.delete_object(path)
        if cover_paths:
            covers.delete_objects(cover_paths)
        # Чеки об оплате: файлы удаляются, сами записи об оплатах остаются (учёт).
        receipt_count = delete_receipts(db, receipts, user_id) if receipts is not None else 0
    except StorageError as exc:
        logger.warning("Удаление данных: хранилище не ответило", extra={"files": len(sources)})
        raise DataDeletionFailed("Хранилище не ответило") from exc

    # Явно по user_id, от зависимых к главным: не полагаемся на каскады внешних ключей.
    for model in (
        ScheduledPost,
        BrandProfile,
        ChatMessage,
        AgentAction,
        AgentRun,
        UserNote,
        FeatureInterest,
        UsageEvent,
        UpsellEvent,
        ReportShare,
        Result,
        Report,
        Transcript,
        Job,
        Video,
        Project,
    ):
        db.execute(delete(model).where(model.user_id == user_id))
    # Профиль остаётся (тариф и согласие), имя — личные данные: стирается.
    db.execute(update(Profile).where(Profile.id == user_id).values(display_name=None))
    db.commit()
    logger.info(
        "Данные пользователя удалены",
        extra={"projects": projects, "files": len(sources) + len(cover_paths)},
    )
    return DeletionSummary(projects=projects, files=len(sources) + len(cover_paths) + receipt_count)


@lru_cache
def get_auth_admin() -> AuthAdmin:
    settings = get_settings()
    key = settings.supabase_service_role_key
    if key is None:
        raise ConfigurationError("Не задана переменная SUPABASE_SERVICE_ROLE_KEY")
    return SupabaseAuthAdmin(settings.supabase_issuer, key.get_secret_value())
