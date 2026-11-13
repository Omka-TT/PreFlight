import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app.core.security import CurrentUser
from app.db.session import DbSession
from app.schemas.project import ProjectListResponse, ProjectOut
from app.services import projects as projects_service

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("")
def list_projects(
    user: CurrentUser,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ProjectListResponse:
    """Проекты текущего пользователя, новые сверху."""
    rows = projects_service.list_projects(db, user.id, limit=limit, offset=offset)
    return ProjectListResponse(items=[ProjectOut.model_validate(row) for row in rows])


@router.get("/{project_id}")
def get_project(project_id: uuid.UUID, user: CurrentUser, db: DbSession) -> ProjectOut:
    project = projects_service.get_project(db, user.id, project_id)
    if project is None:
        # Чужой проект неотличим от несуществующего: не раскрываем, что такой id есть.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Проект не найден")
    return ProjectOut.model_validate(project)
