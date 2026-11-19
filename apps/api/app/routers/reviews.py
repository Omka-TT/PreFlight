"""Проверка ролика: запуск кнопкой «Проверить», статус для опроса, отчёт, плеер, маркеры."""

import uuid
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Response, status

from app.core.plans import get_plans
from app.core.processing_config import get_processing_config
from app.core.security import CurrentUser
from app.db.session import DbSession
from app.routers.uploads import StorageDep
from app.schemas.processing import PlaybackOut, ProjectStatusOut, ReportOut
from app.services import jobs as jobs_service
from app.services import reports as reports_service

router = APIRouter(prefix="/projects", tags=["reviews"])

ClockDep = Annotated[jobs_service.Clock, Depends(jobs_service.get_clock)]


@router.post("/{project_id}/review", status_code=status.HTTP_202_ACCEPTED)
def start_review(
    project_id: uuid.UUID, user: CurrentUser, db: DbSession, clock: ClockDep
) -> ProjectStatusOut:
    """Ставит проверку в очередь. Повторное нажатие возвращает уже поставленную задачу."""
    jobs_service.enqueue_review(db, user, get_plans(), project_id)
    return jobs_service.project_status(db, user.id, project_id, now=clock)


@router.get("/{project_id}/status")
def get_status(
    project_id: uuid.UUID, user: CurrentUser, db: DbSession, clock: ClockDep
) -> ProjectStatusOut:
    """Статус для экрана обработки: фронтенд опрашивает раз в 2 секунды."""
    return jobs_service.project_status(db, user.id, project_id, now=clock)


@router.get("/{project_id}/report")
def get_report(project_id: uuid.UUID, user: CurrentUser, db: DbSession) -> ReportOut:
    return reports_service.get_report(db, user.id, project_id)


@router.get("/{project_id}/playback")
def get_playback(
    project_id: uuid.UUID, user: CurrentUser, db: DbSession, storage: StorageDep
) -> PlaybackOut:
    """Временная ссылка на исходник для плеера. После удаления исходника — 410."""
    return reports_service.playback_url(
        db, storage, get_processing_config().playback, user.id, project_id
    )


@router.get(
    "/{project_id}/report/markers.csv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}, "description": "Маркеры CSV"}},
)
def get_markers(project_id: uuid.UUID, user: CurrentUser, db: DbSession) -> Response:
    body = reports_service.markers_csv(db, user.id, project_id)
    filename = f"preflight-markers-{project_id}.csv"
    return Response(
        content=body.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
            "Cache-Control": "no-store",
        },
    )
