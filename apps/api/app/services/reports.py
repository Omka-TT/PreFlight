"""Отчёт проверки для пользователя: JSON, ссылка на видео для плеера, маркеры CSV."""

import csv
import datetime as dt
import io
import uuid

from sqlalchemy.orm import Session

from app.core.errors import ServiceError
from app.core.locale import Locale
from app.core.processing_config import PlaybackConfig
from app.db.models import Report, Video
from app.schemas.processing import PlaybackOut, PublicReviewReport, ReportOut
from app.schemas.review import ReviewReport
from app.services import entitlements
from app.services import jobs as jobs_service
from app.services import projects as projects_service
from app.services import usage as usage_service
from app.services.report_locale import localize_report, report_language
from app.services.storage import Storage, StorageObjectMissing

NO_REPORT_MESSAGE = "Отчёта пока нет: нажми «Проверить»"
SOURCE_GONE_MESSAGE = "Видео удалено через 48 часов после проверки. Отчёт остаётся доступным"

# Первый символ, с которого Excel начинает формулу: такие ячейки экранируются.
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
CSV_HEADER = ("Таймкод", "Секунда", "Тип", "Критерий", "Текст", "Источник")
# Заголовки, тип строки и метки источника на языке пользователя (этап 3). Тексты строк — из
# отчёта, на языке, на котором он был сделан.
CSV_TEXTS: dict[Locale, tuple[tuple[str, ...], str, dict[str, str]]] = {
    "ru": (CSV_HEADER, "Совет", {}),
    "en": (
        ("Timecode", "Second", "Type", "Criterion", "Text", "Source"),
        "Tip",
        {
            "измерено": "measured",
            "по оценке ИИ": "AI estimate",
            "измерено + по оценке ИИ": "measured + AI estimate",
        },
    ),
    "ky": (
        ("Тайм-код", "Секунда", "Түрү", "Критерий", "Текст", "Булак"),
        "Кеңеш",
        {
            "измерено": "өлчөндү",
            "по оценке ИИ": "ЖИ баасы боюнча",
            "измерено + по оценке ИИ": "өлчөө жана ЖИ баасы боюнча",
        },
    ),
}


def _project_video_report(
    db: Session, user_id: uuid.UUID, project_id: uuid.UUID, video_id: uuid.UUID | None = None
) -> tuple[Video, Report]:
    project = projects_service.get_project(db, user_id, project_id)
    if project is None:
        raise ServiceError(404, "Проект не найден")
    video = _video_of(db, user_id, project.id, video_id)
    report = jobs_service.latest_report(db, user_id, video.id) if video is not None else None
    if video is None or report is None or report.report is None:
        raise ServiceError(404, NO_REPORT_MESSAGE)
    return video, report


def _video_of(
    db: Session, user_id: uuid.UUID, project_id: uuid.UUID, video_id: uuid.UUID | None
) -> Video | None:
    """Версия по id (только этого проекта и владельца) или последняя версия."""
    if video_id is None:
        return jobs_service.current_video(db, user_id, project_id)
    video = db.get(Video, video_id)
    if (
        video is None
        or video.user_id != user_id
        or video.project_id != project_id
        or video.deleted_at is not None
    ):
        raise ServiceError(404, "Версия не найдена")
    return video


def parse_report(report: Report) -> ReviewReport:
    return ReviewReport.model_validate(report.report)


def _from_cache(db: Session, user_id: uuid.UUID, video: Video, report: Report) -> bool:
    """Отчёт скопирован из кеша или последняя проверка того же файла взяла его из кеша.

    При повторной проверке того же файла в том же проекте новый отчёт не создаётся: остаётся
    прежний, а признак кеша есть только у задачи. Без этой проверки подпись «минуты не
    списаны» не появлялась.
    """
    if "cache_of" in (report.model_versions or {}):
        return True
    job = jobs_service.latest_job(db, user_id, video.id)
    return bool(
        job is not None and job.status == "succeeded" and (job.payload or {}).get("from_cache")
    )


def get_report(
    db: Session,
    user_id: uuid.UUID,
    project_id: uuid.UUID,
    video_id: uuid.UUID | None = None,
    locale: Locale = "ru",
) -> ReportOut:
    """Отчёт; тексты кода — на языке запроса (report_locale), тексты ИИ — как сделаны."""
    video, report = _project_video_report(db, user_id, project_id, video_id)
    stored = localize_report(parse_report(report), report_language(report.rubric_version), locale)
    public = PublicReviewReport.model_validate(stored.model_dump(exclude={"usage"}))
    return ReportOut(
        id=report.id,
        project_id=project_id,
        video_id=video.id,
        version_number=video.version_number,
        created_at=jobs_service._aware(report.created_at) or jobs_service.utc_now(),
        video_duration_sec=float(video.duration) if video.duration is not None else None,
        from_cache=_from_cache(db, user_id, video, report),
        source_available=video.storage_path is not None,
        source_delete_after=jobs_service._aware(video.source_delete_after),
        report=public,
    )


def playback_url(
    db: Session,
    storage: Storage,
    config: PlaybackConfig,
    user_id: uuid.UUID,
    project_id: uuid.UUID,
    video_id: uuid.UUID | None = None,
) -> PlaybackOut:
    project = projects_service.get_project(db, user_id, project_id)
    if project is None:
        raise ServiceError(404, "Проект не найден")
    video = _video_of(db, user_id, project.id, video_id)
    if video is None or video.storage_path is None:
        raise ServiceError(410, SOURCE_GONE_MESSAGE)
    try:
        url = storage.create_signed_download_url(video.storage_path, config.url_ttl_sec)
    except StorageObjectMissing as exc:
        raise ServiceError(410, SOURCE_GONE_MESSAGE) from exc
    return PlaybackOut(url=url, expires_in_sec=config.url_ttl_sec)


def timecode(seconds: float) -> str:
    total = max(round(seconds), 0)
    return f"{total // 60}:{total % 60:02d}"


def _cell(value: str) -> str:
    return f"'{value}" if value.startswith(_FORMULA_PREFIXES) else value


def markers_csv(
    db: Session,
    user_id: uuid.UUID,
    project_id: uuid.UUID,
    video_id: uuid.UUID | None = None,
    locale: Locale = "ru",
) -> str:
    """Маркеры для монтажа: главная слабость и советы с секундой, по времени.

    Разделитель «;» и BOM: так файл без настройки открывается в Excel с русской локалью.
    Монтажная программа пока не выбрана, поэтому формат общий (этап 9 добавит нужный).
    """
    _video, report = _project_video_report(db, user_id, project_id, video_id)
    entitlements.require_pro(db, user_id, "markers", dt.datetime.now(dt.UTC))
    usage_service.record_usage(
        db,
        user_id,
        "export_markers",
        billed=True,
        project_id=project_id,
        subject_key=str(report.id),
    )
    db.commit()
    return report_markers_csv(parse_report(report), locale)


def report_markers_csv(parsed: ReviewReport, locale: Locale = "ru") -> str:
    """CSV по готовому отчёту (тот же формат для владельца и публичной ссылки)."""
    header, tip, sources = CSV_TEXTS[locale]
    rows: list[tuple[float, str, str, str, str]] = []
    weakness = parsed.main_weakness
    if weakness is not None and weakness.evidence_sec is not None:
        rows.append(
            (
                weakness.evidence_sec,
                weakness.title,
                weakness.criterion_title,
                weakness.text,
                "по оценке ИИ",
            )
        )
    for advice in parsed.advice:
        if advice.evidence_sec is None:
            continue
        rows.append((advice.evidence_sec, tip, advice.title, advice.text, advice.source))
    rows.sort(key=lambda row: row[0])

    buffer = io.StringIO()
    buffer.write("﻿")
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(header)
    for seconds, kind, criterion, text, source in rows:
        writer.writerow(
            (
                timecode(seconds),
                f"{seconds:.1f}" if locale == "en" else f"{seconds:.1f}".replace(".", ","),
                kind,
                _cell(criterion),
                _cell(text),
                sources.get(source, source),
            )
        )
    return buffer.getvalue()
