"""Очередь задач в таблице jobs: постановка, захват воркером, отметки, зависшие задачи.

Запросы от пользователя фильтруются по user_id из токена. Воркер работает с задачей
по её id и пишет строки от имени job.user_id: чужие данные ему не передаются.
"""

import datetime as dt
import logging
import uuid
from collections.abc import Callable
from typing import Any, cast, get_args

from sqlalchemy import ColumnElement, Engine, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value

from app.core.errors import ServiceError
from app.core.locale import Locale
from app.core.plans import PlansConfig, get_plans
from app.core.processing_config import WorkerConfig, get_processing_config
from app.core.scoring_config import get_scoring_config
from app.core.security import AuthenticatedUser
from app.db.models import ACTIVE_JOB_STATUSES, Job, Profile, Project, Report, Video
from app.schemas.processing import (
    JobFailReason,
    JobOut,
    JobStatus,
    JobStep,
    ProjectStatusOut,
    RecheckEstimate,
)
from app.services import brand as brand_service
from app.services import entitlements
from app.services import eta as eta_service
from app.services import projects as projects_service
from app.services.ai_prompts import rubric_version
from app.services.review_cache import has_cached_report, project_language

logger = logging.getLogger(__name__)

KIND_REVIEW = "review"

# Прогресс на экране обработки по шагам. Шаги ИИ самые долгие, поэтому до них ближе к началу.
STEP_PROGRESS: dict[JobStep, int] = {
    "queued": 0,
    "download": 5,
    "probe": 10,
    "analyze": 15,
    "transcribe": 35,
    "ai_review": 50,
    "report": 90,
    "done": 100,
}

PROJECT_QUEUED = "queued"
PROJECT_PROCESSING = "processing"
PROJECT_READY = "ready"
PROJECT_FAILED = "failed"

# Сообщения задачи для пользователя.
STALE_FAILED_MESSAGE = (
    "Обработка прервалась несколько раз подряд. Нажми «Проверить», чтобы попробовать снова"
)

Clock = Callable[[], dt.datetime]


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def get_clock() -> Clock:
    """Часы для эндпоинтов (подменяются в тестах)."""
    return utc_now


def _aware(value: dt.datetime | None) -> dt.datetime | None:
    """SQLite в тестах возвращает время без пояса; в PostgreSQL оно всегда с поясом."""
    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=dt.UTC)


def current_video(db: Session, user_id: uuid.UUID, project_id: uuid.UUID) -> Video | None:
    """Последняя версия ролика в проекте (на этапе 7 версий станет больше одной)."""
    return db.scalar(
        select(Video)
        .where(
            Video.project_id == project_id,
            Video.user_id == user_id,
            Video.deleted_at.is_(None),
        )
        .order_by(Video.version_number.desc(), Video.created_at.desc())
        .limit(1)
    )


def active_job(db: Session, video_id: uuid.UUID) -> Job | None:
    return db.scalar(
        select(Job).where(Job.video_id == video_id, Job.status.in_(ACTIVE_JOB_STATUSES)).limit(1)
    )


def latest_job(db: Session, user_id: uuid.UUID, video_id: uuid.UUID) -> Job | None:
    return db.scalar(
        select(Job)
        .where(Job.video_id == video_id, Job.user_id == user_id)
        .order_by(Job.created_at.desc())
        .limit(1)
    )


def latest_report(db: Session, user_id: uuid.UUID, video_id: uuid.UUID) -> Report | None:
    return db.scalar(
        select(Report)
        .where(Report.video_id == video_id, Report.user_id == user_id)
        .order_by(Report.created_at.desc())
        .limit(1)
    )


def _require_review_project(db: Session, user_id: uuid.UUID, project_id: uuid.UUID) -> Project:
    project = projects_service.get_project(db, user_id, project_id)
    if project is None:
        raise ServiceError(404, "Проект не найден")
    if project.mode != "review":
        raise ServiceError(409, "Нарезка длинных видео появится в следующих обновлениях")
    return project


def enqueue_review(
    db: Session,
    user: AuthenticatedUser,
    plans: PlansConfig,
    project_id: uuid.UUID,
    *,
    now: Clock = utc_now,
    report_language: Locale = "ru",
) -> Job:
    """Ставит проверку в очередь (кнопка «Проверить»). Повторное нажатие — та же задача.
    report_language — язык разбора (язык пользователя, этап 3)."""
    project = _require_review_project(db, user.id, project_id)
    video = current_video(db, user.id, project.id)
    if video is None or video.storage_path is None:
        if video is not None and video.source_deleted_at is not None:
            raise ServiceError(
                410,
                "Исходник удалён: видео хранится 48 часов после проверки. "
                "Загрузи ролик заново, чтобы проверить ещё раз",
            )
        raise ServiceError(409, "В проекте нет загруженного видео")

    existing = active_job(db, video.id)
    if existing is not None:
        return existing

    # Лимит и постановка — одна транзакция под блокировкой строки профиля.
    ent = entitlements.require_available(db, user.id, user.email, plans, now(), lock=True)

    options: dict[str, Any] = project.options or {}
    language = options.get("language")
    job = Job(
        project_id=project.id,
        user_id=user.id,
        video_id=video.id,
        kind=KIND_REVIEW,
        step="queued",
        status="queued",
        progress=0,
        attempt=0,
        payload={
            "language": None if language in (None, "auto") else language,
            # Ключ бесплатных проверок (хеш почты, без самой почты) для воркера.
            "free_key": entitlements.dump_key(entitlements.FreeKey.of(user.email)),
            "report_language": report_language,
            # Снимок профиля канала: разбор учитывает профиль на момент нажатия.
            "channel": brand_service.brand_context(brand_service.get_brand(db, user.id)),
            # Приоритет очереди по тарифу на момент нажатия: Pro 2, Creator 1, бесплатно 0.
            "priority": entitlements.queue_priority(ent),
        },
        created_at=now(),
    )
    db.add(job)
    project.status = PROJECT_QUEUED
    try:
        db.commit()
    except IntegrityError:
        # Параллельное нажатие успело поставить задачу (уникальный индекс uq_jobs_active_video).
        db.rollback()
        raced = active_job(db, video.id)
        if raced is None:
            raise
        return raced
    db.refresh(job)
    logger.info("Проверка поставлена в очередь", extra={"job_id": str(job.id)})
    return job


def queue_priority_column() -> ColumnElement[int]:
    """payload.priority как число; у старых задач без поля — 0."""
    value = Job.payload["priority"].as_integer()
    return func.coalesce(value, 0)


def claim_next(db: Session, *, now: Clock = utc_now) -> Job | None:
    """Берёт задачу из очереди: сначала по приоритету тарифа (payload.priority: Pro 2,
    Creator 1, бесплатно 0), затем самую старую. SKIP LOCKED: два воркера не возьмут одну."""
    job = db.scalar(
        select(Job)
        .where(Job.status == "queued")
        .order_by(queue_priority_column().desc(), Job.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if job is None:
        db.rollback()
        return None
    moment = now()
    job.status = "running"
    job.attempt = job.attempt + 1
    job.step = "download"
    job.progress = STEP_PROGRESS["download"]
    job.error = None
    job.started_at = moment
    job.heartbeat_at = moment
    project = db.get(Project, job.project_id)
    if project is not None:
        project.status = PROJECT_PROCESSING
    db.commit()
    db.refresh(job)
    return job


def _engine_of(db: Session) -> Engine:
    bind = db.get_bind()
    return bind if isinstance(bind, Engine) else bind.engine


def mark_step(db: Session, job_id: uuid.UUID, step: JobStep, *, now: Clock = utc_now) -> None:
    """Шаг для экрана обработки — одним обращением к базе.

    Если у сессии нет открытой транзакции, UPDATE идёт в режиме autocommit, без BEGIN и
    COMMIT: база далеко (около 440 мс на обращение, замер 24.11.2026), и обычная
    транзакция стоила бы трёх обращений вместо одного.
    """
    statement = (
        update(Job)
        .where(Job.id == job_id, Job.status == "running")
        .values(step=step, progress=STEP_PROGRESS[step], heartbeat_at=now())
    )
    if db.in_transaction():
        db.execute(statement)
        db.commit()
        return
    with _engine_of(db).connect() as connection:
        connection.execution_options(isolation_level="AUTOCOMMIT").execute(statement)


def save_payload_value(db: Session, job_id: uuid.UUID, key: str, value: Any) -> None:
    """Одно поле payload задачи одним обращением (autocommit), не трогая сессию."""
    job = db.get(Job, job_id)
    if job is None:
        return
    payload = {**(job.payload or {}), key: value}
    statement = update(Job).where(Job.id == job_id).values(payload=payload)
    if db.in_transaction():
        db.execute(statement)
        db.commit()
    else:
        with _engine_of(db).connect() as connection:
            connection.execution_options(isolation_level="AUTOCOMMIT").execute(statement)
    # Значение уже в базе: в сессии оно не помечается изменённым (без второго UPDATE).
    set_committed_value(job, "payload", payload)


def heartbeat(db: Session, job_id: uuid.UUID, *, now: Clock = utc_now) -> None:
    db.execute(
        update(Job).where(Job.id == job_id, Job.status == "running").values(heartbeat_at=now())
    )
    db.commit()


def fail_job(
    db: Session,
    job: Job,
    message: str,
    *,
    retryable: bool,
    reason: JobFailReason | None = None,
    now: Clock = utc_now,
) -> None:
    """reason — известная причина для экрана («сервис анализа перегружен»)."""
    job.status = "failed"
    job.error = message
    job.finished_at = now()
    job.payload = {**(job.payload or {}), "retryable": retryable, "reason": reason}
    project = db.get(Project, job.project_id)
    if project is not None and project.deleted_at is None:
        project.status = PROJECT_FAILED
    db.commit()


def requeue(db: Session, job: Job, *, now: Clock = utc_now) -> None:
    """Возвращает задачу в очередь (сбой сервиса или остановка воркера)."""
    job.status = "queued"
    job.step = "queued"
    job.progress = 0
    job.heartbeat_at = None
    job.created_at = job.created_at or now()
    project = db.get(Project, job.project_id)
    if project is not None and project.deleted_at is None:
        project.status = PROJECT_QUEUED
    db.commit()


def recover_stale(db: Session, config: WorkerConfig, *, now: Clock = utc_now) -> int:
    """Задачи «в работе» без отметки дольше stale_after_sec: в очередь или в ошибку."""
    cutoff = now() - dt.timedelta(seconds=config.stale_after_sec)
    stale = db.scalars(select(Job).where(Job.status == "running", Job.heartbeat_at < cutoff)).all()
    for job in stale:
        if job.attempt < config.max_attempts:
            logger.warning("Зависшая задача возвращена в очередь", extra={"job_id": str(job.id)})
            requeue(db, job, now=now)
        else:
            logger.warning("Зависшая задача остановлена", extra={"job_id": str(job.id)})
            fail_job(db, job, STALE_FAILED_MESSAGE, retryable=True, now=now)
    return len(stale)


def cancel_active_jobs(db: Session, project_id: uuid.UUID, *, now: Clock = utc_now) -> None:
    """При удалении проекта: задачи в очереди отменяются, воркер их не возьмёт."""
    db.execute(
        update(Job)
        .where(Job.project_id == project_id, Job.status.in_(ACTIVE_JOB_STATUSES))
        .values(status="cancelled", finished_at=now())
    )


_STATUSES: tuple[JobStatus, ...] = ("queued", "running", "succeeded", "failed", "cancelled")


def _known_status(value: str) -> JobStatus:
    for status in _STATUSES:
        if status == value:
            return status
    return "failed"


def _known_step(value: str) -> JobStep:
    for step in STEP_PROGRESS:
        if step == value:
            return step
    return "queued"


def job_out(job: Job, *, eta_sec: int | None = None) -> JobOut:
    payload = job.payload or {}
    return JobOut(
        eta_sec=eta_sec,
        reason=_fail_reason(payload.get("reason")),
        id=job.id,
        status=_known_status(job.status),
        step=_known_step(job.step),
        progress=job.progress,
        error=job.error,
        retryable=bool(payload.get("retryable", job.status == "failed")),
        attempt=job.attempt,
        created_at=_aware(job.created_at) or utc_now(),
        finished_at=_aware(job.finished_at),
    )


def _channel_hash(db: Session, user_id: uuid.UUID) -> str | None:
    """Отпечаток текущего профиля канала: подсказка «бесплатно» совпадает с кешем воркера."""
    return brand_service.context_hash(
        brand_service.brand_context(brand_service.get_brand(db, user_id))
    )


def recheck_estimate(
    db: Session,
    user_id: uuid.UUID,
    project: Project,
    video: Video,
    plans: PlansConfig,
    *,
    now: Clock = utc_now,
    report_language: Locale = "ru",
) -> RecheckEstimate | None:
    """Повтор того же файла бесплатен, если для него есть отчёт текущей рубрики и формулы;
    иначе спишется одна проверка."""
    if video.content_sha256 is None:
        return None
    scoring_version = get_scoring_config().version
    free = has_cached_report(
        db,
        user_id,
        video.content_sha256,
        project_language(project.options),
        scoring_version,
        rubric_version(report_language),
        _channel_hash(db, user_id),
    )
    email = db.scalar(select(Profile.email).where(Profile.id == user_id))
    ent = entitlements.entitlement(db, user_id, email, plans, now())
    return RecheckEstimate(free=free, checks_left=ent.available)


def _eta(db: Session, job: Job, video: Video | None, now: Clock) -> int | None:
    if job.status not in ACTIVE_JOB_STATUSES:
        return None
    config = get_processing_config().eta
    measured = (job.payload or {}).get("video_sec")
    if isinstance(measured, int | float):
        video_sec: float | None = float(measured)
    elif video is not None and video.duration is not None:
        video_sec = float(video.duration)
    else:
        video_sec = None
    total = eta_service.estimate_total_sec(
        video_sec, eta_service.recent_samples(db, config), config
    )
    return eta_service.remaining_sec(job, total, now(), _aware(job.started_at))


def project_status(
    db: Session,
    user_id: uuid.UUID,
    project_id: uuid.UUID,
    plans: PlansConfig | None = None,
    *,
    now: Clock = utc_now,
    report_language: Locale = "ru",
) -> ProjectStatusOut:
    """Экран проекта. Пока задача в очереди или в работе — одно обращение к базе.

    Проект, последняя версия, её последняя задача и id отчёта читаются одним запросом и без
    самого отчёта (JSON отчёта статусу не нужен). Сведения о повторной проверке нужны только
    вне обработки.
    """
    latest_video = (
        select(Video.id)
        .where(
            Video.project_id == Project.id,
            Video.user_id == user_id,
            Video.deleted_at.is_(None),
        )
        .order_by(Video.version_number.desc(), Video.created_at.desc())
        .limit(1)
        .correlate(Project)
        .scalar_subquery()
    )
    last_job = (
        select(Job.id)
        .where(Job.video_id == Video.id, Job.user_id == user_id)
        .order_by(Job.created_at.desc())
        .limit(1)
        .correlate(Video)
        .scalar_subquery()
    )
    last_report = (
        select(Report.id)
        .where(Report.video_id == Video.id, Report.user_id == user_id)
        .order_by(Report.created_at.desc())
        .limit(1)
        .correlate(Video)
        .scalar_subquery()
    )
    row = db.execute(
        select(Project, Video, Job, last_report)
        .outerjoin(Video, Video.id == latest_video)
        .outerjoin(Job, Job.id == last_job)
        .where(Project.id == project_id, Project.user_id == user_id, Project.deleted_at.is_(None))
    ).one_or_none()
    if row is None:
        raise ServiceError(404, "Проект не найден")
    project: Project = row[0]
    video: Video | None = row[1]
    job: Job | None = row[2]
    report_id: uuid.UUID | None = row[3]
    source_available = video is not None and video.storage_path is not None
    job_is_active = job is not None and job.status in ACTIVE_JOB_STATUSES
    # Ошибка в самом файле (формат, длина, ориентация) повторится: нужен другой файл.
    blocked = job is not None and job.status == "failed" and not job_out(job).retryable
    return ProjectStatusOut(
        project_id=project.id,
        project_status=project.status,
        job=job_out(job, eta_sec=_eta(db, job, video, now)) if job is not None else None,
        report_id=report_id,
        can_start=(
            project.mode == "review" and source_available and not job_is_active and not blocked
        ),
        source_available=source_available,
        source_delete_after=_aware(video.source_delete_after) if video is not None else None,
        recheck=(
            recheck_estimate(
                db,
                user_id,
                project,
                video,
                plans or get_plans(),
                now=now,
                report_language=report_language,
            )
            if video is not None and report_id is not None and not job_is_active
            else None
        ),
        first_check_free=(
            video is not None
            and report_id is None
            and not job_is_active
            and video.declared_sha256 is not None
            and has_cached_report(
                db,
                user_id,
                video.declared_sha256,
                project_language(project.options),
                get_scoring_config().version,
                rubric_version(report_language),
                _channel_hash(db, user_id),
            )
        ),
        version_number=video.version_number if video is not None else None,
    )


def _fail_reason(value: object) -> JobFailReason | None:
    """Известные причины для экрана (JobFailReason); прочее — без причины, только текст."""
    for reason in get_args(JobFailReason):
        if value == reason:
            return cast(JobFailReason, reason)
    return None
