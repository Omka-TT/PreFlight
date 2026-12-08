"""Чтение проектов. Владелец проверяется в каждом запросе: бэкенд обходит RLS."""

import datetime as dt
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.db.models import Project, Report, Video


def _like_pattern(query: str) -> str:
    """Шаблон поиска по подстроке; спецсимволы LIKE экранируются."""
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def list_projects(
    db: Session, user_id: uuid.UUID, *, limit: int, offset: int, query: str | None = None
) -> Sequence[Project]:
    statement = select(Project).where(Project.user_id == user_id, Project.deleted_at.is_(None))
    if query and query.strip():
        statement = statement.where(Project.title.ilike(_like_pattern(query.strip()), escape="\\"))
    statement = (
        statement.order_by(Project.created_at.desc(), Project.id).limit(limit).offset(offset)
    )
    return db.scalars(statement).all()


@dataclass
class ProjectSummary:
    score: int | None = None
    verdict: str | None = None
    checked_at: dt.datetime | None = None
    cover_path: str | None = None


def project_summaries(
    db: Session, user_id: uuid.UUID, project_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, ProjectSummary]:
    """Балл последней проверенной версии и обложка каждого проекта — одним запросом.

    Обложка — у самой новой версии, у которой она есть: новая версия без кадра (ошибка
    ffmpeg) не прячет обложку прежней.
    """
    if not project_ids:
        return {}
    rows = db.execute(
        select(
            Video.project_id,
            Video.cover_path,
            Report.score,
            Report.verdict,
            Report.created_at,
        )
        .outerjoin(Report, and_(Report.video_id == Video.id, Report.user_id == user_id))
        .where(
            Video.user_id == user_id,
            Video.project_id.in_(project_ids),
            Video.deleted_at.is_(None),
        )
        .order_by(Video.project_id, Video.version_number.desc(), Report.created_at.desc())
    ).all()
    summaries: dict[uuid.UUID, ProjectSummary] = {}
    for project_id, cover_path, score, verdict, created_at in rows:
        summary = summaries.setdefault(project_id, ProjectSummary())
        if summary.checked_at is None and created_at is not None:
            summary.score, summary.verdict, summary.checked_at = score, verdict, created_at
        if summary.cover_path is None and cover_path is not None:
            summary.cover_path = cover_path
    return summaries


def get_project(db: Session, user_id: uuid.UUID, project_id: uuid.UUID) -> Project | None:
    """Возвращает проект, только если он принадлежит пользователю и не удалён."""
    statement = select(Project).where(
        Project.id == project_id,
        Project.user_id == user_id,
        Project.deleted_at.is_(None),
    )
    return db.scalars(statement).one_or_none()
