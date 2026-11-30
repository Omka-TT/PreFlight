"""«Календарь»: контент-план публикаций (свои пункты, user_id из токена; чужой — 404)."""

import datetime as dt
import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.core.processing_config import get_processing_config
from app.core.security import CurrentUser
from app.db.models import Project, ScheduledPost
from app.db.session import DbSession
from app.routers.uploads import CoverStorageDep
from app.schemas.calendar import CalendarOut, PostIn, PostOut, PostPatch
from app.services import calendar as calendar_service
from app.services import projects as projects_service
from app.services.covers import sign_covers

router = APIRouter(prefix="/calendar", tags=["calendar"])

DateQuery = Annotated[dt.date, Query(alias="from")]


def _render(
    db: DbSession,
    user_id: uuid.UUID,
    posts: list[ScheduledPost],
    projects: dict[uuid.UUID, Project],
    covers: CoverStorageDep,
) -> list[PostOut]:
    summaries = projects_service.project_summaries(db, user_id, list(projects))
    paths = [s.cover_path for s in summaries.values() if s.cover_path is not None]
    # Соединение с базой на время запроса к хранилищу не держим.
    db.commit()
    urls = sign_covers(covers, paths, get_processing_config().cover.url_ttl_sec)
    return calendar_service.render_items(posts, projects, summaries, urls)


def _one(db: DbSession, user_id: uuid.UUID, post_id: uuid.UUID, covers: CoverStorageDep) -> PostOut:
    posts, projects = calendar_service.one_post(db, user_id, post_id)
    return _render(db, user_id, posts, projects, covers)[0]


@router.get("")
def read_calendar(
    user: CurrentUser,
    db: DbSession,
    covers: CoverStorageDep,
    date_from: DateQuery,
    to: Annotated[dt.date, Query()],
) -> CalendarOut:
    """Пункты плана за период (до 62 дней) с баллом и обложкой проекта."""
    posts, projects = calendar_service.list_posts(db, user.id, date_from, to)
    items = _render(db, user.id, posts, projects, covers)
    return CalendarOut(date_from=date_from, date_to=to, items=items)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_post(
    request: PostIn, user: CurrentUser, db: DbSession, covers: CoverStorageDep
) -> PostOut:
    """Новый пункт: свой проект или идея на дату."""
    post = calendar_service.create_post(db, user.id, request)
    return _one(db, user.id, post.id, covers)


@router.patch("/{post_id}")
def update_post(
    post_id: uuid.UUID,
    request: PostPatch,
    user: CurrentUser,
    db: DbSession,
    covers: CoverStorageDep,
) -> PostOut:
    """Перенос на другую дату, смена статуса, платформы, проекта или текста."""
    calendar_service.update_post(db, user.id, post_id, request)
    return _one(db, user.id, post_id, covers)


@router.delete("/{post_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_post(post_id: uuid.UUID, user: CurrentUser, db: DbSession) -> Response:
    calendar_service.delete_post(db, user.id, post_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
