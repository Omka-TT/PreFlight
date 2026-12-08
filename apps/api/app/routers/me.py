import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.core.config import limits_disabled
from app.core.locale import as_locale
from app.core.plans import PLAN_NAMES, PlanName, PlansConfig, get_plans
from app.core.security import CurrentUser
from app.db.session import DbSession
from app.routers.uploads import CoverStorageDep, StorageDep
from app.schemas.brand import BrandProfileIn, BrandProfileOut
from app.schemas.me import (
    ChecksOut,
    ConsentRequest,
    DeleteDataRequest,
    DeleteDataResponse,
    DisplayNameRequest,
    InterestRequest,
    InterestResponse,
    LocaleRequest,
    MeResponse,
    OnboardingRequest,
    UploadLimitsOut,
    UpsellActionRequest,
    UpsellOut,
    UpsellResponse,
    UsageOut,
)
from app.services import brand as brand_service
from app.services import entitlements
from app.services import interest as interest_service
from app.services import jobs as jobs_service
from app.services import onboarding as onboarding_service
from app.services import usage as usage_service
from app.services.account import AuthAdmin, DataDeletionFailed, delete_all_data, get_auth_admin
from app.services.profiles import current_period, get_minutes_used, get_or_create_profile
from app.services.storage import CoverStorage, get_receipt_storage

router = APIRouter(tags=["me"])


def _plan_name(value: str) -> PlanName:
    for name in PLAN_NAMES:
        if name == value:
            return name
    return "free"


def _checks(ent: entitlements.Entitlement, plans: PlansConfig) -> ChecksOut:
    return ChecksOut(
        free_total=ent.free_total,
        free_left=ent.free_left,
        paid_active=ent.paid_active,
        paid_left=ent.paid_left,
        paid_limit=ent.paid_limit,
        paid_ends_at=ent.paid_ends_at,
        available=ent.available,
        free_max_video_sec=plans.billing.free.max_video_sec,
        paid_max_video_sec=plans.billing.paid_max_video_sec,
    )


@router.get("/me")
def read_me(user: CurrentUser, db: DbSession) -> MeResponse:
    """Профиль текущего пользователя, тариф и расход минут за месяц."""
    profile = get_or_create_profile(db, user.id, user.email)
    now = jobs_service.utc_now()
    period = current_period()
    plans = get_plans()
    ent = entitlements.entitlement(db, user.id, profile.email or user.email, plans, now)
    # Тариф — оплаченный, пока действует период, иначе из профиля (как effective_plan).
    plan = _plan_name(ent.paid_plan or profile.plan)
    return MeResponse(
        id=profile.id,
        email=profile.email,
        display_name=profile.display_name,
        locale=as_locale(profile.locale),
        plan=plan,
        onboarding_completed=profile.onboarding_completed,
        terms_accepted=profile.terms_accepted_at is not None,
        usage=UsageOut(
            period=period,
            minutes_used=float(get_minutes_used(db, user.id, period)),
            minutes_limit=plans.limits_for(plan).minutes_per_month,
        ),
        checks=_checks(ent, plans),
        upload_limits=UploadLimitsOut(
            review_max_file_mb=entitlements.file_limit_mb(ent, plans, "review"),
            clipping_max_file_mb=entitlements.file_limit_mb(ent, plans, "clipping"),
            paid_max_file_mb=plans.upload.max_file_mb("review"),
            allowed_content_types=list(plans.upload.allowed_content_types),
        ),
        limits_disabled=limits_disabled(),
    )


ClockDep = Annotated[jobs_service.Clock, Depends(jobs_service.get_clock)]


@router.post("/me/consent", status_code=status.HTTP_204_NO_CONTENT)
def accept_consent(
    request: ConsentRequest, user: CurrentUser, db: DbSession, clock: ClockDep
) -> Response:
    """Галочка согласия при регистрации по почте: дата первого согласия в профиле."""
    onboarding_service.accept_terms(db, user.id, user.email, clock())
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/me/onboarding", status_code=status.HTTP_204_NO_CONTENT)
def complete_onboarding(
    request: OnboardingRequest, user: CurrentUser, db: DbSession, clock: ClockDep
) -> Response:
    """Согласие и ответы трёх шагов (платформа, ниша, цель) — в профиль и заметки тренера."""
    onboarding_service.complete_onboarding(db, user.id, user.email, request, clock())
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/me/locale", status_code=status.HTTP_204_NO_CONTENT)
def update_locale(request: LocaleRequest, user: CurrentUser, db: DbSession) -> Response:
    """Язык интерфейса, разборов и тренера (свой профиль: user_id из токена)."""
    profile = get_or_create_profile(db, user.id, user.email)
    profile.locale = request.locale
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me/brand")
def read_brand(user: CurrentUser, db: DbSession) -> BrandProfileOut:
    """Профиль канала («Бренд»): свой, user_id из токена. Нет строки — пустой профиль."""
    return brand_service.brand_out(brand_service.get_brand(db, user.id))


@router.put("/me/brand")
def update_brand(request: BrandProfileIn, user: CurrentUser, db: DbSession) -> BrandProfileOut:
    """Профиль канала целиком. Учитывается в следующих разборах и в тренере."""
    return brand_service.save_brand(db, user.id, request)


@router.put("/me/name")
def update_display_name(
    request: DisplayNameRequest, user: CurrentUser, db: DbSession
) -> DisplayNameRequest:
    """Как обращаться к пользователю (только своё имя: user_id из токена)."""
    name = onboarding_service.set_display_name(db, user.id, user.email, request.display_name)
    return DisplayNameRequest(display_name=name)


@router.get("/me/upsell")
def read_upsell(user: CurrentUser, db: DbSession, clock: ClockDep) -> UpsellResponse:
    """Следующая подсказка о тарифе (каждая показывается один раз)."""
    event = usage_service.next_upsell(db, user.id, clock())
    if event is None:
        return UpsellResponse(upsell=None)
    delta = (event.context or {}).get("delta")
    return UpsellResponse(
        upsell=UpsellOut(
            id=event.id,
            kind=event.kind,
            delta=float(delta) if isinstance(delta, (int, float)) else None,
        )
    )


@router.post("/me/upsell/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
def mark_upsell(
    event_id: uuid.UUID,
    request: UpsellActionRequest,
    user: CurrentUser,
    db: DbSession,
    clock: ClockDep,
) -> Response:
    """Показана, закрыта или нажата. Чужая подсказка — 404."""
    if not usage_service.mark_upsell(db, user.id, event_id, request.action, clock()):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Подсказка не найдена")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me/interest")
def read_interest(user: CurrentUser, db: DbSession) -> InterestResponse:
    """Разделы, о запуске которых пользователь просил сообщить."""
    return InterestResponse(features=interest_service.list_interest(db, user.id))


@router.post("/me/interest")
def add_interest(request: InterestRequest, user: CurrentUser, db: DbSession) -> InterestResponse:
    """«Хочу, сообщите»: повторное нажатие ничего не добавляет."""
    interest_service.add_interest(db, user.id, request.feature)
    return InterestResponse(features=interest_service.list_interest(db, user.id))


AuthAdminDep = Annotated[AuthAdmin, Depends(get_auth_admin)]
ReceiptStorageDep = Annotated[CoverStorage, Depends(get_receipt_storage)]

DELETE_FAILED_DETAIL = (
    "Не удалось удалить данные: хранилище не ответило. Попробуй ещё раз через минуту"
)
ACCOUNT_FAILED_DETAIL = (
    "Данные удалены, но аккаунт удалить не удалось. Попробуй ещё раз через минуту"
)


@router.post("/me/delete-data")
def delete_my_data(
    request: DeleteDataRequest,
    user: CurrentUser,
    db: DbSession,
    storage: StorageDep,
    covers: CoverStorageDep,
    auth_admin: AuthAdminDep,
    receipts: ReceiptStorageDep,
) -> DeleteDataResponse:
    """Удаляет все данные пользователя, по желанию — и аккаунт. Повтор безопасен."""
    try:
        summary = delete_all_data(db, storage, covers, user.id, receipts)
    except DataDeletionFailed as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, DELETE_FAILED_DETAIL) from exc
    if request.delete_account:
        try:
            auth_admin.delete_user(user.id)
        except DataDeletionFailed as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, ACCOUNT_FAILED_DETAIL) from exc
    return DeleteDataResponse(
        projects=summary.projects,
        files=summary.files,
        account_deleted=request.delete_account,
    )
