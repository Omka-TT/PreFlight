"""Право на проверку: бесплатные проверки за всё время и платные за период (решения владельца
19, 27 и 29.11.2026; значения — `config/plans.yaml`, раздел `billing`).

- Бесплатные считаются по солёному хешу нормализованной почты (`free_allowances`): удаление
  данных или аккаунта и повторная регистрация их не возвращают. Одноразовые почтовые домены
  бесплатных проверок не получают (`config/disposable_domains.txt`).
- Платные — по действующему периоду (`access_periods.reviews_used`), не по журналу.
- Постановка в очередь — под блокировкой строки профиля: проверки, уже стоящие в очереди или
  в работе, резервируют место, поэтому двойное нажатие и параллельные проекты не уводят за лимит.
- Длина ролика известна только воркеру (ffprobe): он выбирает, чем платить (сначала бесплатной
  проверкой, если ролик в её пределах), и списывает её вместе с сохранением отчёта.
  Повтор того же файла из кеша не списывается.
- LIMITS_DISABLED (только разработка) снимает проверки; счётчики всё равно идут.
"""

import datetime as dt
import hashlib
import math
import uuid
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Literal

from sqlalchemy import ColumnElement, case, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core.config import ConfigurationError, get_settings, limits_disabled
from app.core.errors import ServiceError
from app.core.plans import BYTES_IN_MB, PLAN_RANK, PlansConfig, UploadMode
from app.db.models import ACTIVE_JOB_STATUSES, AccessPeriod, FreeAllowance, Job, Profile
from app.services.profiles import get_or_create_profile

Tier = Literal["free", "paid"]
PAYWALL = "paywall"
# Соль для разработки и тестов; в production без FREE_ALLOWANCE_SALT счёт не работает.
DEV_SALT = "preflight-dev-salt"
GMAIL_DOMAINS = {"gmail.com", "googlemail.com"}


def normalize_email(email: str) -> str:
    """Нижний регистр; у Gmail без точек и «+метки» в имени (это один и тот же ящик)."""
    local, _, domain = email.strip().lower().partition("@")
    if domain in GMAIL_DOMAINS:
        local = local.split("+", 1)[0].replace(".", "")
        domain = "gmail.com"
    return f"{local}@{domain}"


def _salt() -> str:
    settings = get_settings()
    if settings.free_allowance_salt is not None:
        return settings.free_allowance_salt.get_secret_value()
    if settings.app_env == "production":
        raise ConfigurationError("Не задана переменная FREE_ALLOWANCE_SALT")
    return DEV_SALT


def email_hash(email: str) -> str:
    return hashlib.sha256(f"{_salt()}:{normalize_email(email)}".encode()).hexdigest()


@lru_cache
def disposable_domains() -> frozenset[str]:
    path = get_settings().config_dir / "disposable_domains.txt"
    if not path.is_file():
        return frozenset()
    lines = path.read_text(encoding="utf-8").splitlines()
    return frozenset(
        line.strip().lower() for line in lines if line.strip() and not line.startswith("#")
    )


def is_disposable(email: str) -> bool:
    return normalize_email(email).partition("@")[2] in disposable_domains()


@dataclass(frozen=True)
class Entitlement:
    free_total: int
    free_used: int
    paid_active: bool
    paid_left: int
    paid_limit: int
    paid_ends_at: dt.datetime | None
    # Проверки в очереди или в работе: место под них уже занято.
    reserved: int
    disposable: bool
    # Тариф действующего оплаченного периода (None — периода нет): /me берёт его отсюда,
    # без отдельного запроса effective_plan (аудит 01.12.2026, минус обращение к базе).
    paid_plan: str | None = None

    @property
    def free_left(self) -> int:
        return 0 if self.disposable else max(self.free_total - self.free_used, 0)

    @property
    def available(self) -> int:
        return max(self.free_left + self.paid_left - self.reserved, 0)


@dataclass(frozen=True)
class FreeKey:
    """Ключ бесплатных проверок без самой почты: хеш и признак временного домена.
    Хранится в задаче, чтобы воркер не читал почту и не делал лишних запросов."""

    email_hash: str | None
    disposable: bool

    @classmethod
    def of(cls, email: str | None) -> "FreeKey":
        if not email:
            return cls(email_hash=None, disposable=False)
        return cls(email_hash=email_hash(email), disposable=is_disposable(email))


def entitlement(
    db: Session,
    user_id: uuid.UUID,
    email: str | None,
    plans: PlansConfig,
    now: dt.datetime,
    *,
    exclude_job: uuid.UUID | None = None,
) -> Entitlement:
    return entitlement_for(db, user_id, FreeKey.of(email), plans, now, exclude_job=exclude_job)


def entitlement_for(
    db: Session,
    user_id: uuid.UUID,
    key: FreeKey,
    plans: PlansConfig,
    now: dt.datetime,
    *,
    exclude_job: uuid.UUID | None = None,
) -> Entitlement:
    """Всё нужное для решения — одним запросом (каждое обращение к базе около 0,4 с)."""
    current = (
        select(AccessPeriod)
        .where(
            AccessPeriod.user_id == user_id,
            AccessPeriod.starts_at <= now,
            AccessPeriod.ends_at > now,
        )
        .order_by(*current_period_order())
        .limit(1)
        .subquery()
    )
    reserved = select(func.count(Job.id)).where(
        Job.user_id == user_id, Job.status.in_(ACTIVE_JOB_STATUSES)
    )
    if exclude_job is not None:
        reserved = reserved.where(Job.id != exclude_job)
    free_used = (
        select(FreeAllowance.reviews_used)
        .where(FreeAllowance.email_hash == key.email_hash)
        .scalar_subquery()
        if key.email_hash
        else None
    )
    row = db.execute(
        select(
            select(current.c.reviews_limit).scalar_subquery(),
            select(current.c.reviews_used).scalar_subquery(),
            select(current.c.plan).scalar_subquery(),
            select(func.max(AccessPeriod.ends_at))
            .where(AccessPeriod.user_id == user_id, AccessPeriod.ends_at > now)
            .scalar_subquery(),
            reserved.scalar_subquery(),
            *([free_used] if free_used is not None else []),
        )
    ).one()
    period_limit, period_used, period_plan = row[0], row[1], row[2]
    last_end, reserved_count = row[3], row[4]
    active = period_limit is not None
    return Entitlement(
        free_total=plans.billing.free.reviews_lifetime if key.email_hash else 0,
        free_used=(row[5] or 0) if free_used is not None else 0,
        paid_active=active,
        paid_left=(period_limit - (period_used or 0)) if active else 0,
        paid_limit=period_limit or 0,
        paid_ends_at=last_end,
        reserved=reserved_count or 0,
        disposable=key.disposable,
        paid_plan=period_plan if active else None,
    )


def plan_rank_of(plan: str | None) -> int:
    return PLAN_RANK.get(plan or "free", 0)


def plan_rank() -> ColumnElement[int]:
    """Ранг тарифа периода в SQL (free 0, starter 1, pro 2)."""
    return case(PLAN_RANK, value=AccessPeriod.plan, else_=0)


def current_period_order() -> tuple[Any, ...]:
    """Какой из одновременно действующих периодов текущий: самый высокий тариф, затем тот,
    что кончается раньше. Одинаково для счёта, списания, тренера и страницы «Тариф»."""
    return (plan_rank().desc(), AccessPeriod.ends_at)


def queue_priority(ent: "Entitlement") -> int:
    """Приоритет задачи в очереди: Pro первыми, затем Creator, затем бесплатные."""
    return plan_rank_of(ent.paid_plan) if ent.paid_active else 0


def _current_period(db: Session, user_id: uuid.UUID, now: dt.datetime) -> AccessPeriod | None:
    return db.scalars(
        select(AccessPeriod)
        .where(
            AccessPeriod.user_id == user_id,
            AccessPeriod.starts_at <= now,
            AccessPeriod.ends_at > now,
        )
        .order_by(*current_period_order())
        .limit(1)
    ).first()


def effective_plan(db: Session, user_id: uuid.UUID, profile_plan: str, now: dt.datetime) -> str:
    """Тариф для лимитов (тренер): оплаченный, пока действует период, иначе из профиля."""
    period = _current_period(db, user_id, now)
    return period.plan if period is not None else profile_plan


ProFeature = Literal["compare", "markers", "accuracy"]
PRO_MESSAGES: dict[ProFeature, str] = {
    "compare": (
        "Первое сравнение версий бесплатно, дальше — с оплаченным доступом. "
        "Оплати доступ на странице «Тариф»"
    ),
    "markers": "Экспорт маркеров — с оплаченным доступом. Оплати доступ на странице «Тариф»",
    "accuracy": "Личная точность — с оплаченным доступом. Оплати доступ на странице «Тариф»",
}


def has_paid_access(db: Session, user_id: uuid.UUID, now: dt.datetime) -> bool:
    """Действует ли оплаченный период (Pro-функции: сравнение, маркеры, точность)."""
    return _current_period(db, user_id, now) is not None


def require_pro(db: Session, user_id: uuid.UUID, feature: ProFeature, now: dt.datetime) -> None:
    if limits_disabled() or has_paid_access(db, user_id, now):
        return
    raise ServiceError(402, PRO_MESSAGES[feature])


def no_checks_message(ent: Entitlement, plans: PlansConfig) -> str:
    if ent.disposable and ent.paid_left == 0:
        return (
            "С временной почты бесплатные проверки недоступны. "
            "Войди с обычной почтой или оплати доступ"
        )
    if ent.paid_active:
        return (
            f"Проверки этого периода закончились ({ent.paid_limit} из {ent.paid_limit}). "
            "Продли доступ на странице «Тариф»"
        )
    if ent.free_left + ent.paid_left > 0:
        return "Дождись окончания проверок, которые уже идут"
    total = plans.billing.free.reviews_lifetime
    return (
        f"Бесплатные проверки закончились ({total} из {total}). "
        "Оплати доступ на странице «Тариф», чтобы проверять дальше"
    )


def require_available(
    db: Session,
    user_id: uuid.UUID,
    email: str | None,
    plans: PlansConfig,
    now: dt.datetime,
    *,
    lock: bool = False,
) -> Entitlement:
    """Есть ли место для ещё одной проверки. lock — блокировка строки профиля до конца
    транзакции (постановка в очередь): параллельные запросы считают по очереди."""
    if lock:
        # Профиль нужен воркеру: по его почте считаются бесплатные проверки.
        profile = get_or_create_profile(db, user_id, email)
        db.execute(select(Profile.id).where(Profile.id == user_id).with_for_update())
        if profile.email is None and email:
            profile.email = email
    ent = entitlement(db, user_id, email, plans, now)
    if ent.available <= 0 and not limits_disabled():
        raise ServiceError(402, no_checks_message(ent, plans))
    return ent


def file_limit_mb(ent: Entitlement, plans: PlansConfig, mode: UploadMode = "review") -> int:
    """Лимит файла для пользователя: с оплаченным доступом — предел хранилища, иначе меньше."""
    full = plans.upload.max_file_mb(mode)
    if ent.paid_active or limits_disabled():
        return full
    return min(full, plans.billing.free.max_file_mb)


def check_file_size(
    ent: Entitlement, plans: PlansConfig, mode: UploadMode, size_bytes: int
) -> None:
    """Файл больше предела хранилища — 413; больше бесплатного лимита без оплаты — 402
    (интерфейс показывает «Оплатить»)."""
    full = plans.upload.max_file_mb(mode)
    if size_bytes > full * BYTES_IN_MB:
        raise ServiceError(413, too_large_message(size_bytes, full))
    limit = file_limit_mb(ent, plans, mode)
    if size_bytes > limit * BYTES_IN_MB:
        raise ServiceError(402, _free_file_message(size_bytes, limit, full))


def too_large_message(size_bytes: int, max_mb: int) -> str:
    size_mb = math.ceil(size_bytes / BYTES_IN_MB)
    return f"Файл слишком большой: {size_mb} МБ. Максимальный размер файла — {max_mb} МБ"


def _free_file_message(size_bytes: int, free_mb: int, paid_mb: int) -> str:
    size_mb = math.ceil(size_bytes / BYTES_IN_MB)
    return (
        f"Файл {size_mb} МБ: бесплатно проверяются файлы до {free_mb} МБ. "
        f"С оплатой — до {paid_mb} МБ. Сожми видео или оплати доступ на странице «Тариф»"
    )


def choose_tier(
    ent: Entitlement, duration_sec: float, plans: PlansConfig, size_bytes: int | None = None
) -> Tier:
    """Чем платить за проверку ролика этой длины и размера. Нет подходящего — PaywallError."""
    free_max = plans.billing.free.max_video_sec
    paid_max = plans.billing.paid_max_video_sec
    free_bytes = plans.billing.free.max_file_mb * BYTES_IN_MB
    fits_free_size = size_bytes is None or size_bytes <= free_bytes
    if ent.free_left > 0 and duration_sec <= free_max and fits_free_size:
        return "free"
    if ent.paid_left > 0 and duration_sec <= paid_max:
        return "paid"
    if limits_disabled():
        return "paid" if ent.paid_left > 0 else "free"
    if duration_sec > paid_max:
        raise PaywallError(
            f"Ролик длиннее {_ru_duration(paid_max)}: такие пока не проверяем. "
            f"Сократи ролик до {_ru_duration(paid_max)}"
        )
    if size_bytes is not None and not fits_free_size and not ent.paid_active:
        raise PaywallError(
            _free_file_message(
                size_bytes, plans.billing.free.max_file_mb, plans.upload.max_file_mb("review")
            )
        )
    if duration_sec > free_max and ent.paid_left == 0 and not ent.paid_active:
        raise PaywallError(
            f"Ролик длиннее {_ru_duration(free_max)}: бесплатно проверяются ролики до "
            f"{_ru_duration(free_max)}. С оплатой — до {_ru_duration(paid_max)}"
        )
    raise PaywallError(no_checks_message(ent, plans))


class PaywallError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def charge(db: Session, user_id: uuid.UUID, key: FreeKey, tier: Tier, now: dt.datetime) -> None:
    """Списывает проверку одной командой в текущей транзакции (вместе с отчётом). Платная —
    условным UPDATE: за лимит периода не уходит, даже если что-то пошло не так."""
    if tier == "paid":
        current = (
            select(AccessPeriod.id)
            .where(
                AccessPeriod.user_id == user_id,
                AccessPeriod.starts_at <= now,
                AccessPeriod.ends_at > now,
            )
            .order_by(*current_period_order())
            .limit(1)
            .scalar_subquery()
        )
        db.execute(
            update(AccessPeriod)
            .where(
                AccessPeriod.id == current,
                AccessPeriod.reviews_used < AccessPeriod.reviews_limit,
            )
            .values(reviews_used=AccessPeriod.reviews_used + 1)
        )
        return
    if key.email_hash is None:
        return
    insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    statement = insert(FreeAllowance).values(email_hash=key.email_hash, reviews_used=1)
    db.execute(
        statement.on_conflict_do_update(
            index_elements=[FreeAllowance.email_hash],
            set_={"reviews_used": FreeAllowance.reviews_used + 1, "updated_at": now},
        )
    )


def _ru_duration(seconds: int) -> str:
    if seconds % 60 == 0:
        minutes = seconds // 60
        return f"{minutes} {'минуты' if minutes in (2, 3, 4) else 'минут'}"
    return f"{seconds} секунд"


def dump_key(key: FreeKey) -> dict[str, object]:
    return {"email_hash": key.email_hash, "disposable": key.disposable}


def load_key(payload: dict[str, object] | None) -> FreeKey | None:
    """Ключ из задачи; у задач до 29.11.2026 его нет — тогда воркер читает почту профиля."""
    raw = (payload or {}).get("free_key")
    if not isinstance(raw, dict):
        return None
    value = raw.get("email_hash")
    return FreeKey(
        email_hash=value if isinstance(value, str) else None,
        disposable=bool(raw.get("disposable")),
    )
