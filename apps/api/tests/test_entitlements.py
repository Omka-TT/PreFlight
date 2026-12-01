"""Право на проверку: нормализация почты, временные домены, выбор тарифа по длине ролика."""

import dataclasses
import datetime as dt
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.plans import get_plans
from app.services import entitlements
from app.services.entitlements import Entitlement, PaywallError, choose_tier, normalize_email
from tests.conftest import AuthHeaders


def _ent(**overrides: object) -> Entitlement:
    values: dict[str, object] = {
        "free_total": 3,
        "free_used": 0,
        "paid_active": False,
        "paid_left": 0,
        "paid_limit": 0,
        "paid_ends_at": None,
        "reserved": 0,
        "disposable": False,
    }
    values.update(overrides)
    return Entitlement(**values)  # type: ignore[arg-type]


def test_gmail_dots_and_plus_tags_are_the_same_mailbox() -> None:
    assert normalize_email(" Ivan.Petrov+tiktok@GMail.com ") == "ivanpetrov@gmail.com"
    assert normalize_email("ivan.petrov@googlemail.com") == "ivanpetrov@gmail.com"
    # У других почт точки и метки значимы: не склеиваем.
    assert normalize_email("ivan.petrov+x@mail.ru") == "ivan.petrov+x@mail.ru"
    assert entitlements.email_hash("a.b@gmail.com") == entitlements.email_hash("ab+1@gmail.com")


def test_disposable_domains_get_no_free_checks() -> None:
    assert entitlements.is_disposable("x@mailinator.com")
    assert not entitlements.is_disposable("x@gmail.com")
    assert _ent(disposable=True).free_left == 0


def test_tier_choice_by_video_length() -> None:
    plans = get_plans()
    free_max = plans.billing.free.max_video_sec
    paid_max = plans.billing.paid_max_video_sec
    assert choose_tier(_ent(), free_max, plans) == "free"
    with pytest.raises(PaywallError, match="бесплатно проверяются ролики до"):
        choose_tier(_ent(), free_max + 1, plans)
    paid = _ent(paid_active=True, paid_left=5, paid_limit=30, paid_ends_at=dt.datetime.now(dt.UTC))
    assert choose_tier(paid, free_max + 1, plans) == "paid"
    # Короткий ролик сначала тратит бесплатную проверку.
    assert choose_tier(paid, 10, plans) == "free"
    with pytest.raises(PaywallError, match="такие пока не проверяем"):
        choose_tier(paid, paid_max + 1, plans)
    with pytest.raises(PaywallError, match="Бесплатные проверки закончились"):
        choose_tier(_ent(free_used=3), 10, plans)


def test_production_requires_salt(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("FREE_ALLOWANCE_SALT", raising=False)
    from app.core.config import ConfigurationError, get_settings

    get_settings.cache_clear()
    monkeypatch.setattr(
        entitlements,
        "get_settings",
        lambda: get_settings().model_copy(update={"free_allowance_salt": None}),
    )
    with pytest.raises(ConfigurationError):
        entitlements.email_hash("a@b.c")


def test_free_check_needs_small_file_and_paid_period_covers_large_one() -> None:
    from app.core.plans import BYTES_IN_MB, get_plans

    plans = get_plans()
    free_bytes = plans.billing.free.max_file_mb * BYTES_IN_MB
    free = entitlements.Entitlement(
        free_total=3,
        free_used=0,
        paid_active=False,
        paid_left=0,
        paid_limit=0,
        paid_ends_at=None,
        reserved=0,
        disposable=False,
    )
    assert entitlements.choose_tier(free, 30, plans, free_bytes) == "free"
    with pytest.raises(entitlements.PaywallError, match="бесплатно проверяются файлы"):
        entitlements.choose_tier(free, 30, plans, free_bytes + 1)
    paid = dataclasses.replace(free, paid_active=True, paid_left=5, paid_limit=30)
    assert entitlements.choose_tier(paid, 30, plans, free_bytes + 1) == "paid"


def test_me_plan_from_paid_period_in_one_entitlement_query(
    client: TestClient, auth_headers: AuthHeaders, db: Session
) -> None:
    # Аудит 01.12.2026: тариф берётся из того же запроса, что и счёт проверок.
    from sqlalchemy import event

    from tests.conftest import grant_pro

    user = uuid.UUID("cccccccc-0000-4000-8000-0000000000c3")
    assert client.get("/api/v1/me", headers=auth_headers(user)).json()["plan"] == "free"
    grant_pro(db, user)
    statements: list[str] = []
    bind = db.get_bind()

    def count(_conn: object, _cursor: object, statement: str, *_args: object) -> None:
        if "access_periods" in statement:
            statements.append(statement)

    event.listen(bind, "before_cursor_execute", count)
    try:
        body = client.get("/api/v1/me", headers=auth_headers(user)).json()
    finally:
        event.remove(bind, "before_cursor_execute", count)
    assert body["plan"] == "pro"
    assert body["checks"]["paid_active"] is True
    assert len(statements) == 1
