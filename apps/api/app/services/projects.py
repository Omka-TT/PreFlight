"""Чтение проектов. Владелец проверяется в каждом запросе: бэкенд обходит RLS."""

import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Project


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


def get_project(db: Session, user_id: uuid.UUID, project_id: uuid.UUID) -> Project | None:
    """Возвращает проект, только если он принадлежит пользователю и не удалён."""
    statement = select(Project).where(
        Project.id == project_id,
        Project.user_id == user_id,
        Project.deleted_at.is_(None),
    )
    return db.scalars(statement).one_or_none()
