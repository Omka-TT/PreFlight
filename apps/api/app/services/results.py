"""Результаты после публикации и личная точность. Владелец — из токена.

Личная точность (решение владельца 19.11.2026): по каждой платформе отдельно считаются
медианы балла и просмотров за 48 часов среди видео автора; видео «совпало», если оно и по
баллу, и по просмотрам выше медианы или и там и там ниже. Видео ровно на медиане по любому
из двух не учитывается. Совпадения складываются по платформам. Только личная статистика.
"""

import datetime as dt
import statistics
import uuid
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import ServiceError
from app.core.scoring_config import ScoringConfig
from app.core.security import AuthenticatedUser
from app.db.models import Project, Report, Result, Video
from app.schemas.versions import (
    AccuracyOut,
    Platform,
    PlatformAccuracy,
    ResultIn,
    ResultListOut,
    ResultOut,
)
from app.services import jobs as jobs_service
from app.services.versions import own_review_project, own_video

PLATFORMS: tuple[Platform, ...] = ("tiktok", "youtube_shorts", "instagram_reels")
BASELINE_NOTE = "Для сравнения: угадывая наугад, можно совпасть примерно в половине случаев."
METHOD_NOTE = (
    "Совпадение — когда видео и по оценке, и по просмотрам за 48 часов выше твоей медианы "
    "на этой платформе или и там и там ниже. Считается только по твоим видео."
)


def _platform(value: str) -> Platform:
    for platform in PLATFORMS:
        if platform == value:
            return platform
    raise ValueError(value)


def _result_out(db: Session, result: Result, video: Video) -> ResultOut:
    report = db.get(Report, result.report_id) if result.report_id else None
    return ResultOut(
        id=result.id,
        video_id=video.id,
        version_number=video.version_number,
        platform=_platform(result.platform),
        views_48h=result.views_48h,
        views_7d=result.views_7d,
        published_at=jobs_service._aware(result.published_at),
        report_id=result.report_id,
        score=report.score if report is not None and report.user_id == result.user_id else None,
        updated_at=jobs_service._aware(result.updated_at),
    )


def save_result(
    db: Session,
    user: AuthenticatedUser,
    project_id: uuid.UUID,
    request: ResultIn,
    *,
    now: dt.datetime,
) -> ResultOut:
    """Одна строка на версию и платформу: повторный ввод обновляет цифры."""
    if request.views_48h is None and request.views_7d is None:
        raise ServiceError(422, "Укажи просмотры за 48 часов или за 7 дней")
    project = own_review_project(db, user.id, project_id)
    video = own_video(db, user.id, project, request.video_id)
    report = jobs_service.latest_report(db, user.id, video.id)
    if report is None:
        raise ServiceError(409, "Сначала проверь эту версию: результат сравнивается с оценкой")
    result = db.scalar(
        select(Result).where(
            Result.video_id == video.id,
            Result.user_id == user.id,
            Result.platform == request.platform,
        )
    )
    if result is None:
        result = Result(video_id=video.id, user_id=user.id, platform=request.platform)
        db.add(result)
    result.report_id = report.id
    result.views_48h = request.views_48h
    result.views_7d = request.views_7d
    result.published_at = request.published_at
    result.updated_at = now
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ServiceError(409, "Результат уже сохраняется, обнови страницу") from exc
    db.refresh(result)
    return _result_out(db, result, video)


def list_results(db: Session, user_id: uuid.UUID, project_id: uuid.UUID) -> ResultListOut:
    project = own_review_project(db, user_id, project_id)
    rows = db.execute(
        select(Result, Video)
        .join(Video, Video.id == Result.video_id)
        .where(
            Result.user_id == user_id,
            Video.user_id == user_id,
            Video.project_id == project.id,
            Video.deleted_at.is_(None),
        )
        .order_by(Video.version_number, Result.platform)
    ).all()
    return ResultListOut(items=[_result_out(db, result, video) for result, video in rows])


def delete_result(
    db: Session, user_id: uuid.UUID, project_id: uuid.UUID, result_id: uuid.UUID
) -> None:
    project = own_review_project(db, user_id, project_id)
    row = db.execute(
        select(Result)
        .join(Video, Video.id == Result.video_id)
        .where(Result.id == result_id, Result.user_id == user_id, Video.project_id == project.id)
    ).scalar_one_or_none()
    if row is None:
        raise ServiceError(404, "Результат не найден")
    db.delete(row)
    db.commit()


def personal_accuracy(db: Session, user_id: uuid.UUID, config: ScoringConfig) -> AccuracyOut:
    rows = db.execute(
        select(Result.platform, Result.views_48h, Report.score)
        .join(Report, Report.id == Result.report_id)
        .join(Video, Video.id == Result.video_id)
        .join(Project, Project.id == Video.project_id)
        .where(
            Result.user_id == user_id,
            Report.user_id == user_id,
            Project.user_id == user_id,
            Project.deleted_at.is_(None),
            Video.deleted_at.is_(None),
            Result.views_48h.is_not(None),
            Report.score.is_not(None),
        )
    ).all()
    by_platform: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for platform, views, score in rows:
        if views is None or score is None:
            continue
        by_platform[str(platform)].append((int(score), int(views)))

    stats: list[PlatformAccuracy] = []
    for platform in PLATFORMS:
        items = by_platform.get(platform, [])
        if len(items) < 2:
            if items:
                stats.append(PlatformAccuracy(platform=platform, videos=0, matches=0))
            continue
        score_median = statistics.median(score for score, _ in items)
        views_median = statistics.median(views for _, views in items)
        counted = matches = 0
        for score, views in items:
            if score == score_median or views == views_median:
                continue
            counted += 1
            if (score > score_median) == (views > views_median):
                matches += 1
        stats.append(PlatformAccuracy(platform=platform, videos=counted, matches=matches))

    videos = sum(item.videos for item in stats)
    matches = sum(item.matches or 0 for item in stats)
    enough = videos >= config.accuracy.min_videos
    if not enough:
        stats = [item.model_copy(update={"matches": None}) for item in stats]
    summary = (
        f"Из {videos} видео оценка совпала в {matches}."
        if enough
        else f"Данных пока мало: нужно хотя бы {config.accuracy.min_videos} видео с "
        f"просмотрами за 48 часов, сейчас {videos}."
    )
    return AccuracyOut(
        videos=videos,
        matches=matches if enough else None,
        enough_data=enough,
        min_videos=config.accuracy.min_videos,
        by_platform=stats,
        summary=summary,
        baseline_note=BASELINE_NOTE,
        method_note=METHOD_NOTE,
    )
