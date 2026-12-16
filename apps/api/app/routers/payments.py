"""Оплата по QR: платёж, чек, «Я оплатил», статус; вебхук Telegram для кнопок админа."""

import datetime as dt
import hmac
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status

from app.core.config import ConfigurationError, get_settings
from app.core.plans import DEFAULT_OFFER, OFFER_KEYS, OfferKey, PlansConfig, get_plans
from app.core.security import CurrentUser
from app.db.models import Payment
from app.db.session import DbSession
from app.schemas.billing import (
    AccessOut,
    BillingOut,
    OfferOut,
    OpenPaymentRequest,
    PaymentOut,
    ReceiptUploadOut,
    ReceiptUploadRequest,
    SubmitPaymentRequest,
)
from app.services import billing as billing_service
from app.services import jobs as jobs_service
from app.services.billing import BillingError, ReceiptStorage
from app.services.storage import get_receipt_storage
from app.services.telegram import Telegram, get_telegram

router = APIRouter(tags=["billing"])

ClockDep = Annotated[jobs_service.Clock, Depends(jobs_service.get_clock)]
ReceiptStorageDep = Annotated[ReceiptStorage, Depends(get_receipt_storage)]
NOT_CONFIGURED = "Оплата временно недоступна. Напиши в поддержку"


def _telegram() -> Telegram:
    """Бот не настроен (нет токена в .env работающего API) — понятный 503, а не 500."""
    try:
        return get_telegram()
    except ConfigurationError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, NOT_CONFIGURED) from exc


TelegramDep = Annotated[Telegram, Depends(_telegram)]


def _payment_out(payment: Payment, now: dt.datetime) -> PaymentOut:
    return PaymentOut(
        id=payment.id,
        payment_code=payment.payment_code,
        amount=float(payment.amount),
        currency=payment.currency,
        days=payment.days,
        reviews=payment.reviews,
        plan=payment.plan,
        status=payment.status,
        submitted=billing_service.is_submitted(payment),
        delivery=billing_service.delivery_state(payment, now),
        has_receipt=payment.receipt_path is not None,
        created_at=payment.created_at,
        decided_at=payment.decided_at,
    )


def _fail(exc: BillingError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.message)


def _admin_chat_id() -> int:
    chat_id = get_settings().telegram_admin_chat_id
    if chat_id is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, NOT_CONFIGURED)
    return chat_id


def _offer_out(plans: PlansConfig, key: OfferKey) -> OfferOut:
    offer = plans.billing.offers[key]
    return OfferOut(
        key=key,
        plan=offer.plan,
        price=offer.price,
        currency=offer.currency,
        days=offer.days,
        reviews=offer.reviews,
        reviews_every_days=offer.reviews_every_days,
        max_video_sec=plans.billing.paid_max_video_sec,
        max_file_mb=plans.upload.max_file_mb("review"),
        free_max_file_mb=plans.billing.free.max_file_mb,
        coach_messages=plans.limits_for(offer.plan).coach_messages,
        free_reviews=plans.billing.free.reviews_lifetime,
        free_max_video_sec=plans.billing.free.max_video_sec,
        free_coach_messages=plans.limits_for("free").coach_messages,
    )


@router.get("/billing")
def read_billing(user: CurrentUser, db: DbSession, clock: ClockDep) -> BillingOut:
    """Предложение, текущий доступ и платёж «на проверке» (если есть)."""
    plans = get_plans()
    now = clock()
    summary = billing_service.access_summary(db, user.id, now)
    pending = billing_service.pending_payment(db, user.id)
    offers = [_offer_out(plans, key) for key in OFFER_KEYS]
    return BillingOut(
        offer=_offer_out(plans, DEFAULT_OFFER),
        offers=offers,
        access=AccessOut(
            active=summary.active,
            ends_at=summary.ends_at,
            reviews_left=summary.reviews_left,
            reviews_limit=summary.reviews_limit,
            plan=summary.plan,
        ),
        payment=_payment_out(pending, now) if pending is not None else None,
    )


@router.post("/payments")
def open_payment(
    user: CurrentUser, db: DbSession, clock: ClockDep, request: OpenPaymentRequest | None = None
) -> PaymentOut:
    """Платёж «на проверке» по выбранному тарифу (без тела — Creator) с кодом для комментария
    к переводу. Повтор вернёт тот же, если он совпадает с предложением целиком; иначе —
    новый платёж с новым кодом. Цену берёт сервер из plans.yaml, не из запроса."""
    offer = request.offer if request is not None else DEFAULT_OFFER
    # Без поля replaces (старый клиент) — без проверки, какой платёж заменяется.
    replaces = (
        request.replaces
        if request is not None and "replaces" in request.model_fields_set
        else billing_service.ANY_PENDING
    )
    now = clock()
    try:
        payment = billing_service.open_payment(db, user.id, get_plans(), offer, now, replaces)
        return _payment_out(payment, now)
    except BillingError as exc:
        raise _fail(exc) from exc


@router.get("/payments/{payment_id}")
def read_payment(
    payment_id: uuid.UUID, user: CurrentUser, db: DbSession, clock: ClockDep
) -> PaymentOut:
    try:
        return _payment_out(billing_service.get_own_payment(db, user.id, payment_id), clock())
    except BillingError as exc:
        raise _fail(exc) from exc


@router.post("/payments/{payment_id}/receipt")
def receipt_upload(
    payment_id: uuid.UUID,
    request: ReceiptUploadRequest,
    user: CurrentUser,
    db: DbSession,
    storage: ReceiptStorageDep,
) -> ReceiptUploadOut:
    """Подписанная ссылка на загрузку чека (путь формирует бэкенд)."""
    try:
        url = billing_service.receipt_upload_url(
            db, storage, get_plans(), user.id, payment_id, request.content_type, request.size_bytes
        )
    except BillingError as exc:
        raise _fail(exc) from exc
    return ReceiptUploadOut(upload_url=url)


@router.post("/payments/{payment_id}/submit")
def submit_payment(
    payment_id: uuid.UUID,
    user: CurrentUser,
    db: DbSession,
    storage: ReceiptStorageDep,
    telegram: TelegramDep,
    clock: ClockDep,
    request: SubmitPaymentRequest | None = None,
) -> PaymentOut:
    """«Я оплатил»: сообщение админу в Telegram с чеком и кнопками."""
    chat_id = _admin_chat_id()
    now = clock()
    resend = request.resend if request is not None else False
    try:
        payment = billing_service.submit(
            db, storage, telegram, get_plans(), chat_id, user.id, payment_id, now, resend=resend
        )
    except BillingError as exc:
        raise _fail(exc) from exc
    return _payment_out(payment, now)


@router.post("/telegram/webhook")
async def telegram_webhook(
    request: Request,
    db: DbSession,
    telegram: TelegramDep,
    clock: ClockDep,
    secret: Annotated[str | None, Header(alias="X-Telegram-Bot-Api-Secret-Token")] = None,
) -> dict[str, bool]:
    """Нажатия «Подтвердить» / «Отклонить». Без верного секрета — 401; чужие нажатия
    отклоняются внутри (handle_update проверяет отправителя)."""
    settings = get_settings()
    expected = settings.telegram_webhook_secret
    if (
        expected is None
        or secret is None
        or not hmac.compare_digest(secret.encode(), expected.get_secret_value().encode())
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Неверный секрет")
    chat_id = _admin_chat_id()
    body: Any = await request.json()
    if isinstance(body, dict):
        billing_service.handle_update(db, telegram, chat_id, body, clock())
    # Telegram повторяет запрос при ответе не 200: отвечаем 200 и на непонятные обновления.
    return {"ok": True}
