from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.scoring_config import ScoringConfig, load_scoring_config
from app.schemas.analysis import AnalysisArtifacts, VideoAnalysis, VideoMetrics
from app.schemas.review import AiReviewResult, SpeechMetrics
from app.services.scoring import CALIBRATION_NOTE, DISCLAIMER, build_report, measured_parts
from tests.review_fakes import ai_payload
from tests.test_ai_review import SPEECH, make_analysis

REPO_CONFIG_DIR = Path(__file__).resolve().parents[3] / "config"
NO_SPEECH = SpeechMetrics(
    word_count=0, words_per_minute=None, first_word_sec=None, speech_ratio=0.0, words_in_hook=0
)


@pytest.fixture(scope="module")
def config() -> ScoringConfig:
    return load_scoring_config(REPO_CONFIG_DIR)


def _ai(score: int = 70, **overrides: dict[str, object]) -> AiReviewResult:
    return AiReviewResult.model_validate(ai_payload(score, **overrides))


def test_report_has_honesty_labels(config: ScoringConfig) -> None:
    report = build_report(make_analysis(), SPEECH, _ai(), config, model_versions={"x": "1"})

    assert report.disclaimer == DISCLAIMER
    assert report.calibrated is False
    assert report.calibration_note == CALIBRATION_NOTE
    pace = next(item for item in report.criteria if item.key == "pace")
    assert "оценка" in pace.labels
    trend = next(item for item in report.subscores if item.key == "trend")
    assert trend.note == "приблизительная оценка"
    assert all(item.label == "по оценке ИИ" for item in report.observations)
    cuts = next(item for item in report.measured if item.key == "cuts")
    assert cuts.label == "оценка"
    assert cuts.value.startswith("около ")


def test_score_is_deterministic_and_bounded(config: ScoringConfig) -> None:
    first = build_report(make_analysis(), SPEECH, _ai(), config, model_versions={})
    second = build_report(make_analysis(), SPEECH, _ai(), config, model_versions={})

    assert first.score == second.score
    assert 0 <= first.score <= 100
    assert [item.key for item in first.subscores] == ["hook", "flow", "value", "trend"]
    assert len(first.criteria) == 6


def test_verdict_follows_thresholds(config: ScoringConfig) -> None:
    high = build_report(make_analysis(), SPEECH, _ai(100), config, model_versions={})
    low = build_report(make_analysis(), SPEECH, _ai(0), config, model_versions={})

    assert high.score >= config.verdict.high_from
    assert high.verdict == "high"
    assert low.verdict == "low"
    assert low.verdict_title == "Низкий потенциал"


def test_ai_only_criteria_use_ai_score(config: ScoringConfig) -> None:
    report = build_report(
        make_analysis(), SPEECH, _ai(70, subtitles={"score": 15}), config, model_versions={}
    )

    subtitles = next(item for item in report.criteria if item.key == "subtitles")
    assert subtitles.score == 15
    assert subtitles.source == "по оценке ИИ"
    assert subtitles.measured_score is None


def test_mixed_criterion_combines_measured_and_ai(config: ScoringConfig) -> None:
    analysis = make_analysis()
    measured = measured_parts(analysis, SPEECH, config)["sound"]
    report = build_report(analysis, SPEECH, _ai(80), config, model_versions={})

    sound = next(item for item in report.criteria if item.key == "sound")
    weight = config.criteria["sound"].measured_weight
    assert measured is not None
    assert sound.source == "измерено + по оценке ИИ"
    assert sound.score == round(weight * measured + (1 - weight) * 80)


def test_quiet_audio_adds_measured_fact_to_advice(config: ScoringConfig) -> None:
    report = build_report(
        make_analysis(), SPEECH, _ai(90, sound={"score": 20}), config, model_versions={}
    )

    sound_advice = next(item for item in report.advice if item.criterion == "sound")
    assert "−24.6 LUFS" in sound_advice.text.replace("-", "−")
    assert sound_advice.text.endswith("Совет для sound.")


def test_advice_count_and_order(config: ScoringConfig) -> None:
    weak = _ai(95, hook={"score": 10}, clarity={"score": 40})
    report = build_report(make_analysis(), SPEECH, weak, config, model_versions={})

    assert config.advice.min_items <= len(report.advice) <= config.advice.max_items
    assert report.advice[0].criterion == "hook"
    impacts = [item.impact for item in report.advice]
    assert impacts == sorted(impacts, reverse=True)


def test_video_without_audio_and_speech(config: ScoringConfig) -> None:
    analysis = make_analysis()
    silent = VideoAnalysis(
        mode="review",
        probe=analysis.probe.model_copy(update={"has_audio": False, "audio_codec": None}),
        artifacts=AnalysisArtifacts(),
        metrics=VideoMetrics(cuts=analysis.metrics.cuts, audio=None, hook=analysis.metrics.hook),
        tool_versions={},
    )

    measured = measured_parts(silent, NO_SPEECH, config)
    report = build_report(silent, NO_SPEECH, _ai(), config, model_versions={})

    assert measured["sound"] == config.sound.no_audio_score
    assert measured["pace"] is not None  # только склейки
    assert any(item.key == "audio" and item.value == "нет" for item in report.measured)
    assert not any(item.key == "wpm" for item in report.measured)


def test_nothing_measured_falls_back_to_ai(config: ScoringConfig) -> None:
    bare = VideoAnalysis(
        mode="review",
        probe=make_analysis().probe,
        artifacts=AnalysisArtifacts(),
        metrics=VideoMetrics(),
        tool_versions={},
    )

    report = build_report(bare, NO_SPEECH, _ai(55), config, model_versions={})

    hook = next(item for item in report.criteria if item.key == "hook")
    assert hook.score == 55
    assert hook.source == "по оценке ИИ"


def test_evidence_is_clamped_to_duration(config: ScoringConfig) -> None:
    report = build_report(
        make_analysis(10.0), SPEECH, _ai(70, cta={"evidence_sec": 99.0}), config, model_versions={}
    )

    cta = next(item for item in report.criteria if item.key == "cta")
    assert cta.evidence_sec == 10.0


def test_curve_interpolation(config: ScoringConfig) -> None:
    curve = config.curves["sound_integrated_lufs"]

    assert curve(-14) == 100
    assert curve(-100) == curve.points[0][1]
    assert curve(-21) == pytest.approx(75, abs=0.01)


def test_weights_must_sum_to_one() -> None:
    raw = load_scoring_config(REPO_CONFIG_DIR).model_dump()
    raw["final_weights"]["hook"] = 0.9
    raw["curves"] = {
        name: list(map(list, curve["points"])) for name, curve in raw["curves"].items()
    }

    with pytest.raises(ValidationError):
        ScoringConfig.model_validate(raw)


def test_advice_is_sorted_even_when_filled_to_minimum(config: ScoringConfig) -> None:
    """Как в первом настоящем отчёте: слабые только CTA и звук, хук добавлен до минимума."""
    ai = _ai(
        90,
        hook={"score": 85},
        pace={"score": 90},
        sound={"score": 80},
        subtitles={"score": 90},
        clarity={"score": 95},
        cta={"score": 10},
    )

    report = build_report(make_analysis(), SPEECH, ai, config, model_versions={})

    impacts = [item.impact for item in report.advice]
    assert len(report.advice) >= config.advice.min_items
    assert impacts == sorted(impacts, reverse=True)
    assert report.advice[0].criterion == "cta"


def test_orientation_is_shown_in_russian(config: ScoringConfig) -> None:
    report = build_report(make_analysis(), SPEECH, _ai(), config, model_versions={})

    frame = next(item for item in report.measured if item.key == "resolution")
    assert frame.value == "1080×1920, вертикальный"
