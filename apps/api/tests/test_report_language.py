"""Отчёт на языке пользователя (этап 3): тексты кода, правило языка ИИ, кеш по языку."""

from pathlib import Path

import pytest

from app.core.scoring_config import ScoringConfig, load_scoring_config
from app.schemas.review import AiReviewResult
from app.services.ai_prompts import (
    RUBRIC_VERSION,
    SYSTEM_INSTRUCTION,
    rubric_version,
    system_instruction,
)
from app.services.report_texts import TEXTS, texts
from app.services.scoring import build_report, strip_time_mentions
from tests.review_fakes import ai_payload
from tests.test_ai_review import SPEECH, make_analysis

REPO_CONFIG_DIR = Path(__file__).resolve().parents[3] / "config"


@pytest.fixture(scope="module")
def config() -> ScoringConfig:
    return load_scoring_config(REPO_CONFIG_DIR)


def _ai(score: int = 70) -> AiReviewResult:
    return AiReviewResult.model_validate(ai_payload(score))


def test_russian_rubric_is_unchanged() -> None:
    # Русская рубрика та же: кеш и калибровка русских отчётов не сбрасываются.
    assert system_instruction("ru") == SYSTEM_INSTRUCTION
    assert rubric_version("ru") == RUBRIC_VERSION
    assert rubric_version("en") == f"{RUBRIC_VERSION}-en"
    assert rubric_version("ky") != rubric_version("en")


@pytest.mark.parametrize("locale", ["en", "ky"])
def test_other_languages_change_only_the_language_rule(locale: str) -> None:
    instruction = system_instruction(locale)  # type: ignore[arg-type]
    assert "Пиши по-русски" not in instruction
    assert instruction != SYSTEM_INSTRUCTION
    # Остальная рубрика (баллы, правила) та же.
    assert instruction.splitlines()[0] == SYSTEM_INSTRUCTION.splitlines()[0]
    assert len(instruction.splitlines()) == len(SYSTEM_INSTRUCTION.splitlines())


def test_all_languages_have_the_same_text_keys() -> None:
    ru = TEXTS["ru"]
    for locale in ("en", "ky"):
        other = TEXTS[locale]
        for name in ("criteria", "subscores", "verdicts", "observation_titles", "measured_titles"):
            assert getattr(other, name).keys() == getattr(ru, name).keys(), (locale, name)


def test_english_report(config: ScoringConfig) -> None:
    report = build_report(
        make_analysis(), SPEECH, _ai(20), config, model_versions={}, language="en"
    )
    assert report.disclaimer == texts("en").disclaimer
    assert report.verdict_title.endswith("potential")
    assert {item.title for item in report.criteria} >= {"Hook", "Call to action"}
    assert all(not any("а" <= ch <= "я" for ch in item.title) for item in report.measured)
    assert report.main_weakness is not None and report.main_weakness.title == "Main weakness"
    assert "out of 100" in report.main_weakness.text
    # Метки источника — ключи данных, не переводятся (фронтенд показывает их на своём языке).
    assert {item.source for item in report.criteria} <= {"по оценке ИИ", "измерено + по оценке ИИ"}
    for advice in report.advice:
        if advice.id.startswith("ai-"):
            assert advice.text.startswith(("At ", "At the end"))


def test_kyrgyz_report(config: ScoringConfig) -> None:
    report = build_report(
        make_analysis(), SPEECH, _ai(20), config, model_versions={}, language="ky"
    )
    assert report.disclaimer == texts("ky").disclaimer
    assert report.main_weakness is not None
    assert report.main_weakness.title == "Негизги алсыз жери"
    assert "100дөн" in report.main_weakness.text
    assert report.verdict_title.endswith("потенциал")


def test_default_report_is_russian(config: ScoringConfig) -> None:
    report = build_report(make_analysis(), SPEECH, _ai(20), config, model_versions={})
    assert report.main_weakness is not None and report.main_weakness.title == "Главная слабость"


@pytest.mark.parametrize(
    ("locale", "text", "expected"),
    [
        ("en", "Add a question at 0:03.", "Add a question."),
        ("en", "Cut the pause around 12 seconds.", "Cut the pause."),
        ("en", "Show the product (0:05).", "Show the product."),
        ("en", "Ask a question in the first 2 seconds.", "Ask a question in the first 2 seconds."),
        ("en", "Switch from 16:9 to 9:16.", "Switch from 16:9 to 9:16."),
        ("ky", "0:03 убагында суроо кой.", "суроо кой."),
        ("ky", "Тыныгууну 12-секундада кыскарт.", "Тыныгууну кыскарт."),
        ("ky", "Алгачкы 2 секундада суроо кой.", "Алгачкы 2 секундада суроо кой."),
    ],
)
def test_strip_time_mentions_by_language(locale: str, text: str, expected: str) -> None:
    assert strip_time_mentions(text, texts(locale)) == expected  # type: ignore[arg-type]


def test_markers_csv_headers_follow_language(config: ScoringConfig) -> None:
    from app.services.reports import report_markers_csv

    report = build_report(
        make_analysis(), SPEECH, _ai(20), config, model_versions={}, language="en"
    )
    english = report_markers_csv(report, "en")
    assert english.splitlines()[0].lstrip("﻿") == "Timecode;Second;Type;Criterion;Text;Source"
    assert "AI estimate" in english and "по оценке ИИ" not in english
    russian = report_markers_csv(report)
    assert russian.splitlines()[0].lstrip("﻿").startswith("Таймкод;")
