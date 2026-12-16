import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.plans import DEFAULT_OFFER, OfferKey


class OfferOut(BaseModel):
    """Что даёт оплата (из config/plans.yaml, billing.offers)."""

    # Предложение (creator, pro) и внутренний тариф (starter, pro).
    key: OfferKey
    plan: str
    price: int
    currency: str
    days: int
    reviews: int
    # Проверки обновляются каждые столько дней (30 — «в месяц»); None — reviews на весь срок.
    reviews_every_days: int | None
    max_video_sec: int
    # Размер файла с оплаченным доступом и бесплатно, МБ.
    max_file_mb: int
    free_max_file_mb: int
    # Сообщений тренеру за оплаченный период.
    coach_messages: int
    # Бесплатно: проверок за всё время и длина ролика.
    free_reviews: int
    free_max_video_sec: int
    # Бесплатно: сообщений тренеру за календарный месяц UTC.
    free_coach_messages: int


class AccessOut(BaseModel):
    active: bool
    # Тариф действующего периода (starter — Creator, pro — Pro); None — доступа нет.
    plan: str | None = None
    # Конец доступа с учётом уже оплаченных следующих периодов.
    ends_at: dt.datetime | None
    reviews_left: int
    reviews_limit: int


class PaymentOut(BaseModel):
    id: uuid.UUID
    payment_code: str
    amount: float
    currency: str
    days: int
    reviews: int
    plan: str
    status: Literal["pending", "approved", "rejected"]
    # Отправлен ли админу («Я оплатил» нажат и Telegram принял сообщение).
    submitted: bool
    # Доставка уведомления админу: не отправлено, отправляется, доставлено или неизвестно
    # (таймаут Telegram, сбой посреди отправки) — тогда «Отправить ещё раз» только явно.
    delivery: Literal["not_sent", "sending", "sent", "unknown"]
    has_receipt: bool
    created_at: dt.datetime
    decided_at: dt.datetime | None


class BillingOut(BaseModel):
    # Предложение по умолчанию (Creator) — для совместимости; все тарифы — в offers.
    offer: OfferOut
    offers: list[OfferOut]
    access: AccessOut
    # Платёж «на проверке» (черновик или отправленный), если есть.
    payment: PaymentOut | None


class OpenPaymentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    offer: OfferKey = DEFAULT_OFFER
    # Какой платёж «на проверке» клиент видел при выборе тарифа (null — никакого). Заменить
    # можно только его; иначе 409. Без поля (старый клиент) — проверки нет.
    replaces: uuid.UUID | None = None


class SubmitPaymentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Явная повторная отправка уведомления, когда доставка прошлого неизвестна.
    resend: bool = False


class ReceiptUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_type: str = Field(max_length=100)
    size_bytes: int = Field(gt=0)


class ReceiptUploadOut(BaseModel):
    upload_url: str
