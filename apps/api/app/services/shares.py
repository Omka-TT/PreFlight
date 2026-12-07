"""Публичные ссылки на отчёт (третье отличие продукта, CLAUDE.md).

Токен — 32 случайных байта (secrets.token_urlsafe), в базе только его SHA-256: утечка базы
не раскрывает ссылки. Ссылку показываем один раз. По ссылке — только отчёт и маркеры CSV:
без видео, речи, тренера, расходов и названий моделей. Неверный, просроченный и
отозванный токен, удалённый проект — одинаковый ответ 404.
"""

import datetime as dt
import hashlib
import secrets
import uuid

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import limits_disabled
from app.core.errors import ServiceError
from app.core.locale import Locale
from app.core.security import AuthenticatedUser
from app.db.models import Project, Report, ReportShare, Video
from app.schemas.processing import PublicReviewReport
from app.schemas.versions import (
    CreatedShareOut,
    CreateShareRequest,
    PublicReportOut,
    ShareListOut,
    ShareOut,
)
from app.services import entitlements
from app.services import jobs as jobs_service
from app.services import usage as usage_service
from app.services.report_locale import localize_report, report_language
from app.services.reports import parse_report
from app.services.versions import own_review_project, own_video

TOKEN_BYTES = 32
LINK_NOT_FOUND = "Ссылка недействительна или срок её действия истёк"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _share_out(share: ReportShare, video: Video, now: dt.datetime) -> ShareOut:
    expires = jobs_service._aware(share.expires_at) or now
    return ShareOut(
        id=share.id,
        version_number=video.version_number,
        created_at=jobs_service._aware(share.created_at) or now,
        expires_at=expires,
        revoked_at=jobs_service._aware(share.revoked_at),
        view_count=share.view_count,
        active=share.revoked_at is None and expires > now,
    )


def create_share(
    db: Session,
    user: AuthenticatedUser,
    project_id: uuid.UUID,
    request: CreateShareRequest,
    *,
    now: dt.datetime,
) -> CreatedShareOut:
    project = own_review_project(db, user.id, project_id)
    video = own_video(db, user.id, project, request.video_id)
    report = jobs_service.latest_report(db, user.id, video.id)
    if report is None or report.report is None:
        raise ServiceError(409, "Сначала проверь эту версию: делиться пока нечем")
    token = secrets.token_urlsafe(TOKEN_BYTES)
    share = ReportShare(
        user_id=user.id,
        project_id=project.id,
        report_id=report.id,
        token_hash=token_hash(token),
        expires_at=now + dt.timedelta(days=request.days),
        view_count=0,
        created_at=now,
    )
    db.add(share)
    db.flush()
    usage_service.record_usage(
        db, user.id, "share_link", billed=False, project_id=project.id, subject_key=str(share.id)
    )
    db.commit()
    db.refresh(share)
    return CreatedShareOut(**_share_out(share, video, now).model_dump(), token=token)


def list_shares(
    db: Session, user_id: uuid.UUID, project_id: uuid.UUID, *, now: dt.datetime
) -> ShareListOut:
    project = own_review_project(db, user_id, project_id)
    rows = db.execute(
        select(ReportShare, Video)
        .join(Report, Report.id == ReportShare.report_id)
        .join(Video, Video.id == Report.video_id)
        .where(ReportShare.user_id == user_id, ReportShare.project_id == project.id)
        .order_by(ReportShare.created_at.desc())
    ).all()
    return ShareListOut(items=[_share_out(share, video, now) for share, video in rows])


def revoke_share(
    db: Session, user_id: uuid.UUID, project_id: uuid.UUID, share_id: uuid.UUID, *, now: dt.datetime
) -> None:
    project = own_review_project(db, user_id, project_id)
    share = db.scalar(
        select(ReportShare).where(
            ReportShare.id == share_id,
            ReportShare.user_id == user_id,
            ReportShare.project_id == project.id,
        )
    )
    if share is None:
        raise ServiceError(404, "Ссылка не найдена")
    if share.revoked_at is None:
        share.revoked_at = now
        db.commit()


def _active_share(
    db: Session, token: str, now: dt.datetime
) -> tuple[ReportShare, Report, Video, Project]:
    if not token or len(token) > 100:
        raise ServiceError(404, LINK_NOT_FOUND)
    share = db.scalar(select(ReportShare).where(ReportShare.token_hash == token_hash(token)))
    if share is None or share.revoked_at is not None:
        raise ServiceError(404, LINK_NOT_FOUND)
    expires = jobs_service._aware(share.expires_at)
    if expires is None or expires <= now:
        raise ServiceError(404, LINK_NOT_FOUND)
    report = db.get(Report, share.report_id)
    video = db.get(Video, report.video_id) if report is not None else None
    project = db.get(Project, share.project_id)
    if (
        report is None
        or video is None
        or project is None
        or report.report is None
        or project.deleted_at is not None
        or video.deleted_at is not None
        or report.user_id != share.user_id
        or project.user_id != share.user_id
    ):
        raise ServiceError(404, LINK_NOT_FOUND)
    return share, report, video, project


def public_report(
    db: Session, token: str, *, now: dt.datetime, locale: Locale = "ru"
) -> PublicReportOut:
    share, report, video, project = _active_share(db, token, now)
    db.execute(
        update(ReportShare)
        .where(ReportShare.id == share.id)
        .values(view_count=ReportShare.view_count + 1, last_viewed_at=now)
    )
    db.commit()
    parsed = localize_report(parse_report(report), report_language(report.rubric_version), locale)
    # Публично — без расходов и без названий моделей и инструментов.
    public = PublicReviewReport.model_validate(
        parsed.model_dump(exclude={"usage"}) | {"model_versions": {}}
    )
    return PublicReportOut(
        title=project.title,
        version_number=video.version_number,
        checked_at=jobs_service._aware(report.created_at) or now,
        expires_at=jobs_service._aware(share.expires_at) or now,
        video_duration_sec=float(video.duration) if video.duration is not None else None,
        report=public,
        markers_available=_markers_available(db, project, now),
    )


def _markers_available(db: Session, project: Project, now: dt.datetime) -> bool:
    """Маркеры по ссылке — Pro-функция автора отчёта."""
    return limits_disabled() or entitlements.has_paid_access(db, project.user_id, now)


def public_markers(db: Session, token: str, *, now: dt.datetime, locale: Locale = "ru") -> str:
    from app.services.reports import report_markers_csv

    _share, report, _video, project = _active_share(db, token, now)
    if not _markers_available(db, project, now):
        raise ServiceError(402, "Маркеры по этой ссылке недоступны")
    return report_markers_csv(parse_report(report), locale)
