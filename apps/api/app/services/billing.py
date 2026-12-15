"""Оплата по QR-коду с подтверждением админа в Telegram и периоды доступа.

Поток (docs/payments-qr-telegram.md): платёж «на проверке» с кодом PAY-XXXXXX → чек (по
желанию) в приватный бакет по подписанной ссылке → «Я оплатил»: бэкенд проверяет чек и пишет
админу в Telegram с кнопками → нажатие (вебхук или опрос) → платёж подтверждён и выдан период
доступа, либо отклонён. Сумма, срок и лимит — снимок `config/plans.yaml` в момент создания.
"""

import datetime as dt
import logging
import secrets
import tempfile
import uuid
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal, Protocol

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.plans import DEFAULT_OFFER, OfferKey, PlansConfig, get_plans
from app.db.models import AccessPeriod, Payment, Profile
from app.services import entitlements
from app.services import usage as usage_service
from app.services.storage import CoverStorage, StorageError, StoredObject
from app.services.telegram import Telegram, TelegramError

logger = logging.getLogger(__name__)

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # без похожих O/0 и I/1
RECEIPT_EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}

Decision = Literal["approve", "reject"]
APPROVE: Decision = "approve"
REJECT: Decision = "reject"


class BillingError(Exception):
    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


class ReceiptStorage(Protocol):
    def create_signed_upload_url(self, path: str) -> str: ...

    def get_object_info(self, path: str) -> StoredObject | None: ...

    def download_to(self, path: str, target: Path, max_bytes: int) -> int: ...

    def delete_objects(self, paths: list[str]) -> None: ...


def new_payment_code() -> str:
    return "PAY-" + "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))


def receipt_path_for(user_id: uuid.UUID, payment_id: uuid.UUID, content_type: str) -> str:
    """Путь формирует только бэкенд: {user_id}/{payment_id}.{jpg|png|webp}."""
    return f"{user_id}/{payment_id}.{RECEIPT_EXTENSIONS[content_type]}"


@dataclass(frozen=True)
class AccessSummary:
    active: bool
    ends_at: dt.datetime | None
    reviews_left: int
    reviews_limit: int
    plan: str | None = None


def access_summary(db: Session, user_id: uuid.UUID, now: dt.datetime) -> AccessSummary:
    """Действующий период (если есть) и дата окончания с учётом уже оплаченных следующих."""
    current = db.scalars(
        select(AccessPeriod)
        .where(
            AccessPeriod.user_id == user_id,
            AccessPeriod.starts_at <= now,
            AccessPeriod.ends_at > now,
        )
        .order_by(*entitlements.current_period_order())
        .limit(1)
    ).first()
    last_end = db.scalar(
        select(func.max(AccessPeriod.ends_at)).where(
            AccessPeriod.user_id == user_id, AccessPeriod.ends_at > now
        )
    )
    if current is None:
        return AccessSummary(active=False, ends_at=last_end, reviews_left=0, reviews_limit=0)
    return AccessSummary(
        active=True,
        ends_at=last_end,
        reviews_left=current.reviews_limit - current.reviews_used,
        reviews_limit=current.reviews_limit,
        plan=current.plan,
    )


def pending_payment(db: Session, user_id: uuid.UUID) -> Payment | None:
    return db.scalars(
        select(Payment).where(Payment.user_id == user_id, Payment.status == "pending")
    ).first()


def get_own_payment(db: Session, user_id: uuid.UUID, payment_id: uuid.UUID) -> Payment:
    payment = db.scalars(
        select(Payment).where(Payment.id == payment_id, Payment.user_id == user_id)
    ).one_or_none()
    if payment is None:
        # Чужой платёж неотличим от несуществующего.
        raise BillingError("Платёж не найден", 404)
    return payment


# Названия тарифов для сообщения админу и скрипта (в интерфейсе — словари фронтенда).
PLAN_TITLES = {"starter": "Creator", "pro": "Pro"}
ALREADY_SUBMITTED = (
    "Платёж уже отправлен на проверку. Дождись решения, потом можно оплатить другой тариф"
)


def open_payment(
    db: Session, user_id: uuid.UUID, plans: PlansConfig, offer_key: OfferKey = DEFAULT_OFFER
) -> Payment:
    """Платёж «на проверке» по выбранному тарифу: существующий (код не меняется) или новый.
    Неотправленный платёж другого тарифа переписывается под новый выбор; отправленный админу
    не меняется (409): иначе админ подтвердил бы не ту сумму."""
    offer = plans.billing.offers[offer_key]
    existing = db.scalars(
        select(Payment).where(Payment.user_id == user_id, Payment.status == "pending")
    ).first()
    if existing is not None:
        if existing.plan == offer.plan:
            return existing
        if existing.telegram_message_id is not None:
            raise BillingError(ALREADY_SUBMITTED, 409)
        existing.amount = Decimal(offer.price)
        existing.currency = offer.currency
        existing.plan = offer.plan
        existing.days = offer.days
        existing.reviews = offer.reviews
        db.commit()
        return existing
    for _attempt in range(5):
        payment = Payment(
            user_id=user_id,
            amount=Decimal(offer.price),
            currency=offer.currency,
            plan=offer.plan,
            days=offer.days,
            reviews=offer.reviews,
            payment_code=new_payment_code(),
            status="pending",
            provider="manual_qr",
        )
        db.add(payment)
        try:
            db.commit()
        except IntegrityError:
            # Совпал код или параллельный запрос уже создал платёж.
            db.rollback()
            existing = db.scalars(
                select(Payment).where(Payment.user_id == user_id, Payment.status == "pending")
            ).first()
            if existing is not None:
                return existing
            continue
        return payment
    raise BillingError("Не удалось создать платёж. Попробуй ещё раз", 503)


def receipt_upload_url(
    db: Session,
    storage: ReceiptStorage,
    plans: PlansConfig,
    user_id: uuid.UUID,
    payment_id: uuid.UUID,
    content_type: str,
    size_bytes: int,
) -> str:
    payment = get_own_payment(db, user_id, payment_id)
    if payment.status != "pending" or payment.telegram_message_id is not None:
        raise BillingError("Платёж уже отправлен на проверку", 409)
    receipt = plans.billing.receipt
    if content_type not in receipt.content_types:
        raise BillingError("Чек — картинка JPG, PNG или WebP", 422)
    if size_bytes <= 0 or size_bytes > receipt.max_bytes:
        raise BillingError(f"Чек больше {receipt.max_mb} МБ", 413)
    path = receipt_path_for(user_id, payment.id, content_type)
    db.commit()
    # Повторная попытка (например, Telegram не ответил в прошлый раз): старый чек этого
    # платежа удаляется. Storage не перезаписывает файл по подписанной ссылке и отвечает 400.
    previous = [receipt_path_for(user_id, payment.id, kind) for kind in receipt.content_types]
    try:
        storage.delete_objects(previous)
        return storage.create_signed_upload_url(path)
    except StorageError as exc:
        logger.warning("Ссылка на загрузку чека не выдана", extra={"payment_id": str(payment.id)})
        raise BillingError("Хранилище не ответило. Попробуй ещё раз", 503) from exc


def _find_receipt(
    storage: ReceiptStorage, plans: PlansConfig, user_id: uuid.UUID, payment_id: uuid.UUID
) -> str | None:
    """Загруженный чек по одному из допустимых путей; размер и тип проверяются по файлу."""
    receipt = plans.billing.receipt
    for content_type in receipt.content_types:
        path = receipt_path_for(user_id, payment_id, content_type)
        info = storage.get_object_info(path)
        if info is None:
            continue
        if info.size_bytes > receipt.max_bytes or (
            info.content_type is not None and info.content_type not in receipt.content_types
        ):
            raise BillingError("Чек должен быть картинкой до 5 МБ", 422)
        return path
    return None


def _read_receipt(storage: ReceiptStorage, path: str, max_bytes: int) -> bytes:
    with tempfile.TemporaryDirectory(prefix="preflight-receipt-") as tmp:
        target = Path(tmp) / "receipt"
        storage.download_to(path, target, max_bytes)
        return target.read_bytes()


def payment_text(payment: Payment, email: str | None, now: dt.datetime) -> str:
    created = payment.created_at or now
    return (
        "💳 Новый платёж\n"
        f"Тариф: {PLAN_TITLES.get(payment.plan, payment.plan)}\n"
        f"Сумма: {payment.amount:.0f} {payment.currency}\n"
        f"Почта: {email or '—'}\n"
        f"Код: {payment.payment_code}\n"
        f"Время: {created:%d.%m.%Y %H:%M} UTC\n"
        f"Доступ: {payment.days} дн., {payment.reviews} проверок{_reviews_cadence(payment)}\n"
        f"Чек: {'на фото' if payment.receipt_path else 'не приложен'}"
    )


def _reviews_cadence(payment: Payment) -> str:
    billing = get_plans().billing
    key = billing.offer_key_for_plan(payment.plan)
    every = billing.offers[key].reviews_every_days if key else None
    return f" каждые {every} дн." if every is not None and every < payment.days else ""


def submit(
    db: Session,
    storage: ReceiptStorage,
    telegram: Telegram,
    plans: PlansConfig,
    admin_chat_id: int,
    user_id: uuid.UUID,
    payment_id: uuid.UUID,
    now: dt.datetime,
) -> Payment:
    """«Я оплатил»: чек (если загружен) и сообщение админу. Повтор безопасен: второе сообщение
    не отправляется; если Telegram не ответил в прошлый раз — отправляется сейчас."""
    payment = get_own_payment(db, user_id, payment_id)
    if payment.status != "pending" or payment.telegram_message_id is not None:
        return payment
    path = _find_receipt(storage, plans, user_id, payment.id)
    payment.receipt_path = path
    email = db.scalar(select(Profile.email).where(Profile.id == user_id))
    text = payment_text(payment, email, now)
    db.commit()  # соединение на время запросов к хранилищу и Telegram не держим
    photo = (
        _read_receipt(storage, path, plans.billing.receipt.max_bytes) if path is not None else None
    )
    photo_name = path.rsplit("/", 1)[-1] if path is not None else None
    buttons = [
        ("✅ Подтвердить", f"{APPROVE}_{payment.id}"),
        ("❌ Отклонить", f"{REJECT}_{payment.id}"),
    ]
    try:
        message_id = telegram.send_payment(admin_chat_id, text, buttons, photo, photo_name)
    except TelegramError as exc:
        logger.warning("Уведомление о платеже не отправлено", extra={"payment_id": str(payment.id)})
        raise BillingError(
            "Не удалось отправить платёж на проверку. Попробуй ещё раз через минуту", 503
        ) from exc
    payment.telegram_message_id = message_id
    usage_service.record_usage(
        db, user_id, "payment_submitted", billed=False, subject_key=str(payment.id)
    )
    db.commit()
    return payment


def decide(
    db: Session,
    payment_id: uuid.UUID,
    decision: Decision,
    decided_by: str,
    now: dt.datetime,
    *,
    granted_by: Literal["telegram", "script"] = "telegram",
) -> Payment | None:
    """Подтверждение или отклонение — один атомарный UPDATE по статусу «на проверке»: повтор
    нажатия или вебхука ничего не меняет (None). Подтверждение выдаёт ровно один период."""
    status = "approved" if decision == APPROVE else "rejected"
    row = db.execute(
        update(Payment)
        .where(Payment.id == payment_id, Payment.status == "pending")
        .values(status=status, decided_at=now, decided_by=decided_by, updated_at=now)
        .returning(Payment.id)
    ).first()
    if row is None:
        db.rollback()
        return None
    payment = db.get(Payment, payment_id, populate_existing=True)
    if payment is None:  # pragma: no cover — строка только что обновлена
        db.rollback()
        return None
    if status == "approved" and payment.user_id is not None:
        _grant(db, payment, now, granted_by)
    db.commit()
    logger.info("Платёж решён", extra={"payment_id": str(payment_id), "status": status})
    return payment


def period_lengths(days: int, every_days: int | None) -> list[int]:
    """Срок оплаты отрезками по every_days дней (у каждого свой лимит проверок); остаток — к
    последнему отрезку: 365 по 30 → 11 по 30 и 35."""
    if every_days is None or every_days >= days:
        return [days]
    count = days // every_days
    return [every_days] * (count - 1) + [days - every_days * (count - 1)]


def _grant(
    db: Session, payment: Payment, now: dt.datetime, granted_by: Literal["telegram", "script"]
) -> list[AccessPeriod]:
    """Периоды доступа по платежу.

    Тот же или более низкий тариф — после конца уже оплаченных периодов не ниже его (продление).
    Более высокий (Creator → Pro) — сразу; оставшиеся дни более низких периодов переносятся
    после него с прежним числом проверок, чтобы оплаченное не сгорало. Срок делится на
    отрезки по billing.offers[…].reviews_every_days, если он задан (лимит у каждого свой);
    payment_id — только у первого отрезка (индекс uq_access_periods_payment_id)."""
    assert payment.user_id is not None
    rank = entitlements.plan_rank_of(payment.plan)
    active = db.scalars(
        select(AccessPeriod)
        .where(AccessPeriod.user_id == payment.user_id, AccessPeriod.ends_at > now)
        .order_by(AccessPeriod.starts_at)
    ).all()
    not_lower = [p for p in active if entitlements.plan_rank_of(p.plan) >= rank]
    last_end = max((_aware(p.ends_at) for p in not_lower), default=None)
    starts = max(now, last_end) if last_end is not None else now
    offer_key = get_plans().billing.offer_key_for_plan(payment.plan)
    every = get_plans().billing.offers[offer_key].reviews_every_days if offer_key else None
    periods: list[AccessPeriod] = []
    for index, length in enumerate(period_lengths(payment.days, every)):
        ends = starts + dt.timedelta(days=length)
        periods.append(
            AccessPeriod(
                user_id=payment.user_id,
                plan=payment.plan,
                starts_at=starts,
                ends_at=ends,
                reviews_limit=payment.reviews,
                payment_id=payment.id if index == 0 else None,
                granted_by=granted_by,
            )
        )
        starts = ends
    # Переход на более высокий тариф: дни более низких периодов — после нового.
    cursor = starts
    for lower in (p for p in active if entitlements.plan_rank_of(p.plan) < rank):
        remaining = _aware(lower.ends_at) - max(_aware(lower.starts_at), now)
        lower.starts_at = cursor
        lower.ends_at = cursor + remaining
        cursor = lower.ends_at
    db.add_all(periods)
    usage_service.record_usage(
        db, payment.user_id, "access_granted", billed=False, subject_key=str(payment.id)
    )
    return periods


def _aware(value: dt.datetime) -> dt.datetime:
    # SQLite в тестах возвращает время без пояса; в PostgreSQL оно уже с поясом.
    return value if value.tzinfo is not None else value.replace(tzinfo=dt.UTC)


def parse_callback(data: str) -> tuple[Decision, uuid.UUID] | None:
    action, _, raw = data.partition("_")
    if action not in (APPROVE, REJECT):
        return None
    try:
        return (APPROVE if action == APPROVE else REJECT), uuid.UUID(raw)
    except ValueError:
        return None


def handle_update(
    db: Session,
    telegram: Telegram,
    admin_chat_id: int,
    update_body: dict[str, Any],
    now: dt.datetime,
) -> None:
    """Нажатие кнопки под платежом (из вебхука или опроса). Принимаются только нажатия админа."""
    callback = update_body.get("callback_query")
    if not isinstance(callback, dict):
        return
    callback_id = str(callback.get("id", ""))
    raw_sender = callback.get("from")
    sender: dict[str, Any] = raw_sender if isinstance(raw_sender, dict) else {}
    if sender.get("id") != admin_chat_id:
        logger.warning("Нажатие под платежом не от админа отклонено")
        _answer(telegram, callback_id, "Нет доступа")
        return
    parsed = parse_callback(str(callback.get("data", "")))
    if parsed is None:
        _answer(telegram, callback_id, "Неизвестное действие")
        return
    decision, payment_id = parsed
    payment = decide(db, payment_id, decision, str(sender.get("id")), now)
    if payment is None:
        current = db.get(Payment, payment_id)
        _answer(telegram, callback_id, "Уже решено" if current is not None else "Платёж не найден")
        return
    mark = "✅ Подтверждено" if decision == APPROVE else "❌ Отклонено"
    email = (
        db.scalar(select(Profile.email).where(Profile.id == payment.user_id))
        if payment.user_id
        else None
    )
    if payment.telegram_message_id is not None:
        try:
            telegram.close_payment(
                admin_chat_id,
                payment.telegram_message_id,
                f"{payment_text(payment, email, now)}\n\n{mark}",
                has_photo=payment.receipt_path is not None,
            )
        except TelegramError:
            logger.warning(
                "Сообщение о платеже не обновлено", extra={"payment_id": str(payment_id)}
            )
    _answer(telegram, callback_id, mark)


def _answer(telegram: Telegram, callback_id: str, text: str) -> None:
    if not callback_id:
        return
    try:
        telegram.answer_callback(callback_id, text)
    except TelegramError:
        logger.warning("Ответ на нажатие не отправлен")


def delete_receipts(db: Session, storage: CoverStorage, user_id: uuid.UUID) -> int:
    """Для «Удалить все мои данные»: файлы чеков удаляются, записи об оплатах остаются."""
    paths = list(
        db.scalars(
            select(Payment.receipt_path).where(
                Payment.user_id == user_id, Payment.receipt_path.is_not(None)
            )
        )
    )
    db.commit()
    cleaned = [path for path in paths if path]
    if cleaned:
        storage.delete_objects(cleaned)
    db.execute(
        update(Payment)
        .where(Payment.user_id == user_id, Payment.receipt_path.is_not(None))
        .values(receipt_path=None)
    )
    return len(cleaned)
