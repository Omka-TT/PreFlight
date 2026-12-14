import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class OfferOut(BaseModel):
    """Что даёт оплата (из config/plans.yaml)."""

    price: int
    currency: str
    days: int
    reviews: int
    # Проверки обновляются каждые столько дней (30 — «в месяц»); None — reviews на весь срок.
    reviews_every_days: int | None
    max_video_sec: int
    coach_messages_per_day: int
    # Бесплатно: проверок за всё время и длина ролика.
    free_reviews: int
    free_max_video_sec: int


class AccessOut(BaseModel):
    active: bool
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
    status: Literal["pending", "approved", "rejected"]
    # Отправлен ли админу («Я оплатил» нажат и Telegram принял сообщение).
    submitted: bool
    has_receipt: bool
    created_at: dt.datetime
    decided_at: dt.datetime | None


class BillingOut(BaseModel):
    offer: OfferOut
    access: AccessOut
    # Платёж «на проверке» (черновик или отправленный), если есть.
    payment: PaymentOut | None


class ReceiptUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_type: str = Field(max_length=100)
    size_bytes: int = Field(gt=0)


class ReceiptUploadOut(BaseModel):
    upload_url: str
