"""Публичная страница отчёта по ссылке: без входа, только чтение, с ограничением частоты."""

from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from app.core.errors import ServiceError
from app.core.locale import RequestLocale
from app.core.plans import get_plans
from app.core.rate_limit import RateLimiter
from app.db.session import DbSession
from app.routers.reviews import csv_response
from app.schemas.versions import PublicOfferOut, PublicPlansOut, PublicReportOut
from app.services import jobs as jobs_service
from app.services import shares as shares_service

router = APIRouter(prefix="/public", tags=["public"])

PUBLIC_REQUESTS_PER_MINUTE = 60

ClockDep = Annotated[jobs_service.Clock, Depends(jobs_service.get_clock)]


@lru_cache
def get_public_limiter() -> RateLimiter:
    return RateLimiter(limit=PUBLIC_REQUESTS_PER_MINUTE, window_sec=60)


def _check_rate(request: Request, limiter: RateLimiter) -> None:
    client = request.client.host if request.client else "unknown"
    if not limiter.allow(client):
        raise ServiceError(429, "Слишком много запросов. Подожди минуту")


LimiterDep = Annotated[RateLimiter, Depends(get_public_limiter)]


@router.get("/reports/{token}")
def public_report(
    token: str,
    request: Request,
    db: DbSession,
    clock: ClockDep,
    limiter: LimiterDep,
    locale: RequestLocale,
) -> PublicReportOut:
    """Отчёт по публичной ссылке. Неверная, просроченная и отозванная ссылка — 404."""
    _check_rate(request, limiter)
    return shares_service.public_report(db, token, now=clock(), locale=locale)


@router.get(
    "/reports/{token}/markers.csv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}, "description": "Маркеры CSV"}},
)
def public_markers(
    token: str,
    request: Request,
    db: DbSession,
    clock: ClockDep,
    limiter: LimiterDep,
    locale: RequestLocale,
) -> Response:
    _check_rate(request, limiter)
    return csv_response(
        shares_service.public_markers(db, token, now=clock(), locale=locale),
        "preflight-markers.csv",
    )


@router.get("/plans")
def public_plans(response: Response) -> PublicPlansOut:
    """Цена и лимиты для лендинга — из config/plans.yaml, без входа и без базы."""
    plans = get_plans()
    billing = plans.billing
    response.headers["Cache-Control"] = "public, max-age=300"
    return PublicPlansOut(
        price=billing.offer.price,
        currency=billing.offer.currency,
        days=billing.offer.days,
        paid_reviews=billing.offer.reviews,
        paid_reviews_every_days=billing.offer.reviews_every_days,
        paid_max_video_sec=billing.paid_max_video_sec,
        paid_coach_messages=plans.plans[billing.offer.plan].coach_messages,
        free_reviews=billing.free.reviews_lifetime,
        free_max_video_sec=billing.free.max_video_sec,
        free_max_file_mb=billing.free.max_file_mb,
        free_coach_messages=plans.plans["free"].coach_messages,
        offers=[
            PublicOfferOut(
                key=key,
                plan=offer.plan,
                price=offer.price,
                currency=offer.currency,
                days=offer.days,
                reviews=offer.reviews,
                reviews_every_days=offer.reviews_every_days,
                max_video_sec=billing.paid_max_video_sec,
                max_file_mb=plans.upload.max_file_mb("review"),
                coach_messages=plans.plans[offer.plan].coach_messages,
            )
            for key, offer in billing.offers.items()
        ],
    )
