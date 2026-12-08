"""Плановая очистка хранилища (воркер запускает её каждые cleanup_interval_sec).

1. Исходники, срок хранения которых истёк (48 часов после проверки).
2. Файлы и обложки удалённых проектов, которые не удалось стереть сразу (хранилище не
   ответило).
3. «Сироты»: файл загружен по подписанной ссылке, но проект так и не создан.

Удаление идёт только через Storage API. Строки storage.objects напрямую не меняются.
"""

import datetime as dt
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from app.core.processing_config import RetentionConfig
from app.db.models import ACTIVE_JOB_STATUSES, Job, Video
from app.services.covers import delete_covers
from app.services.storage import CoverStorage, Storage, StorageError

logger = logging.getLogger(__name__)

BATCH_SIZE = 100
# Путь, который формирует services/uploads.storage_path_for: {user_id}/{upload_id}/source.
_UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
UPLOAD_PATH_RE = re.compile(rf"^{_UUID}/{_UUID}/source$")


class OrphanFinder(Protocol):
    def find(self, older_than: dt.datetime, limit: int) -> list[str]:
        """Пути файлов в бакете без строки в videos, загруженных раньше older_than."""
        ...


class PostgresOrphanFinder:
    """Читает storage.objects (только SELECT). Бэкенд подключён ролью с доступом к схеме."""

    def __init__(self, db: Session, bucket: str) -> None:
        self._db = db
        self._bucket = bucket

    def find(self, older_than: dt.datetime, limit: int) -> list[str]:
        rows: list[object] = list(
            self._db.execute(
                text(
                    """
                SELECT o.name FROM storage.objects AS o
                WHERE o.bucket_id = :bucket
                  AND o.created_at < :older_than
                  AND NOT EXISTS (
                      SELECT 1 FROM public.videos AS v WHERE v.storage_path = o.name
                  )
                ORDER BY o.created_at
                LIMIT :limit
                """
                ),
                {"bucket": self._bucket, "older_than": older_than, "limit": limit},
            ).scalars()
        )
        return [str(name) for name in rows]


@dataclass
class CleanupResult:
    expired_sources: int = 0
    deleted_projects: int = 0
    orphans: int = 0
    covers: int = 0
    failures: int = 0


def run_cleanup(
    db: Session,
    storage: Storage,
    retention: RetentionConfig,
    *,
    orphan_finder: OrphanFinder | None,
    now: Callable[[], dt.datetime],
    covers: CoverStorage | None = None,
) -> CleanupResult:
    result = CleanupResult()
    moment = now()
    _delete_video_sources(db, storage, moment, result)
    if covers is not None:
        _delete_deleted_covers(db, covers, result)
    if orphan_finder is not None:
        cutoff = moment - dt.timedelta(hours=retention.orphan_upload_hours)
        _delete_orphans(db, storage, orphan_finder, cutoff, result)
    if (
        result.expired_sources
        or result.deleted_projects
        or result.orphans
        or result.covers
        or result.failures
    ):
        logger.info(
            "Очистка хранилища",
            extra={
                "expired_sources": result.expired_sources,
                "deleted_projects": result.deleted_projects,
                "orphans": result.orphans,
                "covers": result.covers,
                "failures": result.failures,
            },
        )
    return result


def _delete_video_sources(
    db: Session, storage: Storage, moment: dt.datetime, result: CleanupResult
) -> None:
    busy = select(Job.video_id).where(
        Job.status.in_(ACTIVE_JOB_STATUSES), Job.video_id.is_not(None)
    )
    videos = db.scalars(
        select(Video)
        .where(
            Video.storage_path.is_not(None),
            or_(Video.deleted_at.is_not(None), Video.source_delete_after <= moment),
            Video.id.not_in(busy),
        )
        .limit(BATCH_SIZE)
    ).all()
    for video in videos:
        path = video.storage_path
        if path is None:
            continue
        try:
            storage.delete_object(path)
        except StorageError:
            result.failures += 1
            continue
        video.storage_path = None
        if video.deleted_at is not None:
            result.deleted_projects += 1
        else:
            video.source_deleted_at = moment
            result.expired_sources += 1
        db.commit()


def _delete_deleted_covers(db: Session, covers: CoverStorage, result: CleanupResult) -> None:
    """Обложки удалённых проектов, которые не удалось стереть при удалении."""
    videos = db.scalars(
        select(Video)
        .where(Video.deleted_at.is_not(None), Video.cover_path.is_not(None))
        .limit(BATCH_SIZE)
    ).all()
    paths = [video.cover_path for video in videos if video.cover_path is not None]
    if not paths:
        return
    if not delete_covers(covers, paths):
        result.failures += 1
        return
    for video in videos:
        video.cover_path = None
    result.covers += len(paths)
    db.commit()


def _delete_orphans(
    db: Session,
    storage: Storage,
    finder: OrphanFinder,
    cutoff: dt.datetime,
    result: CleanupResult,
) -> None:
    # Чужие для приложения пути не трогаем: их мог положить кто-то вручную.
    candidates = [path for path in finder.find(cutoff, BATCH_SIZE) if UPLOAD_PATH_RE.match(path)]
    # Какие из них зарегистрированы — одним запросом на пачку (было по запросу на файл,
    # около 0,4 с каждый до далёкой базы; аудит 01.12.2026).
    registered_paths = (
        set(db.scalars(select(Video.storage_path).where(Video.storage_path.in_(candidates))))
        if candidates
        else set()
    )
    for path in candidates:
        if path in registered_paths:
            continue
        try:
            storage.delete_object(path)
        except StorageError:
            result.failures += 1
            continue
        result.orphans += 1
