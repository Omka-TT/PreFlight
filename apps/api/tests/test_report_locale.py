"""Тексты кода в старых отчётах — на языке запроса (обратная связь владельца 05.12.2026)."""

from pathlib import Path

import pytest

from app.core.locale import Locale
from app.core.scoring_config import ScoringConfig, load_scoring_config
from app.schemas.review import AiReviewResult, ReviewReport
from app.services.report_locale import localize_report, report_language
from app.services.scoring import build_report
from tests.review_fakes import ai_payload
from tests.test_ai_review import SPEECH, make_analysis

REPO_CONFIG_DIR = Path(__file__).resolve().parents[3] / "config"


@pytest.fixture(scope="module")
def config() -> ScoringConfig:
    return load_scoring_config(REPO_CONFIG_DIR)


def _report(config: ScoringConfig, language: Locale, *, cta: bool = False) -> ReviewReport:
    payload = ai_payload(20)
    payload["criteria"]["cta"]["score"] = 60
    payload["observations"]["cta_present"] = cta
    payload["observations"]["subtitles_position_frames"] = [1, 2]
    if cta:
        payload["observations"]["cta_sec"] = 25.0
    # Высокие баллы с одним провалом: вердикт ограничен слабым критерием.
    for key in ("hook", "pace", "sound", "subtitles", "clarity"):
        payload["criteria"][key]["score"] = 95
    payload["criteria"]["cta"]["score"] = 10
    ai = AiReviewResult.model_validate(payload)
    return build_report(make_analysis(), SPEECH, ai, config, model_versions={}, language=language)


@pytest.mark.parametrize("target", ["en", "ky"])
@pytest.mark.parametrize("cta", [False, True])
def test_russian_report_matches_report_made_in_that_language(
    config: ScoringConfig, target: Locale, cta: bool
) -> None:
    russian = _report(config, "ru", cta=cta)
    native = _report(config, target, cta=cta)

    shown = localize_report(russian, "ru", target)

    assert shown.model_dump() == native.model_dump()
    # Сохранённый отчёт не меняется.
    assert russian.model_dump() == _report(config, "ru", cta=cta).model_dump()


def test_kyrgyz_values_are_kyrgyz(config: ScoringConfig) -> None:
    shown = localize_report(_report(config, "ru"), "ru", "ky")
    measured = {item.key: item.value for item in shown.measured}
    observations = {item.key: item.value for item in shown.observations}

    assert shown.verdict_note is not None and shown.verdict_note.startswith("Вердикт «орточодон»")
    assert measured["resolution"].endswith("вертикалдуу")
    assert measured["cuts"] == "6 чамасында"
    assert measured["avg_shot"] == "4.3 с чамасында"
    assert measured["wpm"] == "6 сөз/мүн"
    assert measured["first_word"] == "0.4 с учурунда"
    assert observations["subtitles_position"] == "ылдыйда (кадрлар 1, 2)"
    assert observations["audio_quality"].startswith("100дөн ")
    assert observations["face_in_first_3s"] in {"бар", "жок"}


def test_same_language_is_untouched(config: ScoringConfig) -> None:
    report = _report(config, "ky")
    assert localize_report(report, "ky", "ky") is report


def test_ai_texts_stay_as_written(config: ScoringConfig) -> None:
    russian = _report(config, "ru")
    shown = localize_report(russian, "ru", "en")
    assert [item.reason for item in shown.criteria] == [item.reason for item in russian.criteria]
    topic = {item.key: item.value for item in shown.observations}["topic"]
    assert topic == {item.key: item.value for item in russian.observations}["topic"]


@pytest.mark.parametrize(
    ("rubric", "expected"),
    [
        ("rubric-2026-12-v5", "ru"),
        ("rubric-2026-12-v5-en", "en"),
        ("rubric-2026-12-v5-ky", "ky"),
        (None, "ru"),
    ],
)
def test_report_language_from_rubric(rubric: str | None, expected: str) -> None:
    assert report_language(rubric) == expected
