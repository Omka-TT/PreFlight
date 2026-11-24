"""Обработка задачи проверки воркером: скачать → кеш → минуты → проверка → сохранить.

Исходник скачивается во временный каталог и удаляется вместе с ним. Видео, аудио и
текст речи не пишутся в лог. Минуты списываются только после успешного отчёта и в той
же транзакции, что и отчёт: упавшая проверка минут не стоит.
"""

import datetime as dt
import hashlib
import logging
import tempfile
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path, PurePosixPath
from typing import Any

from sqlalchemy import exists, select, update
from sqlalchemy.orm import Session

from app.core.ai_config import AiConfig
from app.core.config import limits_disabled
from app.core.pipeline_config import PipelineConfig
from app.core.plans import PlansConfig
from app.core.processing_config import ProcessingConfig
from app.core.scoring_config import ScoringConfig
from app.db.models import (
    Job,
    Profile,
    Project,
    Report,
    Transcript,
    UsageCounter,
    UsageEvent,
    Video,
)
from app.schemas.processing import JobStep
from app.services import jobs as jobs_service
from app.services import usage as usage_service
from app.services.ai_prompts import RUBRIC_VERSION
from app.services.external import ExternalServiceError
from app.services.ffmpeg_tools import PipelineError
from app.services.profiles import (
    billed_minutes,
    current_period,
    get_minutes_used,
    minutes_limit,
)
from app.services.review import ReviewDeps, ReviewRun, run_review_full
from app.services.review_cache import find_cached_report
from app.services.storage import Storage, StorageError, StorageObjectMissing
from app.services.timings import Timings, measuring
from app.services.timings import current as current_timings
from app.services.timings import step as timed
from app.services.video_pipeline import VideoValidationError, probe_video

logger = logging.getLogger(__name__)

HASH_CHUNK_BYTES = 1024 * 1024
VIDEO_REVIEWED = "reviewed"
MINUTES_EXCEEDED = "minutes_exceeded"

MISSING_SOURCE_MESSAGE = "Исходник не найден в хранилище. Загрузи видео заново"
SERVICE_DOWN_MESSAGE = (
    "Сервис оценки сейчас недоступен. Нажми «Проверить» ещё раз через несколько минут"
)
PIPELINE_FAILED_MESSAGE = (
    "Не удалось обработать видео. Проверь, что файл открывается, или загрузи другой"
)
INTERNAL_ERROR_MESSAGE = "Что-то пошло не так при проверке. Нажми «Проверить» ещё раз"


@dataclass(frozen=True)
class ProcessingDeps:
    storage: Storage
    # Клиенты Groq и Gemini создаются один раз при запуске воркера.
    review_deps: ReviewDeps
    plans: PlansConfig
    pipeline_config: PipelineConfig
    ai_config: AiConfig
    scoring_config: ScoringConfig
    processing_config: ProcessingConfig
    now: Callable[[], dt.datetime] = jobs_service.utc_now


class _Retry(Exception):
    """Сбой, после которого задачу стоит взять ещё раз (если попытки остались)."""


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(HASH_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def _source_suffix(video: Video) -> str:
    suffix = PurePosixPath((video.original_filename or "").replace("\\", "/")).suffix.lower()
    if suffix in {".mp4", ".mov"}:
        return suffix
    return ".mov" if video.content_type == "video/quicktime" else ".mp4"


def process_job(db: Session, job: Job, deps: ProcessingDeps) -> None:
    """Выполняет взятую задачу до конца: успех, ошибка или возврат в очередь.

    KeyboardInterrupt (остановка воркера) возвращает задачу в очередь и пробрасывается.
    Время шагов этой попытки сохраняется в job.payload["timings"] при любом исходе.
    """
    timings = Timings()
    timings.meta["attempt"] = job.attempt
    try:
        with measuring(timings):
            _process(db, job, deps)
    except KeyboardInterrupt:
        db.rollback()
        jobs_service.requeue(db, job, now=deps.now)
        logger.warning("Воркер остановлен, задача возвращена в очередь")
        raise
    except VideoValidationError as exc:
        db.rollback()
        # Нехватка минут проходит с новым месяцем; ошибка в самом файле — нет.
        retryable = exc.code == MINUTES_EXCEEDED
        jobs_service.fail_job(db, job, exc.message, retryable=retryable, now=deps.now)
        logger.info("Видео не прошло проверку", extra={"job_id": str(job.id), "code": exc.code})
    except StorageObjectMissing:
        db.rollback()
        jobs_service.fail_job(db, job, MISSING_SOURCE_MESSAGE, retryable=False, now=deps.now)
    except _Retry as exc:
        db.rollback()
        _retry_or_fail(db, job, deps, str(exc))
    except PipelineError as exc:
        db.rollback()
        logger.error(
            "Сбой видео-пайплайна", extra={"job_id": str(job.id), "error": type(exc).__name__}
        )
        jobs_service.fail_job(db, job, PIPELINE_FAILED_MESSAGE, retryable=True, now=deps.now)
    except Exception:
        db.rollback()
        # Трассировка без содержимого видео и речи: в исключениях их нет.
        logger.exception("Непредвиденный сбой задачи", extra={"job_id": str(job.id)})
        jobs_service.fail_job(db, job, INTERNAL_ERROR_MESSAGE, retryable=True, now=deps.now)
    _save_timings(db, job, timings)


def _save_timings(db: Session, job: Job, timings: Timings) -> None:
    """Отдельная короткая транзакция: сбой записи замера не портит итог задачи."""
    try:
        if db.in_transaction():
            db.commit()
        jobs_service.save_payload_value(db, job.id, "timings", timings.as_dict())
    except Exception:
        db.rollback()
        logger.warning("Не удалось сохранить замер времени", extra={"job_id": str(job.id)})


def _retry_or_fail(db: Session, job: Job, deps: ProcessingDeps, message: str) -> None:
    if job.attempt < deps.processing_config.worker.max_attempts:
        logger.warning(
            "Сбой сервиса, задача вернётся в очередь",
            extra={"job_id": str(job.id), "attempt": job.attempt},
        )
        jobs_service.requeue(db, job, now=deps.now)
    else:
        jobs_service.fail_job(db, job, message, retryable=True, now=deps.now)


def _process(db: Session, job: Job, deps: ProcessingDeps) -> None:
    video = db.get(Video, job.video_id) if job.video_id is not None else None
    project = db.get(Project, job.project_id)
    if (
        video is None
        or project is None
        or video.user_id != job.user_id
        or project.user_id != job.user_id
        or project.deleted_at is not None
        or video.deleted_at is not None
    ):
        job.status = "cancelled"
        job.finished_at = deps.now()
        db.commit()
        logger.info("Задача отменена: проект удалён", extra={"job_id": str(job.id)})
        return
    if video.storage_path is None:
        raise StorageObjectMissing(MISSING_SOURCE_MESSAGE)

    language = (job.payload or {}).get("language")
    with tempfile.TemporaryDirectory(prefix="preflight-job-") as tmp:
        workdir = Path(tmp)
        source = workdir / f"source{_source_suffix(video)}"
        # Скачивание может идти минуту: соединение на это время не держим.
        db.commit()
        try:
            with timed("download"):
                deps.storage.download_to(
                    video.storage_path, source, deps.processing_config.download.max_bytes
                )
        except StorageObjectMissing:
            raise
        except StorageError as exc:
            raise _Retry(SERVICE_DOWN_MESSAGE) from exc

        with timed("hash"):
            sha = sha256_of(source)
        # Хеш, поиск в кеше, проба, проверка минут и шаг «probe» — одна транзакция:
        # каждое обращение к базе стоит около 0,4 с (замер 24.11.2026).
        video.content_sha256 = sha

        with timed("cache_lookup"):
            cached = find_cached_report(db, job.user_id, sha, language, deps.scoring_config.version)
        if cached is not None:
            timings = current_timings()
            if timings is not None:
                timings.meta["from_cache"] = True
            with timed("save"):
                _save_from_cache(db, job, video, project, cached, deps)
            return

        with timed("probe"):
            probe = probe_video(source, deps.pipeline_config)
        timings = current_timings()
        if timings is not None:
            timings.meta["video_sec"] = round(probe.duration_sec, 3)
        _check_minutes_left(db, job, probe.duration_sec, deps)
        job.step = "probe"
        job.progress = jobs_service.STEP_PROGRESS["probe"]
        job.heartbeat_at = deps.now()
        # Длина ролика для оценки оставшегося времени на экране обработки.
        job.payload = {**(job.payload or {}), "video_sec": round(probe.duration_sec, 3)}
        # До долгих вызовов Groq и Gemini транзакция закрыта: соединение не занято.
        db.commit()
        marked: list[JobStep] = ["probe"]

        try:
            run = run_review_full(
                source,
                workdir / "analysis",
                deps=deps.review_deps,
                pipeline_config=deps.pipeline_config,
                ai_config=deps.ai_config,
                scoring_config=deps.scoring_config,
                language=language,
                on_step=lambda step: _mark(db, job, step, deps, marked),
            )
        except ExternalServiceError as exc:
            logger.warning(
                "Внешний сервис отказал",
                extra={"job_id": str(job.id), "service": exc.service, **(exc.details or {})},
            )
            if exc.retryable:
                raise _Retry(SERVICE_DOWN_MESSAGE) from exc
            jobs_service.fail_job(db, job, exc.message, retryable=True, now=deps.now)
            return
        timings = current_timings()
        if timings is not None:
            timings.meta["gemini_model"] = run.report.model_versions.get("gemini_model")
            timings.meta["gemini_primary_model"] = run.report.model_versions.get(
                "gemini_primary_model"
            )
        with timed("save"):
            _save_new(db, job, video, project, run, sha, language, deps)


def _mark(
    db: Session, job: Job, step: JobStep, deps: ProcessingDeps, marked: list[JobStep]
) -> None:
    """Шаг на экране обработки. Повтор того же шага и мгновенный «report» (сразу за ним
    идёт сохранение) не пишутся: каждое обращение к базе — около 0,4 с."""
    if step == "report" or (marked and marked[-1] == step):
        return
    marked.append(step)
    jobs_service.mark_step(db, job.id, step, now=deps.now)


def _check_minutes_left(db: Session, job: Job, duration_sec: float, deps: ProcessingDeps) -> None:
    """Ролик не должен уводить счётчик за лимит тарифа. Проверка до платных вызовов.

    Переключатель разработки LIMITS_DISABLED снимает проверку; минуты всё равно списываются.
    """
    if limits_disabled():
        return
    limit = Decimal(minutes_limit(db, job.user_id, None, deps.plans))
    used = get_minutes_used(db, job.user_id, current_period(deps.now().date()))
    needed = billed_minutes(duration_sec)
    if used + needed > limit:
        left = max(limit - used, Decimal(0))
        raise VideoValidationError(
            MINUTES_EXCEEDED,
            f"Не хватает минут обработки: ролик {_ru_minutes(needed)} мин, "
            f"осталось {_ru_minutes(left)} мин из {limit:.0f}. Минуты обновятся в начале "
            "следующего месяца, либо можно улучшить тариф",
        )


def _ru_minutes(value: Decimal) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def _finish(
    db: Session,
    job: Job,
    video: Video,
    project: Project,
    duration_sec: float | None,
    deps: ProcessingDeps,
) -> None:
    moment = deps.now()
    retention = dt.timedelta(hours=deps.processing_config.retention.source_hours)
    if duration_sec is not None:
        video.duration = Decimal(str(round(duration_sec, 3)))
        project.duration = video.duration
    video.status = VIDEO_REVIEWED
    video.source_delete_after = moment + retention
    project.status = jobs_service.PROJECT_READY
    job.status = "succeeded"
    job.step = "done"
    job.progress = jobs_service.STEP_PROGRESS["done"]
    job.finished_at = moment
    job.error = None


def _save_new(
    db: Session,
    job: Job,
    video: Video,
    project: Project,
    run: ReviewRun,
    sha: str,
    language: str | None,
    deps: ProcessingDeps,
) -> None:
    report = run.report
    usage = report.usage
    period = current_period(deps.now().date())
    minutes = billed_minutes(run.duration_sec)
    state = _save_state(db, job.user_id, video.id, period)
    db.add(
        Report(
            video_id=video.id,
            user_id=job.user_id,
            score=report.score,
            verdict=report.verdict,
            subscores={item.key: item.score for item in report.subscores},
            model_versions=dict(report.model_versions),
            report=report.model_dump(mode="json"),
            inputs=run.inputs(language),
            content_sha256=sha,
            rubric_version=RUBRIC_VERSION,
            scoring_version=deps.scoring_config.version,
            language=language,
            created_at=deps.now(),
        )
    )
    _save_transcript(db, job.user_id, video.id, run, exists=state.transcript_exists)
    if state.counter_exists:
        # Атомарное прибавление: без чтения строки счётчика с блокировкой.
        db.execute(
            update(UsageCounter)
            .where(UsageCounter.user_id == job.user_id, UsageCounter.period == period)
            .values(minutes_used=UsageCounter.minutes_used + minutes)
        )
    else:
        db.add(UsageCounter(user_id=job.user_id, period=period, minutes_used=minutes))
    _finish(db, job, video, project, run.duration_sec, deps)
    # Задача сохраняется одной транзакцией: события этой задачи ещё нет, дубль исключён.
    usage_service.record_usage(
        db,
        job.user_id,
        "review",
        billed=True,
        project_id=project.id,
        job_id=job.id,
        plan=state.plan,
        guard_duplicate=False,
    )
    if not state.has_review:
        # Момент ценности: первый полный отчёт (подсказка о тарифе — этап 11).
        usage_service.record_upsell(db, job.user_id, "first_report")
    job.payload = {
        **(job.payload or {}),
        "billed_minutes": str(minutes),
        "cost_usd": usage.estimated_cost_usd if usage is not None else None,
    }
    db.commit()
    logger.info(
        "Проверка готова",
        extra={
            "job_id": str(job.id),
            "score": report.score,
            "minutes": str(minutes),
            "gemini_model": report.model_versions.get("gemini_model"),
            "cost_usd": usage.estimated_cost_usd if usage is not None else None,
        },
    )


@dataclass(frozen=True)
class _SaveState:
    transcript_exists: bool
    counter_exists: bool
    has_review: bool
    plan: str


def _save_state(
    db: Session, user_id: uuid.UUID, video_id: uuid.UUID, period: dt.date
) -> _SaveState:
    """Всё, что нужно прочитать перед сохранением отчёта, — одним запросом."""
    row = db.execute(
        select(
            exists().where(Transcript.video_id == video_id, Transcript.user_id == user_id),
            exists().where(UsageCounter.user_id == user_id, UsageCounter.period == period),
            exists().where(UsageEvent.user_id == user_id, UsageEvent.kind == "review"),
            select(Profile.plan).where(Profile.id == user_id).scalar_subquery(),
        )
    ).one()
    return _SaveState(
        transcript_exists=bool(row[0]),
        counter_exists=bool(row[1]),
        has_review=bool(row[2]),
        plan=row[3] or "free",
    )


def _save_transcript(
    db: Session,
    user_id: uuid.UUID,
    video_id: uuid.UUID,
    run: ReviewRun,
    *,
    exists: bool | None = None,
) -> None:
    if run.transcript is None:
        return
    words: list[dict[str, Any]] = [word.model_dump() for word in run.transcript.words]
    if exists is None or exists:
        existing = db.get(Transcript, video_id)
        if existing is not None and existing.user_id == user_id:
            existing.language = run.transcript.language
            existing.words = words
            return
    db.add(
        Transcript(
            video_id=video_id, user_id=user_id, language=run.transcript.language, words=words
        )
    )


def _save_from_cache(
    db: Session,
    job: Job,
    video: Video,
    project: Project,
    cached: Report,
    deps: ProcessingDeps,
) -> None:
    """Тот же файл уже проверялся: новый отчёт-копия, платных вызовов и списания минут нет."""
    if cached.video_id != video.id:
        db.add(
            Report(
                video_id=video.id,
                user_id=job.user_id,
                score=cached.score,
                verdict=cached.verdict,
                subscores=dict(cached.subscores or {}),
                model_versions={**(cached.model_versions or {}), "cache_of": str(cached.id)},
                report=cached.report,
                inputs=cached.inputs,
                content_sha256=cached.content_sha256,
                rubric_version=cached.rubric_version,
                scoring_version=cached.scoring_version,
                language=cached.language,
                created_at=deps.now(),
            )
        )
        source_words = db.get(Transcript, cached.video_id)
        if (
            source_words is not None
            and source_words.user_id == job.user_id
            and db.get(Transcript, video.id) is None
        ):
            db.add(
                Transcript(
                    video_id=video.id,
                    user_id=job.user_id,
                    language=source_words.language,
                    words=list(source_words.words or []),
                )
            )
    duration = (cached.inputs or {}).get("analysis", {}).get("probe", {}).get("duration_sec")
    _finish(
        db,
        job,
        video,
        project,
        float(duration) if isinstance(duration, int | float) else None,
        deps,
    )
    usage_service.record_usage(
        db, job.user_id, "review_cached", billed=False, project_id=project.id, job_id=job.id
    )
    job.payload = {**(job.payload or {}), "from_cache": True, "billed_minutes": "0"}
    db.commit()
    logger.info("Отчёт взят из кеша", extra={"job_id": str(job.id)})
