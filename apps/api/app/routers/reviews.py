"""Проверка ролика: запуск кнопкой «Проверить», статус для опроса, отчёт, плеер, маркеры."""

import uuid
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Response, status

from app.core.locale import RequestLocale
from app.core.plans import get_plans
from app.core.processing_config import get_processing_config
from app.core.security import CurrentUser
from app.db.session import DbSession, read_without_transaction
from app.routers.uploads import StorageDep
from app.schemas.processing import PlaybackOut, ProjectStatusOut, ReportOut
from app.schemas.versions import CreateVersionRequest, VersionListOut
from app.services import jobs as jobs_service
from app.services import reports as reports_service
from app.services import versions as versions_service

router = APIRouter(prefix="/projects", tags=["reviews"])

ClockDep = Annotated[jobs_service.Clock, Depends(jobs_service.get_clock)]


@router.post("/{project_id}/review", status_code=status.HTTP_202_ACCEPTED)
def start_review(
    project_id: uuid.UUID,
    user: CurrentUser,
    db: DbSession,
    clock: ClockDep,
    locale: RequestLocale,
) -> ProjectStatusOut:
    """Ставит проверку в очередь. Повторное нажатие возвращает уже поставленную задачу."""
    jobs_service.enqueue_review(db, user, get_plans(), project_id, report_language=locale)
    return jobs_service.project_status(db, user.id, project_id, now=clock, report_language=locale)


@router.get("/{project_id}/status")
def get_status(
    project_id: uuid.UUID,
    user: CurrentUser,
    db: DbSession,
    clock: ClockDep,
    locale: RequestLocale,
) -> ProjectStatusOut:
    """Статус для экрана обработки: фронтенд опрашивает раз в 4 секунды."""
    read_without_transaction(db)
    return jobs_service.project_status(db, user.id, project_id, now=clock, report_language=locale)


VideoQuery = Annotated[uuid.UUID | None, Query(description="версия; по умолчанию последняя")]


@router.get("/{project_id}/report")
def get_report(
    project_id: uuid.UUID,
    user: CurrentUser,
    db: DbSession,
    locale: RequestLocale,
    video_id: VideoQuery = None,
) -> ReportOut:
    return reports_service.get_report(db, user.id, project_id, video_id, locale)


@router.get("/{project_id}/playback")
def get_playback(
    project_id: uuid.UUID,
    user: CurrentUser,
    db: DbSession,
    storage: StorageDep,
    video_id: VideoQuery = None,
) -> PlaybackOut:
    """Временная ссылка на исходник для плеера. После удаления исходника — 410."""
    return reports_service.playback_url(
        db, storage, get_processing_config().playback, user.id, project_id, video_id
    )


def csv_response(body: str, filename: str) -> Response:
    return Response(
        content=body.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
            "Cache-Control": "no-store",
        },
    )


@router.get(
    "/{project_id}/report/markers.csv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}, "description": "Маркеры CSV"}},
)
def get_markers(
    project_id: uuid.UUID,
    user: CurrentUser,
    db: DbSession,
    locale: RequestLocale,
    video_id: VideoQuery = None,
) -> Response:
    body = reports_service.markers_csv(db, user.id, project_id, video_id, locale)
    return csv_response(body, f"preflight-markers-{project_id}.csv")


@router.post("/{project_id}/versions", status_code=status.HTTP_201_CREATED)
def create_version(
    project_id: uuid.UUID,
    request: CreateVersionRequest,
    user: CurrentUser,
    db: DbSession,
    storage: StorageDep,
) -> VersionListOut:
    """Регистрирует исправленную версию (файл уже загружен по подписанной ссылке)."""
    versions_service.create_version(db, storage, get_plans(), user, project_id, request)
    return versions_service.list_versions(db, user.id, project_id)


@router.get("/{project_id}/versions")
def list_versions(project_id: uuid.UUID, user: CurrentUser, db: DbSession) -> VersionListOut:
    return versions_service.list_versions(db, user.id, project_id)
