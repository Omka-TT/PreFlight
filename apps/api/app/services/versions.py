"""Версии ролика: загрузка исправленной версии и список версий. Владелец — из токена."""

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import ServiceError
from app.core.plans import PlansConfig
from app.core.security import AuthenticatedUser
from app.db.models import ACTIVE_JOB_STATUSES, Job, Project, Report, Video
from app.schemas.versions import CreateVersionRequest, VersionListOut, VersionOut
from app.services import entitlements
from app.services import jobs as jobs_service
from app.services import projects as projects_service
from app.services.storage import Storage
from app.services.uploads import STATUS_UPLOADED, verified_upload

NOT_FOUND = "Проект не найден"


def own_review_project(db: Session, user_id: uuid.UUID, project_id: uuid.UUID) -> Project:
    project = projects_service.get_project(db, user_id, project_id)
    if project is None:
        raise ServiceError(404, NOT_FOUND)
    if project.mode != "review":
        raise ServiceError(409, "Версии есть только у проверки готового ролика")
    return project


def own_video(
    db: Session, user_id: uuid.UUID, project: Project, video_id: uuid.UUID | None
) -> Video:
    """Версия проекта по id или последняя. Чужая или удалённая — 404."""
    if video_id is None:
        video = jobs_service.current_video(db, user_id, project.id)
    else:
        video = db.scalar(
            select(Video).where(
                Video.id == video_id,
                Video.project_id == project.id,
                Video.user_id == user_id,
                Video.deleted_at.is_(None),
            )
        )
    if video is None:
        raise ServiceError(404, "Версия не найдена")
    return video


def create_version(
    db: Session,
    storage: Storage,
    plans: PlansConfig,
    user: AuthenticatedUser,
    project_id: uuid.UUID,
    request: CreateVersionRequest,
) -> Video:
    project = own_review_project(db, user.id, project_id)
    previous = jobs_service.current_video(db, user.id, project.id)
    if previous is None:
        raise ServiceError(409, "В проекте нет первой версии")
    busy = db.scalar(
        select(Job.id).where(
            Job.project_id == project.id,
            Job.user_id == user.id,
            Job.status.in_(ACTIVE_JOB_STATUSES),
        )
    )
    if busy is not None:
        raise ServiceError(409, "Дождись окончания проверки текущей версии")
    ent = entitlements.require_available(db, user.id, user.email, plans, jobs_service.utc_now())
    path, stored = verified_upload(db, storage, plans, ent, user, "review", request.upload_id)
    video = Video(
        project_id=project.id,
        user_id=user.id,
        storage_path=path,
        original_filename=request.filename,
        size_bytes=stored.size_bytes,
        content_type=stored.content_type,
        status=STATUS_UPLOADED,
        version_of=previous.id,
        version_number=previous.version_number + 1,
        declared_sha256=request.declared_sha256,
    )
    db.add(video)
    project.status = STATUS_UPLOADED
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ServiceError(409, "Этот файл уже добавлен в проект") from exc
    db.refresh(video)
    return video


def list_versions(db: Session, user_id: uuid.UUID, project_id: uuid.UUID) -> VersionListOut:
    project = own_review_project(db, user_id, project_id)
    videos = db.scalars(
        select(Video)
        .where(Video.project_id == project.id, Video.user_id == user_id, Video.deleted_at.is_(None))
        .order_by(Video.version_number)
    ).all()
    items: list[VersionOut] = []
    for video in videos:
        report: Report | None = jobs_service.latest_report(db, user_id, video.id)
        items.append(
            VersionOut(
                video_id=video.id,
                version_number=video.version_number,
                created_at=jobs_service._aware(video.created_at) or jobs_service.utc_now(),
                status=video.status,
                duration_sec=float(video.duration) if video.duration is not None else None,
                report_id=report.id if report is not None else None,
                score=report.score if report is not None else None,
                gemini_model=(
                    str((report.model_versions or {}).get("gemini_model"))
                    if report is not None and (report.model_versions or {}).get("gemini_model")
                    else None
                ),
                source_available=video.storage_path is not None,
            )
        )
    return VersionListOut(items=items)
