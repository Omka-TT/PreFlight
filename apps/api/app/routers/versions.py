"""Сравнение версий, результаты публикации, публичные ссылки и личная точность (этап 7)."""

import datetime as dt
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.core.scoring_config import get_scoring_config
from app.core.security import CurrentUser
from app.db.session import DbSession
from app.schemas.versions import (
    AccuracyOut,
    CompareOut,
    CreatedShareOut,
    CreateShareRequest,
    ResultIn,
    ResultListOut,
    ResultOut,
    ShareListOut,
)
from app.services import compare as compare_service
from app.services import entitlements
from app.services import jobs as jobs_service
from app.services import results as results_service
from app.services import shares as shares_service

router = APIRouter(tags=["versions"])

ClockDep = Annotated[jobs_service.Clock, Depends(jobs_service.get_clock)]


@router.get("/projects/{project_id}/compare")
def compare(
    project_id: uuid.UUID,
    user: CurrentUser,
    db: DbSession,
    before: Annotated[uuid.UUID | None, Query(description="видео ранней версии")] = None,
    after: Annotated[uuid.UUID | None, Query(description="видео поздней версии")] = None,
) -> CompareOut:
    """Без параметров — две последние проверенные версии."""
    return compare_service.compare_versions(
        db, user, get_scoring_config(), project_id, before, after
    )


@router.get("/projects/{project_id}/results")
def list_results(project_id: uuid.UUID, user: CurrentUser, db: DbSession) -> ResultListOut:
    return results_service.list_results(db, user.id, project_id)


@router.put("/projects/{project_id}/results")
def save_result(
    project_id: uuid.UUID, request: ResultIn, user: CurrentUser, db: DbSession, clock: ClockDep
) -> ResultOut:
    """Просмотры после публикации. Одна запись на версию и платформу."""
    return results_service.save_result(db, user, project_id, request, now=clock())


@router.delete("/projects/{project_id}/results/{result_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_result(
    project_id: uuid.UUID, result_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> Response:
    results_service.delete_result(db, user.id, project_id, result_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/projects/{project_id}/shares")
def list_shares(
    project_id: uuid.UUID, user: CurrentUser, db: DbSession, clock: ClockDep
) -> ShareListOut:
    return shares_service.list_shares(db, user.id, project_id, now=clock())


@router.post("/projects/{project_id}/shares", status_code=status.HTTP_201_CREATED)
def create_share(
    project_id: uuid.UUID,
    request: CreateShareRequest,
    user: CurrentUser,
    db: DbSession,
    clock: ClockDep,
) -> CreatedShareOut:
    """Ссылка на отчёт только для чтения. Токен в ответе показывается один раз."""
    return shares_service.create_share(db, user, project_id, request, now=clock())


@router.delete("/projects/{project_id}/shares/{share_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_share(
    project_id: uuid.UUID, share_id: uuid.UUID, user: CurrentUser, db: DbSession, clock: ClockDep
) -> Response:
    shares_service.revoke_share(db, user.id, project_id, share_id, now=clock())
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me/accuracy")
def accuracy(user: CurrentUser, db: DbSession) -> AccuracyOut:
    """Личная точность: только по видео автора, с оплаченным доступом (иначе 402)."""
    entitlements.require_pro(db, user.id, "accuracy", dt.datetime.now(dt.UTC))
    return results_service.personal_accuracy(db, user.id, get_scoring_config())
