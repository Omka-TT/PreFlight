"""Обработка задачи проверки воркером: скачать → кеш → минуты → проверка → сохранить.

Исходник скачивается во временный каталог и удаляется вместе с ним. Видео, аудио и
текст речи не пишутся в лог. Минуты списываются только после успешного отчёта и в той
же транзакции, что и отчёт: упавшая проверка минут не стоит.
"""

import datetime as dt
import hashlib
import logging
import tempfile
import time
import uuid
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import wait as wait_futures
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path, PurePosixPath
from typing import Any

from sqlalchemy import exists, select, update
from sqlalchemy.exc import DisconnectionError, InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.orm import Session

from app.core.ai_config import AiConfig
from app.core.locale import Locale, as_locale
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
from app.schemas.processing import JobFailReason, JobStep
from app.services import entitlements
from app.services import jobs as jobs_service
from app.services import usage as usage_service
from app.services.ai_prompts import rubric_version
from app.services.brand import context_hash
from app.services.covers import cover_path_for, make_cover
from app.services.external import ExternalServiceError, ServiceOverloadedError
from app.services.ffmpeg_tools import PipelineError
from app.services.profiles import billed_minutes, current_period
from app.services.review import ReviewDeps, ReviewRun, run_review_full
from app.services.review_cache import find_cached_report
from app.services.storage import CoverStorage, Storage, StorageError, StorageObjectMissing
from app.services.timings import Timings, measuring
from app.services.timings import current as current_timings
from app.services.timings import step as timed
from app.services.video_pipeline import VideoValidationError, probe_video

logger = logging.getLogger(__name__)

HASH_CHUNK_BYTES = 1024 * 1024
VIDEO_REVIEWED = "reviewed"

MISSING_SOURCE_MESSAGE = "Исходник не найден в хранилище. Загрузи видео заново"
SERVICE_DOWN_MESSAGE = (
    "Сервис оценки сейчас недоступен. Нажми «Проверить» ещё раз через несколько минут"
)
PIPELINE_FAILED_MESSAGE = (
    "Не удалось обработать видео. Проверь, что файл открывается, или загрузи другой"
)
OVERLOADED_MESSAGE = (
    "Сервис анализа сейчас перегружен. Проверка не списана. Нажми «Повторить» через несколько минут"
)
# Сбои ИИ (Groq, Gemini) — тексты по коду ошибки (08.12.2026): без названий моделей и
# технических ответов провайдера (они в логе воркера). Перевод — каталог app/core/messages.py.
AI_UNAVAILABLE_MESSAGE = (
    "AI-анализ временно недоступен. Проверка не списана. Попробуй немного позже"
)
AI_LIMIT_MESSAGE = "Превышен лимит запросов к AI-анализу. Проверка не списана. Попробуй позже"
ANALYSIS_FAILED_MESSAGE = "Не удалось проанализировать видео. Проверка не списана. Попробуй ещё раз"


def analysis_error(exc: ExternalServiceError) -> tuple[str, JobFailReason | None]:
    """Текст и причина для экрана по коду ошибки. input_rejected — текст о самом файле
    (формат, размер, длина): его показываем как есть, в нём нет названий моделей."""
    if exc.code == "input_rejected":
        return exc.message, None
    if exc.code in {"rate_limited", "quota_exceeded"}:
        return AI_LIMIT_MESSAGE, "ai_rate_limited"
    if exc.code in {"invalid_response", "rejected"}:
        return ANALYSIS_FAILED_MESSAGE, "analysis_failed"
    return AI_UNAVAILABLE_MESSAGE, "ai_unavailable"


DATABASE_DOWN_MESSAGE = (
    "Пропала связь с базой во время проверки. Проверка не списана. Нажми «Проверить» ещё раз"
)
# Обрыв связи с базой: повторяем запись, а не считаем сбоем кода.
DB_DOWN_ERRORS = (OperationalError, InterfaceError, DisconnectionError, PoolTimeoutError)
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
    sleep: Callable[[float], None] = time.sleep
    # Бакет обложек; без него проверка идёт без обложки (тесты, скрипты).
    covers: CoverStorage | None = None


# Обложка делается в фоне, пока идут анализ, Groq и Gemini: проверка не ждёт её загрузку.
_COVER_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="cover")


def _start_cover(
    source: Path, workdir: Path, job: Job, video: Video, project: Project, deps: ProcessingDeps
) -> "Future[str | None] | None":
    if deps.covers is None:
        return None
    path = cover_path_for(job.user_id, project.id, video.id)
    return _COVER_POOL.submit(
        make_cover, source, workdir / "cover", deps.covers, path, deps.processing_config.cover
    )


def _cover_result(future: "Future[str | None] | None") -> str | None:
    if future is None:
        return None
    try:
        return future.result()
    except Exception:  # обложка не обязательна: проверка не падает из-за неё
        logger.warning("Обложка не сделана: непредвиденный сбой", exc_info=True)
        return None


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


@dataclass(frozen=True)
class JobOutcome:
    """Итог попытки, который нужно записать в базу: ошибка или возврат в очередь."""

    job_id: uuid.UUID
    attempt: int
    # None — вернуть в очередь.
    message: str | None = None
    retryable: bool = True
    reason: JobFailReason | None = None


class OutcomeNotSaved(Exception):
    """База недоступна дольше всех повторов: итог запишет воркер, когда она вернётся."""

    def __init__(self, outcome: JobOutcome) -> None:
        super().__init__("Итог задачи не записан")
        self.outcome = outcome


def apply_outcome(db: Session, outcome: JobOutcome, *, now: Callable[[], dt.datetime]) -> None:
    """Записывает итог, если задача всё ещё «в работе» в той же попытке."""
    job = db.get(Job, outcome.job_id, populate_existing=True)
    if job is None or job.status != "running" or job.attempt != outcome.attempt:
        db.rollback()
        return
    if outcome.message is None:
        jobs_service.requeue(db, job, now=now)
    else:
        jobs_service.fail_job(
            db,
            job,
            outcome.message,
            retryable=outcome.retryable,
            reason=outcome.reason,
            now=now,
        )


def _persist_outcome(db: Session, outcome: JobOutcome, deps: ProcessingDeps) -> None:
    for delay in (0.0, *deps.processing_config.worker.persist_retry_delays_sec):
        if delay:
            deps.sleep(delay)
        try:
            db.rollback()
            apply_outcome(db, outcome, now=deps.now)
            return
        except DB_DOWN_ERRORS as exc:
            logger.warning(
                "База недоступна, итог задачи пока не записан",
                extra={"job_id": str(outcome.job_id), "error": type(exc).__name__},
            )
    raise OutcomeNotSaved(outcome)


def process_job(db: Session, job: Job, deps: ProcessingDeps) -> None:
    """Выполняет взятую задачу до конца: успех, ошибка или возврат в очередь.

    KeyboardInterrupt (остановка воркера) возвращает задачу в очередь и пробрасывается.
    Время шагов этой попытки сохраняется в job.payload["timings"] при любом исходе.
    Если итог не удалось записать (база недоступна), — OutcomeNotSaved: воркер допишет.
    """
    # id и номер попытки — сразу: после rollback объект перечитывается из базы.
    job_id, attempt = job.id, job.attempt
    can_retry = attempt < deps.processing_config.worker.max_attempts

    def failed(
        message: str, *, retryable: bool = True, reason: JobFailReason | None = None
    ) -> JobOutcome:
        return JobOutcome(job_id, attempt, message, retryable, reason)

    def again_or_failed(message: str, reason: JobFailReason | None = None) -> JobOutcome:
        if can_retry:
            logger.warning(
                "Сбой сервиса, задача вернётся в очередь",
                extra={"job_id": str(job_id), "attempt": attempt},
            )
            return JobOutcome(job_id, attempt)
        return failed(message, reason=reason)

    timings = Timings()
    timings.meta["attempt"] = attempt
    outcome: JobOutcome | None = None
    try:
        with measuring(timings):
            _process(db, job, deps)
    except KeyboardInterrupt:
        try:
            db.rollback()
            apply_outcome(db, JobOutcome(job_id, attempt), now=deps.now)
        except DB_DOWN_ERRORS as exc:
            # Вернёт recover_stale при следующем запуске.
            logger.warning(
                "Воркер остановлен, задачу вернуть не удалось", extra={"error": type(exc).__name__}
            )
        else:
            logger.warning("Воркер остановлен, задача возвращена в очередь")
        raise
    except VideoValidationError as exc:
        # Нет проверок или ролик длиннее тарифа — проходит после оплаты; ошибка в файле — нет.
        paywall = exc.code == entitlements.PAYWALL
        outcome = failed(exc.message, retryable=paywall, reason="paywall" if paywall else None)
        logger.info("Видео не прошло проверку", extra={"job_id": str(job_id), "code": exc.code})
    except StorageObjectMissing:
        outcome = failed(MISSING_SOURCE_MESSAGE, retryable=False)
    except ServiceOverloadedError as exc:
        # Ожидаемый исход: все модели заняты или исчерпаны. Автоповтор не нужен (он снова
        # потратит минуты ожидания и квоту), минуты не списаны, у пользователя «Повторить».
        outcome = failed(OVERLOADED_MESSAGE, reason="overloaded")
        logger.warning(
            "Сервис анализа перегружен", extra={"job_id": str(job_id), **exc.log_fields()}
        )
    except ExternalServiceError as exc:
        logger.warning("Внешний сервис отказал", extra={"job_id": str(job_id), **exc.log_fields()})
        message, reason = analysis_error(exc)
        # Временный сбой — один автоповтор задачи (max_attempts), постоянный — сразу ошибка.
        outcome = (
            again_or_failed(message, reason)
            if exc.retryable
            else failed(message, retryable=exc.code != "input_rejected", reason=reason)
        )
    except _Retry as exc:
        outcome = again_or_failed(str(exc))
    except PipelineError as exc:
        logger.error(
            "Сбой видео-пайплайна", extra={"job_id": str(job_id), "error": type(exc).__name__}
        )
        outcome = failed(PIPELINE_FAILED_MESSAGE)
    except DB_DOWN_ERRORS as exc:
        logger.error(
            "База недоступна во время проверки",
            extra={"job_id": str(job_id), "error": type(exc).__name__},
        )
        outcome = again_or_failed(DATABASE_DOWN_MESSAGE)
    except Exception:
        # Трассировка без содержимого видео и речи: в исключениях их нет.
        logger.exception("Непредвиденный сбой задачи", extra={"job_id": str(job_id)})
        outcome = failed(INTERNAL_ERROR_MESSAGE)
    if outcome is not None:
        _persist_outcome(db, outcome, deps)
    _save_timings(db, job, timings)


def _save_timings(db: Session, job: Job, timings: Timings) -> None:
    """Отдельная короткая транзакция: сбой записи замера не портит итог задачи."""
    try:
        if db.in_transaction():
            db.commit()
        jobs_service.save_payload_value(db, job.id, "timings", timings.as_dict())
    except Exception:
        db.rollback()
        logger.warning("Не удалось сохранить замер времени")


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
        cover = _start_cover(source, workdir, job, video, project, deps)
        try:
            _review_source(db, job, video, project, deps, source, workdir, sha, language, cover)
        finally:
            # Временный каталог удаляется после выхода: фоновая обложка должна закончить.
            if cover is not None:
                wait_futures([cover])


def _review_source(
    db: Session,
    job: Job,
    video: Video,
    project: Project,
    deps: ProcessingDeps,
    source: Path,
    workdir: Path,
    sha: str,
    language: str | None,
    cover: "Future[str | None] | None",
) -> None:
    # Хеш, поиск в кеше, проба, проверка минут и шаг «probe» — одна транзакция:
    # каждое обращение к базе стоит около 0,4 с (замер 24.11.2026).
    video.content_sha256 = sha

    with timed("cache_lookup"):
        cached = find_cached_report(
            db,
            job.user_id,
            sha,
            language,
            deps.scoring_config.version,
            rubric_version(report_language(job)),
            context_hash(job_channel(job)),
        )
    if cached is not None:
        timings = current_timings()
        if timings is not None:
            timings.meta["from_cache"] = True
        cover_path = _cover_result(cover)
        with timed("save"):
            _save_from_cache(db, job, video, project, cached, deps, cover_path)
        return

    with timed("probe"):
        probe = probe_video(source, deps.pipeline_config)
    timings = current_timings()
    if timings is not None:
        timings.meta["video_sec"] = round(probe.duration_sec, 3)
    _choose_tier(db, job, probe.duration_sec, deps, source.stat().st_size)
    job.step = "probe"
    job.progress = jobs_service.STEP_PROGRESS["probe"]
    job.heartbeat_at = deps.now()
    # Длина ролика для оценки оставшегося времени на экране обработки.
    job.payload = {**(job.payload or {}), "video_sec": round(probe.duration_sec, 3)}
    # До долгих вызовов Groq и Gemini транзакция закрыта: соединение не занято.
    db.commit()
    marked: list[JobStep] = ["probe"]

    run = run_review_full(
        source,
        workdir / "analysis",
        deps=deps.review_deps,
        pipeline_config=deps.pipeline_config,
        ai_config=deps.ai_config,
        scoring_config=deps.scoring_config,
        language=language,
        on_step=lambda step: _mark(db, job, step, deps, marked),
        report_language=report_language(job),
        channel=job_channel(job),
    )
    timings = current_timings()
    if timings is not None:
        timings.meta["gemini_model"] = run.report.model_versions.get("gemini_model")
        timings.meta["gemini_primary_model"] = run.report.model_versions.get("gemini_primary_model")
    cover_path = _cover_result(cover)
    with timed("save"):
        _save_with_retries(db, job, video, project, run, sha, language, deps, cover_path)


def _save_with_retries(
    db: Session,
    job: Job,
    video: Video,
    project: Project,
    run: ReviewRun,
    sha: str,
    language: str | None,
    deps: ProcessingDeps,
    cover_path: str | None = None,
) -> None:
    """Сохранение отчёта с повторами при обрыве связи: проверка уже оплачена.

    Обрыв мог случиться после COMMIT на сервере, поэтому перед повтором состояние задачи
    перечитывается: «succeeded» — отчёт уже сохранён, второй раз не пишем и не списываем.
    """
    job_id, attempt = job.id, job.attempt
    delays = deps.processing_config.worker.persist_retry_delays_sec
    for number in range(len(delays) + 1):
        try:
            if number:
                fresh = db.get(Job, job_id, populate_existing=True)
                if fresh is None or fresh.status != "running" or fresh.attempt != attempt:
                    db.rollback()
                    return
            _save_new(db, job, video, project, run, sha, language, deps, cover_path)
            return
        except DB_DOWN_ERRORS as exc:
            db.rollback()
            if number == len(delays):
                raise
            logger.warning(
                "База недоступна, сохранение отчёта повторится",
                extra={"job_id": str(job_id), "error": type(exc).__name__},
            )
            deps.sleep(delays[number])


def _mark(
    db: Session, job: Job, step: JobStep, deps: ProcessingDeps, marked: list[JobStep]
) -> None:
    """Шаг на экране обработки. Повтор того же шага и мгновенный «report» (сразу за ним
    идёт сохранение) не пишутся: каждое обращение к базе — около 0,4 с."""
    if step == "report" or (marked and marked[-1] == step):
        return
    marked.append(step)
    try:
        jobs_service.mark_step(db, job.id, step, now=deps.now)
    except DB_DOWN_ERRORS as exc:
        # Шаг — только для экрана: обрыв связи не прерывает оплаченную проверку.
        db.rollback()
        logger.warning("Шаг проверки не отмечен", extra={"error": type(exc).__name__})


def job_channel(job: Job) -> dict[str, str] | None:
    """Профиль канала на момент постановки проверки (снимок в задаче, этап «Бренд»)."""
    value = (job.payload or {}).get("channel")
    if not isinstance(value, dict):
        return None
    return {str(key): str(item) for key, item in value.items() if isinstance(item, str)} or None


def report_language(job: Job) -> Locale:
    """Язык отчёта: язык пользователя при постановке проверки (у старых задач — русский)."""
    return as_locale(str((job.payload or {}).get("report_language") or "ru"))


def _choose_tier(
    db: Session, job: Job, duration_sec: float, deps: ProcessingDeps, size_bytes: int
) -> None:
    """Чем платить за проверку (бесплатной или оплаченной) — по длине ролика из ffprobe и
    настоящему размеру скачанного файла (заявленному клиентом не верим), до платных
    вызовов. Нет подходящей — проверка останавливается с кнопкой «Оплатить»."""
    key = entitlements.load_key(job.payload)
    if key is None:
        email = db.scalar(select(Profile.email).where(Profile.id == job.user_id))
        key = entitlements.FreeKey.of(email)
        job.payload = {**(job.payload or {}), "free_key": entitlements.dump_key(key)}
    ent = entitlements.entitlement_for(
        db, job.user_id, key, deps.plans, deps.now(), exclude_job=job.id
    )
    try:
        tier = entitlements.choose_tier(ent, duration_sec, deps.plans, size_bytes)
    except entitlements.PaywallError as exc:
        raise VideoValidationError(entitlements.PAYWALL, exc.message) from exc
    job.payload = {
        **(job.payload or {}),
        "tier": tier,
        # Сколько бесплатных останется после этой проверки (для подсказки о тарифе).
        "free_left_after": ent.free_left - 1 if tier == "free" else ent.free_left,
    }


def _finish(
    db: Session,
    job: Job,
    video: Video,
    project: Project,
    duration_sec: float | None,
    deps: ProcessingDeps,
    cover_path: str | None = None,
) -> None:
    moment = deps.now()
    if cover_path is not None:
        # Новая проверка той же версии перезаписывает файл по тому же пути.
        video.cover_path = cover_path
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
    cover_path: str | None = None,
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
            rubric_version=rubric_version(report_language(job)),
            context_hash=context_hash(job_channel(job)),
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
    _finish(db, job, video, project, run.duration_sec, deps, cover_path)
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
    # Проверка списывается в одной транзакции с отчётом: бесплатная — по хешу почты,
    # оплаченная — из периода. Выбор сделал _choose_tier по длине ролика.
    tier: entitlements.Tier = "paid" if (job.payload or {}).get("tier") == "paid" else "free"
    key = entitlements.load_key(job.payload) or entitlements.FreeKey(None, False)
    entitlements.charge(db, job.user_id, key, tier, deps.now())
    if not state.has_review:
        # Момент ценности: первый полный отчёт.
        usage_service.record_upsell(db, job.user_id, "first_report")
    if tier == "free" and (job.payload or {}).get("free_left_after") == 1:
        usage_service.record_upsell(db, job.user_id, "one_free_left")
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
    cover_path: str | None = None,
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
                context_hash=cached.context_hash,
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
        cover_path,
    )
    usage_service.record_usage(
        db, job.user_id, "review_cached", billed=False, project_id=project.id, job_id=job.id
    )
    job.payload = {**(job.payload or {}), "from_cache": True, "billed_minutes": "0"}
    db.commit()
    logger.info("Отчёт взят из кеша", extra={"job_id": str(job.id)})
