"""Лимит сообщений тренеру: календарный месяц UTC без оплаты, оплаченный период с оплатой
(решение владельца 16.12.2026: Free 10 в месяц, Creator 50 и Pro 60 за период).

Одно сообщение — один запуск `agent_runs` с counted=true; повторы и запасные модели внутри
запуска не добавляют списаний (проверено в test_agent.py: steps и попытки — в одном запуске).
"""

import datetime as dt
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.agent_config import AgentConfig
from app.core.errors import ServiceError
from app.core.plans import get_plans
from app.core.security import AuthenticatedUser
from app.db.models import AccessPeriod, AgentRun
from app.services.agent.limits import coach_usage, reserve_run

USER = uuid.UUID("cccccccc-0000-4000-8000-0000000000c1")
OTHER = uuid.UUID("cccccccc-0000-4000-8000-0000000000c2")
ME = AuthenticatedUser(id=USER, email="limits@example.com")
NOW = dt.datetime(2027, 1, 20, 12, 0, tzinfo=dt.UTC)


def _runs(
    db: Session, at: dt.datetime, count: int = 1, *, user: uuid.UUID = USER, counted: bool = True
) -> None:
    for _ in range(count):
        db.add(
            AgentRun(
                user_id=user,
                provider="gemini",
                kind="chat",
                model="m",
                status="completed",
                counted=counted,
                tool_calls=[],
                created_at=at,
            )
        )
    db.commit()


def _period(db: Session, plan: str, starts: dt.datetime, days: int = 30) -> AccessPeriod:
    period = AccessPeriod(
        user_id=USER,
        plan=plan,
        starts_at=starts,
        ends_at=starts + dt.timedelta(days=days),
        reviews_limit=30,
        granted_by="script",
    )
    db.add(period)
    db.commit()
    return period


def _reserve(db: Session, config: AgentConfig, now: dt.datetime) -> AgentRun:
    run = reserve_run(
        db,
        ME,
        plans=get_plans(),
        config=config,
        provider="gemini",
        model="m",
        project_id=None,
        kind="chat",
        now=lambda: now,
    )
    db.commit()
    return run


def test_plan_limits_match_owner_decision() -> None:
    plans = get_plans()
    assert plans.limits_for("free").coach_messages == 10
    assert plans.limits_for("starter").coach_messages == 50
    assert plans.limits_for("pro").coach_messages == 60
    # Неизвестный тариф — самый строгий.
    assert plans.limits_for("legacy").coach_messages == 10


def test_free_counts_calendar_month_utc(db: Session) -> None:
    _runs(db, dt.datetime(2026, 12, 31, 23, 59, tzinfo=dt.UTC), 7)  # прошлый месяц
    _runs(db, dt.datetime(2027, 1, 1, 0, 0, tzinfo=dt.UTC), 3)
    _runs(db, NOW, 2, counted=False)  # упавшие без ответа и ответы кодом
    _runs(db, NOW, 5, user=OTHER)  # чужие

    usage = coach_usage(db, ME, get_plans(), NOW)

    assert (usage.window, usage.used, usage.limit, usage.left) == ("month", 3, 10, 7)
    assert usage.window_start == dt.datetime(2027, 1, 1, tzinfo=dt.UTC)
    assert usage.resets_at == dt.datetime(2027, 2, 1, tzinfo=dt.UTC)


def test_free_resets_in_new_utc_month_and_december_rolls_over(db: Session) -> None:
    december = dt.datetime(2026, 12, 31, 20, 0, tzinfo=dt.UTC)
    _runs(db, december, 10)
    assert coach_usage(db, ME, get_plans(), december).left == 0
    assert coach_usage(db, ME, get_plans(), december).resets_at == dt.datetime(
        2027, 1, 1, tzinfo=dt.UTC
    )
    january = dt.datetime(2027, 1, 1, 0, 0, 1, tzinfo=dt.UTC)
    assert coach_usage(db, ME, get_plans(), january).used == 0


def test_user_timezone_does_not_move_the_window(db: Session) -> None:
    """01.02 03:00 в Бишкеке — это ещё 31.01 по UTC: январский лимит не сброшен."""
    _runs(db, dt.datetime(2027, 1, 10, tzinfo=dt.UTC), 10)
    bishkek = dt.timezone(dt.timedelta(hours=6))
    local = dt.datetime(2027, 2, 1, 3, 0, tzinfo=bishkek)
    usage = coach_usage(db, ME, get_plans(), local)
    assert (usage.used, usage.left) == (10, 0)
    assert usage.resets_at == dt.datetime(2027, 2, 1, tzinfo=dt.UTC)


@pytest.mark.parametrize(("plan", "limit"), [("starter", 50), ("pro", 60)])
def test_paid_counts_current_period_only(db: Session, plan: str, limit: int) -> None:
    starts = NOW - dt.timedelta(days=5)
    _period(db, plan, starts)
    _runs(db, starts - dt.timedelta(minutes=1), 9)  # бесплатные до оплаты
    _runs(db, starts + dt.timedelta(hours=1), 4)

    usage = coach_usage(db, ME, get_plans(), NOW)

    assert (usage.window, usage.plan, usage.used, usage.limit) == ("period", plan, 4, limit)
    assert usage.window_start == starts
    assert usage.resets_at == starts + dt.timedelta(days=30)


def test_renewal_gives_new_limit_when_next_period_starts(db: Session) -> None:
    first = _period(db, "starter", NOW - dt.timedelta(days=29))
    _period(db, "starter", first.ends_at.replace(tzinfo=dt.UTC))
    _runs(db, NOW - dt.timedelta(days=1), 50)
    assert coach_usage(db, ME, get_plans(), NOW).left == 0

    later = NOW + dt.timedelta(days=1, minutes=1)
    usage = coach_usage(db, ME, get_plans(), later)
    assert (usage.used, usage.left, usage.window) == (0, 50, "period")


def test_upgrade_to_pro_counts_from_pro_start(db: Session) -> None:
    creator = _period(db, "starter", NOW - dt.timedelta(days=10))
    _runs(db, NOW - dt.timedelta(days=2), 40)
    pro = _period(db, "pro", NOW)
    # Перенос оставшихся дней Creator после Pro (как в billing._grant).
    creator.starts_at = pro.ends_at
    creator.ends_at = pro.ends_at + dt.timedelta(days=20)
    db.commit()

    usage = coach_usage(db, ME, get_plans(), NOW + dt.timedelta(minutes=1))

    assert (usage.plan, usage.used, usage.limit) == ("pro", 0, 60)


def test_free_after_paid_period_ended_this_month_starts_at_its_end(db: Session) -> None:
    ended = NOW - dt.timedelta(days=3)
    _period(db, "starter", ended - dt.timedelta(days=30), days=30)
    _runs(db, ended - dt.timedelta(days=1), 30)  # сообщения платного периода
    _runs(db, ended + dt.timedelta(hours=1), 2)

    usage = coach_usage(db, ME, get_plans(), NOW)

    assert (usage.window, usage.used, usage.limit) == ("month", 2, 10)
    assert usage.window_start == ended


def test_limit_is_enforced_before_the_run_is_created(
    db: Session, agent_config: AgentConfig
) -> None:
    _runs(db, NOW - dt.timedelta(days=1), 10)
    with pytest.raises(ServiceError) as error:
        _reserve(db, agent_config, NOW)
    assert error.value.status_code == 429
    assert "Лимит обновится 01.02.2027 (UTC)" in error.value.detail
    assert db.scalar(select(AgentRun).where(AgentRun.created_at == NOW)) is None


def test_parallel_sessions_cannot_exceed_the_limit(
    session_factory: sessionmaker[Session], db: Session, agent_config: AgentConfig
) -> None:
    _runs(db, NOW - dt.timedelta(days=1), 9)
    first, second = session_factory(), session_factory()
    _reserve(first, agent_config, NOW)
    with pytest.raises(ServiceError) as error:
        _reserve(second, agent_config, NOW)
    assert error.value.status_code == 429
    first.close()
    second.close()
    assert coach_usage(db, ME, get_plans(), NOW).used == 10


def test_greeting_does_not_count(db: Session, agent_config: AgentConfig) -> None:
    run = reserve_run(
        db,
        ME,
        plans=get_plans(),
        config=agent_config,
        provider="gemini",
        model="code",
        project_id=None,
        kind="greeting",
        now=lambda: NOW,
    )
    db.commit()
    assert run.counted is False
    assert coach_usage(db, ME, get_plans(), NOW).used == 0
