import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response, status

from app.core.plans import get_plans
from app.core.processing_config import get_processing_config
from app.core.security import CurrentUser
from app.db.session import DbSession
from app.routers.uploads import CoverStorageDep, StorageDep
from app.schemas.project import (
    CreateProjectRequest,
    ProjectListItem,
    ProjectListResponse,
    ProjectOut,
)
from app.services import projects as projects_service
from app.services import uploads as uploads_service
from app.services.covers import sign_covers

router = APIRouter(prefix="/projects", tags=["projects"])

NOT_FOUND_DETAIL = "Проект не найден"


@router.post("", status_code=status.HTTP_201_CREATED)
def create_project(
    request: CreateProjectRequest, user: CurrentUser, db: DbSession, storage: StorageDep
) -> ProjectOut:
    """Регистрирует проект из загруженного файла или ссылки YouTube."""
    project = uploads_service.create_project(db, storage, get_plans(), user, request)
    return ProjectOut.model_validate(project)


@router.get("")
def list_projects(
    user: CurrentUser,
    db: DbSession,
    covers: CoverStorageDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> ProjectListResponse:
    """Проекты текущего пользователя, новые сверху. q ищет по названию.

    У каждого — балл последней проверки и обложка: ссылки подписываются одним запросом.
    """
    rows = projects_service.list_projects(db, user.id, limit=limit, offset=offset, query=q)
    summaries = projects_service.project_summaries(db, user.id, [row.id for row in rows])
    paths = [s.cover_path for s in summaries.values() if s.cover_path is not None]
    # Соединение с базой на время запроса к хранилищу не держим.
    db.commit()
    urls = sign_covers(covers, paths, get_processing_config().cover.url_ttl_sec)
    items: list[ProjectListItem] = []
    for row in rows:
        summary = summaries.get(row.id, projects_service.ProjectSummary())
        base = ProjectOut.model_validate(row).model_dump()
        items.append(
            ProjectListItem(
                **base,
                score=summary.score,
                verdict=summary.verdict,
                checked_at=summary.checked_at,
                cover_url=urls.get(summary.cover_path) if summary.cover_path else None,
            )
        )
    return ProjectListResponse(items=items)


@router.get("/{project_id}")
def get_project(project_id: uuid.UUID, user: CurrentUser, db: DbSession) -> ProjectOut:
    project = projects_service.get_project(db, user.id, project_id)
    if project is None:
        # Чужой проект неотличим от несуществующего: не раскрываем, что такой id есть.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=NOT_FOUND_DETAIL)
    return ProjectOut.model_validate(project)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: uuid.UUID,
    user: CurrentUser,
    db: DbSession,
    storage: StorageDep,
    covers: CoverStorageDep,
) -> Response:
    """Удаляет проект владельца вместе с загруженными файлами и обложками всех версий."""
    if not uploads_service.delete_project(db, storage, user.id, project_id, covers):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=NOT_FOUND_DETAIL)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
