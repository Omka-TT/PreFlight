"""Контент-план («Календарь», 30.11.2026): пункты на дату — проект или идея.

Владелец проверяется в каждом запросе: пункт и проект — только свои, чужой — 404 (как
во всём API). Балл и обложка проекта — те же, что в списке проектов (project_summaries).
"""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import ServiceError
from app.db.models import Project, ScheduledPost
from app.schemas.calendar import (
    MAX_RANGE_DAYS,
    PostIn,
    PostOut,
    PostPatch,
    PostProject,
)
from app.services import projects as projects_service

NOT_FOUND = "Запись в календаре не найдена"
PROJECT_NOT_FOUND = "Проект не найден"
RANGE_INVALID = f"Период календаря — от 1 до {MAX_RANGE_DAYS} дней"
SUBJECT_REQUIRED = "Выбери проект или напиши идею"
# Потолок пунктов плана на пользователя (аудит 01.12.2026): защита от засорения базы
# скриптом или залипшей кнопкой. Живому автору столько не нужно.
MAX_POSTS = 2000
TOO_MANY = "В календаре слишком много записей. Удали старые и попробуй снова"


def _own_post(db: Session, user_id: uuid.UUID, post_id: uuid.UUID) -> ScheduledPost:
    post = db.scalar(
        select(ScheduledPost).where(ScheduledPost.id == post_id, ScheduledPost.user_id == user_id)
    )
    if post is None:
        raise ServiceError(404, NOT_FOUND)
    return post


def _check_project(db: Session, user_id: uuid.UUID, project_id: uuid.UUID | None) -> None:
    if project_id is not None and projects_service.get_project(db, user_id, project_id) is None:
        raise ServiceError(404, PROJECT_NOT_FOUND)


def list_posts(
    db: Session, user_id: uuid.UUID, date_from: dt.date, date_to: dt.date
) -> tuple[list[ScheduledPost], dict[uuid.UUID, Project]]:
    days = (date_to - date_from).days + 1
    if days < 1 or days > MAX_RANGE_DAYS:
        raise ServiceError(422, RANGE_INVALID)
    posts = list(
        db.scalars(
            select(ScheduledPost)
            .where(
                ScheduledPost.user_id == user_id,
                ScheduledPost.planned_date >= date_from,
                ScheduledPost.planned_date <= date_to,
            )
            .order_by(
                ScheduledPost.planned_date,
                ScheduledPost.planned_time.is_(None),
                ScheduledPost.planned_time,
                ScheduledPost.created_at,
            )
        )
    )
    return posts, _projects_of(db, user_id, posts)


def _projects_of(
    db: Session, user_id: uuid.UUID, posts: list[ScheduledPost]
) -> dict[uuid.UUID, Project]:
    project_ids = {post.project_id for post in posts if post.project_id is not None}
    if not project_ids:
        return {}
    return {
        project.id: project
        for project in db.scalars(
            select(Project).where(
                Project.user_id == user_id,
                Project.id.in_(project_ids),
                Project.deleted_at.is_(None),
            )
        )
    }


def one_post(
    db: Session, user_id: uuid.UUID, post_id: uuid.UUID
) -> tuple[list[ScheduledPost], dict[uuid.UUID, Project]]:
    posts = [_own_post(db, user_id, post_id)]
    return posts, _projects_of(db, user_id, posts)


def create_post(db: Session, user_id: uuid.UUID, request: PostIn) -> ScheduledPost:
    _check_project(db, user_id, request.project_id)
    total = db.scalar(
        select(func.count()).select_from(ScheduledPost).where(ScheduledPost.user_id == user_id)
    )
    if (total or 0) >= MAX_POSTS:
        raise ServiceError(409, TOO_MANY)
    post = ScheduledPost(user_id=user_id, **request.model_dump())
    db.add(post)
    db.commit()
    return post


def update_post(
    db: Session, user_id: uuid.UUID, post_id: uuid.UUID, request: PostPatch
) -> ScheduledPost:
    post = _own_post(db, user_id, post_id)
    changes: dict[str, Any] = request.model_dump(exclude_unset=True)
    for name in ("platform", "planned_date", "status", "title", "note"):
        if name in changes and changes[name] is None:
            # Обязательные поля не стираются: null — «не менять».
            changes.pop(name)
    if "project_id" in changes:
        _check_project(db, user_id, changes["project_id"])
    for name, value in changes.items():
        setattr(post, name, value)
    if post.project_id is None and not post.title.strip():
        db.rollback()
        raise ServiceError(422, SUBJECT_REQUIRED)
    db.commit()
    return post


def delete_post(db: Session, user_id: uuid.UUID, post_id: uuid.UUID) -> None:
    db.delete(_own_post(db, user_id, post_id))
    db.commit()


def post_out(
    post: ScheduledPost,
    project: Project | None,
    summary: projects_service.ProjectSummary | None,
    cover_url: str | None,
) -> PostOut:
    linked = None
    if project is not None:
        linked = PostProject(
            id=project.id,
            title=project.title,
            score=summary.score if summary else None,
            verdict=summary.verdict if summary else None,
            cover_url=cover_url,
        )
    return PostOut(
        id=post.id,
        project_id=project.id if project is not None else None,
        title=post.title,
        note=post.note,
        platform=post.platform,
        planned_date=post.planned_date,
        planned_time=post.planned_time,
        status=post.status,
        project=linked,
    )


def render_items(
    posts: list[ScheduledPost],
    projects: dict[uuid.UUID, Project],
    summaries: dict[uuid.UUID, projects_service.ProjectSummary],
    urls: dict[str, str],
) -> list[PostOut]:
    items = []
    for post in posts:
        project = projects.get(post.project_id) if post.project_id is not None else None
        summary = summaries.get(project.id) if project is not None else None
        path = summary.cover_path if summary is not None else None
        items.append(post_out(post, project, summary, urls.get(path) if path else None))
    return items
