from fastapi import APIRouter

from app.core.config import limits_disabled
from app.core.plans import PLAN_NAMES, PlanName, get_plans
from app.core.security import CurrentUser
from app.db.session import DbSession
from app.schemas.me import (
    InterestRequest,
    InterestResponse,
    MeResponse,
    UploadLimitsOut,
    UsageOut,
)
from app.services import interest as interest_service
from app.services.profiles import current_period, get_minutes_used, get_or_create_profile

router = APIRouter(tags=["me"])


def _plan_name(value: str) -> PlanName:
    for name in PLAN_NAMES:
        if name == value:
            return name
    return "free"


@router.get("/me")
def read_me(user: CurrentUser, db: DbSession) -> MeResponse:
    """Профиль текущего пользователя, тариф и расход минут за месяц."""
    profile = get_or_create_profile(db, user.id, user.email)
    plan = _plan_name(profile.plan)
    period = current_period()
    plans = get_plans()
    return MeResponse(
        id=profile.id,
        email=profile.email,
        plan=plan,
        onboarding_completed=profile.onboarding_completed,
        usage=UsageOut(
            period=period,
            minutes_used=float(get_minutes_used(db, user.id, period)),
            minutes_limit=plans.limits_for(plan).minutes_per_month,
        ),
        upload_limits=UploadLimitsOut(
            review_max_file_mb=plans.upload.max_file_mb("review"),
            clipping_max_file_mb=plans.upload.max_file_mb("clipping"),
            allowed_content_types=list(plans.upload.allowed_content_types),
        ),
        limits_disabled=limits_disabled(),
    )


@router.get("/me/interest")
def read_interest(user: CurrentUser, db: DbSession) -> InterestResponse:
    """Разделы, о запуске которых пользователь просил сообщить."""
    return InterestResponse(features=interest_service.list_interest(db, user.id))


@router.post("/me/interest")
def add_interest(request: InterestRequest, user: CurrentUser, db: DbSession) -> InterestResponse:
    """«Хочу, сообщите»: повторное нажатие ничего не добавляет."""
    interest_service.add_interest(db, user.id, request.feature)
    return InterestResponse(features=interest_service.list_interest(db, user.id))
