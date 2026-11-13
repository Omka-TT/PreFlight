import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response, status

from app.core.plans import get_plans
from app.core.security import CurrentUser
from app.db.session import DbSession
from app.routers.uploads import StorageDep
from app.schemas.project import CreateProjectRequest, ProjectListResponse, ProjectOut
from app.services import projects as projects_service
from app.services import uploads as uploads_service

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
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> ProjectListResponse:
    """Проекты текущего пользователя, новые сверху. q ищет по названию."""
    rows = projects_service.list_projects(db, user.id, limit=limit, offset=offset, query=q)
    return ProjectListResponse(items=[ProjectOut.model_validate(row) for row in rows])


@router.get("/{project_id}")
def get_project(project_id: uuid.UUID, user: CurrentUser, db: DbSession) -> ProjectOut:
    project = projects_service.get_project(db, user.id, project_id)
    if project is None:
        # Чужой проект неотличим от несуществующего: не раскрываем, что такой id есть.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=NOT_FOUND_DETAIL)
    return ProjectOut.model_validate(project)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: uuid.UUID, user: CurrentUser, db: DbSession, storage: StorageDep
) -> Response:
    """Удаляет проект владельца вместе с загруженными файлами."""
    if not uploads_service.delete_project(db, storage, user.id, project_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=NOT_FOUND_DETAIL)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
