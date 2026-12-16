"""Учёт расхода ИИ: цена ответившей модели на день запроса и фактический провайдер речи."""

import datetime as dt

import pytest
from pydantic import ValidationError

from app.core.agent_config import load_agent_config
from app.core.ai_config import load_ai_config
from app.core.pricing import PriceSchedule, price_at
from app.services.agent.loop import turn_cost
from app.services.agent.model import TurnUsage
from app.services.review import actual_cost
from tests.agent_fakes import REPO_CONFIG_DIR

DEC = dt.datetime(2026, 12, 31, 23, 59, tzinfo=dt.UTC)
JAN = dt.datetime(2027, 1, 1, 0, 0, tzinfo=dt.UTC)


def test_flash_price_doubles_from_2027() -> None:
    table = load_ai_config(REPO_CONFIG_DIR).cost.gemini_prices
    before = price_at(table, "gemini-3.6-flash", DEC)
    after = price_at(table, "gemini-3.6-flash", JAN)
    assert before is not None and (before.input, before.output) == (0.75, 3.75)
    assert after is not None and (after.input, after.output) == (1.50, 7.50)
    # Время с поясом: 01.01 05:00 в Бишкеке — ещё 31.12 по UTC.
    bishkek = JAN.astimezone(dt.timezone(dt.timedelta(hours=6))) - dt.timedelta(hours=1)
    same = price_at(table, "gemini-3.6-flash", bishkek)
    assert same is not None and same.input == 0.75


def test_schedule_must_be_newest_first() -> None:
    with pytest.raises(ValidationError):
        PriceSchedule.model_validate(
            [
                {"since": "2026-01-01", "input": 1, "output": 1},
                {"since": "2027-01-01", "input": 2, "output": 2},
            ]
        )


def test_review_cost_uses_the_model_that_answered_and_provider() -> None:
    config = load_ai_config(REPO_CONFIG_DIR)
    tokens = {"input_tokens": 10_000, "output_tokens": 500}
    flash = actual_cost(
        provider="cloudflare",
        audio_sec=60,
        model="gemini-3.6-flash",
        config=config,
        moment=JAN,
        **tokens,
    )
    lite = actual_cost(
        provider="cloudflare",
        audio_sec=60,
        model="gemini-3.5-flash-lite",
        config=config,
        moment=JAN,
        **tokens,
    )
    assert flash.gemini_usd == pytest.approx((10_000 * 1.5 + 500 * 7.5) / 1e6)
    assert lite.gemini_usd == pytest.approx((10_000 * 0.3 + 500 * 2.5) / 1e6)
    # Cloudflare: $0.0005 за минуту, без минимума; Groq — $0.111 в час, минимум 10 с.
    assert flash.transcription_usd == pytest.approx(0.0005)
    groq = actual_cost(
        provider="groq",
        audio_sec=3,
        model="gemini-3.6-flash",
        config=config,
        moment=JAN,
        **tokens,
    )
    assert groq.transcription_usd == pytest.approx(10 / 60 * 0.00185, abs=1e-6)
    assert flash.gemini_usd is not None
    assert flash.total_usd == pytest.approx(flash.gemini_usd + 0.0005, abs=1e-5)


def test_unknown_model_cost_is_none_not_zero() -> None:
    config = load_ai_config(REPO_CONFIG_DIR)
    cost = actual_cost(
        provider="cloudflare",
        audio_sec=30,
        model="gemini-9-unknown",
        input_tokens=1000,
        output_tokens=100,
        config=config,
        moment=JAN,
    )
    assert cost.gemini_usd is None and cost.total_usd is None
    unknown_speech = actual_cost(
        provider="other",
        audio_sec=30,
        model="gemini-3.6-flash",
        input_tokens=1000,
        output_tokens=100,
        config=config,
        moment=JAN,
    )
    assert unknown_speech.transcription_usd is None and unknown_speech.total_usd is None
    # Без звука и без токенов (кеш) расход ноль — это известный ноль.
    nothing = actual_cost(
        provider="cloudflare",
        audio_sec=0,
        model=None,
        input_tokens=0,
        output_tokens=0,
        config=config,
        moment=JAN,
    )
    assert nothing.total_usd == 0


def test_coach_turn_cost_by_model_and_date() -> None:
    config = load_agent_config(REPO_CONFIG_DIR)
    usage = TurnUsage(input_tokens=6000, output_tokens=700)
    assert turn_cost(usage, "gemini-3.6-flash", config, DEC) == pytest.approx(
        (6000 * 0.75 + 700 * 3.75) / 1e6
    )
    assert turn_cost(usage, "gemini-3.6-flash", config, JAN) == pytest.approx(
        (6000 * 1.5 + 700 * 7.5) / 1e6
    )
    assert turn_cost(usage, "gemini-3.5-flash-lite", config, JAN) == pytest.approx(
        (6000 * 0.3 + 700 * 2.5) / 1e6
    )
    assert turn_cost(usage, "unknown-model", config, JAN) is None


def test_recommended_models_have_prices() -> None:
    """Модели из README/.env.example: у каждой есть цена (иначе расход не считается)."""
    ai = load_ai_config(REPO_CONFIG_DIR).cost.gemini_prices
    agent = load_agent_config(REPO_CONFIG_DIR).prices
    for model in ("gemini-3.6-flash", "gemini-3.8-flash", "gemini-3.5-flash-lite"):
        assert model in ai and model in agent
