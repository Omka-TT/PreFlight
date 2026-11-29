"""Загрузка видео и регистрация проекта.

Путь к файлу в хранилище формируется только здесь, из user_id проверенного токена:
клиент передаёт лишь upload_id, поэтому сослаться на чужой файл невозможно.
"""

import datetime as dt
import logging
import math
import uuid
from pathlib import PurePosixPath
from urllib.parse import parse_qs, urlparse

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import ServiceError
from app.core.plans import BYTES_IN_MB, PlansConfig, UploadLimits, UploadMode
from app.core.security import AuthenticatedUser
from app.db.models import Project, Video
from app.schemas.project import CreateProjectRequest, UploadSource, YoutubeSource
from app.schemas.upload import SignUploadRequest, SignUploadResponse
from app.services import entitlements
from app.services import jobs as jobs_service
from app.services import projects as projects_service
from app.services.covers import delete_covers
from app.services.jobs import utc_now
from app.services.storage import CoverStorage, Storage, StorageError, StoredObject

logger = logging.getLogger(__name__)

ALLOWED_EXTENSIONS = frozenset({".mp4", ".mov"})
YOUTUBE_HOSTS = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com"})
YOUTUBE_SHORT_HOST = "youtu.be"
YOUTUBE_PATH_PREFIXES = ("/shorts/", "/live/", "/embed/")
DEFAULT_TITLE = "Без названия"
MAX_TITLE_LENGTH = 200

STATUS_UPLOADED = "uploaded"
STATUS_PENDING_DOWNLOAD = "pending_download"


def storage_path_for(user_id: uuid.UUID, upload_id: uuid.UUID) -> str:
    return f"{user_id}/{upload_id}/source"


def too_large_message(size_bytes: int, max_mb: int) -> str:
    size_mb = math.ceil(size_bytes / BYTES_IN_MB)
    return f"Файл слишком большой: {size_mb} МБ. Максимальный размер файла — {max_mb} МБ"


def normalize_youtube_url(url: str) -> str | None:
    """Возвращает ссылку, если это видео YouTube, иначе None."""
    candidate = url.strip()
    parsed = urlparse(candidate)
    if parsed.scheme not in {"http", "https"}:
        return None
    host = (parsed.hostname or "").lower()
    if host == YOUTUBE_SHORT_HOST:
        return candidate if len(parsed.path) > 1 else None
    if host not in YOUTUBE_HOSTS:
        return None
    if parsed.path == "/watch":
        return candidate if parse_qs(parsed.query).get("v") else None
    if any(
        parsed.path.startswith(prefix) and len(parsed.path) > len(prefix)
        for prefix in YOUTUBE_PATH_PREFIXES
    ):
        return candidate
    return None


def _check_file_type(filename: str, content_type: str, limits: UploadLimits) -> None:
    extension = PurePosixPath(filename.replace("\\", "/")).suffix.lower()
    if content_type not in limits.allowed_content_types or extension not in ALLOWED_EXTENSIONS:
        raise ServiceError(415, "Поддерживаются только видео в форматах MP4 и MOV")


def sign_upload(
    db: Session,
    storage: Storage,
    plans: PlansConfig,
    user: AuthenticatedUser,
    request: SignUploadRequest,
) -> SignUploadResponse:
    limits = plans.upload
    _check_file_type(request.filename, request.content_type, limits)
    max_mb = limits.max_file_mb(request.mode)
    if request.size_bytes > limits.max_file_bytes(request.mode):
        raise ServiceError(413, too_large_message(request.size_bytes, max_mb))
    entitlements.require_available(db, user.id, user.email, plans, utc_now())

    upload_id = uuid.uuid4()
    upload_url = storage.create_signed_upload_url(storage_path_for(user.id, upload_id))
    return SignUploadResponse(
        upload_id=upload_id,
        upload_url=upload_url,
        max_size_bytes=limits.max_file_bytes(request.mode),
    )


def create_project(
    db: Session,
    storage: Storage,
    plans: PlansConfig,
    user: AuthenticatedUser,
    request: CreateProjectRequest,
) -> Project:
    entitlements.require_available(db, user.id, user.email, plans, utc_now())
    if isinstance(request.source, UploadSource):
        return _create_from_upload(db, storage, plans.upload, user, request, request.source)
    return _create_from_youtube(db, user, request, request.source)


def verified_upload(
    db: Session,
    storage: Storage,
    limits: UploadLimits,
    user: AuthenticatedUser,
    mode: UploadMode,
    upload_id: uuid.UUID,
) -> tuple[str, StoredObject]:
    """Файл, загруженный по подписанной ссылке: путь из user_id токена, размер и тип — по факту."""
    path = storage_path_for(user.id, upload_id)

    already_registered = db.scalar(select(Video.id).where(Video.storage_path == path))
    if already_registered is not None:
        raise ServiceError(409, "Этот файл уже добавлен в проект")

    # Размеру и типу, которые назвал клиент, не доверяем: проверяем сам файл.
    stored = storage.get_object_info(path)
    if stored is None:
        raise ServiceError(409, "Файл не найден в хранилище. Загрузи его ещё раз")

    max_mb = limits.max_file_mb(mode)
    if stored.size_bytes > limits.max_file_bytes(mode):
        _delete_quietly(storage, path)
        raise ServiceError(413, too_large_message(stored.size_bytes, max_mb))
    if stored.content_type is not None and stored.content_type not in limits.allowed_content_types:
        _delete_quietly(storage, path)
        raise ServiceError(415, "Поддерживаются только видео в форматах MP4 и MOV")
    return path, stored


def _create_from_upload(
    db: Session,
    storage: Storage,
    limits: UploadLimits,
    user: AuthenticatedUser,
    request: CreateProjectRequest,
    source: UploadSource,
) -> Project:
    path, stored = verified_upload(db, storage, limits, user, request.mode, source.upload_id)

    project = Project(
        user_id=user.id,
        mode=request.mode,
        source_type="upload",
        title=_title(request.title, PurePosixPath(source.filename.replace("\\", "/")).stem),
        status=STATUS_UPLOADED,
        options=request.options.model_dump(exclude_none=True),
    )
    db.add(project)
    try:
        db.flush()
        db.add(
            Video(
                project_id=project.id,
                user_id=user.id,
                storage_path=path,
                original_filename=source.filename,
                size_bytes=stored.size_bytes,
                content_type=stored.content_type,
                status=STATUS_UPLOADED,
            )
        )
        db.commit()
    except IntegrityError as exc:
        # Параллельный запрос зарегистрировал тот же файл (уникальность storage_path).
        db.rollback()
        raise ServiceError(409, "Этот файл уже добавлен в проект") from exc
    db.refresh(project)
    return project


def _create_from_youtube(
    db: Session,
    user: AuthenticatedUser,
    request: CreateProjectRequest,
    source: YoutubeSource,
) -> Project:
    if request.mode != "clipping":
        raise ServiceError(422, "По ссылке доступна только нарезка длинного видео")
    if not source.rights_confirmed:
        raise ServiceError(422, "Подтверди, что у тебя есть права на это видео")
    url = normalize_youtube_url(source.url)
    if url is None:
        raise ServiceError(422, "Вставь ссылку на видео YouTube")

    project = Project(
        user_id=user.id,
        mode=request.mode,
        source_type="youtube",
        source_url=url,
        title=_title(request.title, ""),
        status=STATUS_PENDING_DOWNLOAD,
        options=request.options.model_dump(exclude_none=True),
        rights_confirmed_at=dt.datetime.now(dt.UTC),
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


def delete_project(
    db: Session,
    storage: Storage,
    user_id: uuid.UUID,
    project_id: uuid.UUID,
    covers: CoverStorage | None = None,
) -> bool:
    """Мягко удаляет проект владельца и стирает его файлы и обложки всех версий.

    False, если проекта нет.
    """
    project = projects_service.get_project(db, user_id, project_id)
    if project is None:
        return False

    now = dt.datetime.now(dt.UTC)
    videos = db.scalars(
        select(Video).where(Video.project_id == project.id, Video.user_id == user_id)
    ).all()
    for video in videos:
        if video.storage_path is not None and _delete_quietly(storage, video.storage_path):
            video.storage_path = None
        # Если хранилище не ответило, путь остаётся в строке: файл доудалит плановая очистка.
        video.deleted_at = now
    cover_paths = [video.cover_path for video in videos if video.cover_path is not None]
    # Все обложки проекта — одним запросом. Если хранилище не ответило, пути остаются в
    # строках: обложки доудалит плановая очистка.
    if covers is not None and cover_paths and delete_covers(covers, cover_paths):
        for video in videos:
            video.cover_path = None
    project.deleted_at = now
    # Воркер не возьмёт отменённую задачу, а взятую бросит, увидев удалённый проект.
    jobs_service.cancel_active_jobs(db, project.id)
    db.commit()
    return True


def _title(requested: str | None, fallback: str) -> str:
    title = (requested or "").strip() or fallback.strip() or DEFAULT_TITLE
    return title[:MAX_TITLE_LENGTH]


def _delete_quietly(storage: Storage, path: str) -> bool:
    try:
        storage.delete_object(path)
    except StorageError:
        logger.warning("Не удалось удалить файл из хранилища", extra={"path": path})
        return False
    return True
