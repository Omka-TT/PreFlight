"""Ручное управление оплатами (запасной путь, если Telegram недоступен).

Запуск из каталога apps/api (venv активирован, база из .env):
    python ../../scripts/grant_access.py --list                 # платежи «на проверке»
    python ../../scripts/grant_access.py --approve PAY-7K2Q9M   # подтвердить и выдать доступ
    python ../../scripts/grant_access.py --reject PAY-7K2Q9M    # отклонить
    python ../../scripts/grant_access.py --email user@example.com --ref "перевод 29.11"
        # выдать доступ без платежа в приложении (создаётся оплаченный платёж provider=script)

Подтверждение — тот же код, что у кнопки в Telegram: повтор ничего не меняет, период
выдаётся один раз и продлевает текущий.
"""

import argparse
import sys
from decimal import Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "apps" / "api"))

from sqlalchemy import func, select  # noqa: E402

from app.core.plans import DEFAULT_OFFER, OFFER_KEYS, get_plans  # noqa: E402
from app.db.models import Payment, Profile  # noqa: E402
from app.db.session import dispose_engines, get_session_factory  # noqa: E402
from app.services import billing as billing_service  # noqa: E402
from app.services.jobs import utc_now  # noqa: E402

# Доставка уведомления админу. «Неизвестно» — Telegram не ответил или процесс упал посреди
# отправки: найди сообщение с этим кодом в чате бота; нет — сверь перевод в банке и реши
# платёж здесь (--approve / --reject), пользователь может и сам отправить уведомление ещё раз.
DELIVERY_LABELS = {
    "not_sent": "черновик",
    "sending": "отправляется",
    "sent": "отправлен",
    "unknown": "доставка неизвестна: проверь чат бота и банк",
}


def main() -> int:
    parser = argparse.ArgumentParser(description="Оплаты PreFlight: ручное подтверждение")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--list", action="store_true")
    group.add_argument("--approve", metavar="КОД")
    group.add_argument("--reject", metavar="КОД")
    group.add_argument("--email")
    parser.add_argument("--ref", default="", help="Пометка о переводе (для --email)")
    parser.add_argument(
        "--offer",
        choices=OFFER_KEYS,
        default=DEFAULT_OFFER,
        help="Тариф для --email: creator (по умолчанию) или pro",
    )
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    factory = get_session_factory("script")
    try:
        with factory() as db:
            if args.list:
                rows = db.execute(
                    select(Payment, Profile.email)
                    .outerjoin(Profile, Profile.id == Payment.user_id)
                    .where(Payment.status == "pending")
                    .order_by(Payment.created_at)
                ).all()
                if not rows:
                    print("Платежей на проверке нет")
                for payment, email in rows:
                    sent = DELIVERY_LABELS[billing_service.delivery_state(payment, utc_now())]
                    receipt = "чек есть" if payment.receipt_path else "без чека"
                    print(
                        f"{payment.payment_code}  {payment.plan}  "
                        f"{payment.amount:.0f} {payment.currency}  "
                        f"{email or '—'}  {payment.created_at:%d.%m %H:%M}  {sent}, {receipt}"
                    )
                return 0

            if args.approve or args.reject:
                code = (args.approve or args.reject).strip().upper()
                payment_id = db.scalar(select(Payment.id).where(Payment.payment_code == code))
                if payment_id is None:
                    print(f"Платёж {code} не найден", file=sys.stderr)
                    return 1
                decision = billing_service.APPROVE if args.approve else billing_service.REJECT
                result = billing_service.decide(
                    db, payment_id, decision, "script", utc_now(), granted_by="script"
                )
                print("Готово" if result is not None else "Платёж уже решён раньше")
                return 0

            email = args.email.strip().lower()
            user_id = db.scalar(select(Profile.id).where(func.lower(Profile.email) == email))
            if user_id is None:
                print(f"Пользователь {email} не найден", file=sys.stderr)
                return 1
            offer = get_plans().billing.offers[args.offer]
            payment = Payment(
                user_id=user_id,
                amount=Decimal(offer.price),
                currency=offer.currency,
                plan=offer.plan,
                days=offer.days,
                reviews=offer.reviews,
                payment_code=billing_service.new_payment_code(),
                status="pending",
                provider="script",
            )
            pending = billing_service.pending_payment(db, user_id)
            if pending is not None:
                print(
                    f"У пользователя есть платёж на проверке {pending.payment_code}: "
                    f"подтверди его (--approve), а не выдавай второй",
                    file=sys.stderr,
                )
                return 1
            db.add(payment)
            db.commit()
            billing_service.decide(
                db,
                payment.id,
                billing_service.APPROVE,
                (args.ref or "script")[:200],
                utc_now(),
                granted_by="script",
            )
            print(
                f"Доступ выдан: {offer.days} дн., {offer.reviews} проверок"
                + (f" каждые {offer.reviews_every_days} дн." if offer.reviews_every_days else "")
                + f" ({payment.payment_code})"
            )
            return 0
    finally:
        dispose_engines()


if __name__ == "__main__":
    raise SystemExit(main())
