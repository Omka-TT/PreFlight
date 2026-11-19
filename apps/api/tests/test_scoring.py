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


def test_orientation_is_shown_in_russian(config: ScoringConfig) -> None:
    report = build_report(make_analysis(), SPEECH, _ai(), config, model_versions={})

    frame = next(item for item in report.measured if item.key == "resolution")
    assert frame.value == "1080×1920, вертикальный"


# ---------- советы ----------

TEST1_LIKE: dict[str, dict[str, object]] = {
    "hook": {"score": 85},
    "pace": {"score": 90},
    "sound": {"score": 75, "evidence_sec": 12.0},
    "subtitles": {"score": 90},
    "clarity": {"score": 95},
    "cta": {"score": 10, "evidence_sec": None},
}


def test_no_advice_for_criteria_from_80(config: ScoringConfig) -> None:
    report = build_report(make_analysis(), SPEECH, _ai(90, **TEST1_LIKE), config, model_versions={})

    advised = [item.criterion for item in report.advice if item.source == "по оценке ИИ"]
    assert advised == ["cta", "sound"]
    assert all(
        item.score < config.advice.max_score for item in report.criteria if item.key in advised
    )


def test_advice_names_a_place_in_the_video(config: ScoringConfig) -> None:
    report = build_report(make_analysis(), SPEECH, _ai(90, **TEST1_LIKE), config, model_versions={})

    cta = next(item for item in report.advice if item.criterion == "cta")
    sound = next(item for item in report.advice if item.title == "Звук")
    duration = make_analysis().probe.duration_sec
    assert cta.evidence_sec == duration - config.advice.cta_tail_sec
    assert cta.text.startswith("В конце ролика (около 0:27) — ")
    assert sound.text == "На 0:12 — Совет для sound."


def test_advice_without_place_is_dropped(config: ScoringConfig) -> None:
    ai = _ai(90, pace={"score": 40, "evidence_sec": None})

    report = build_report(make_analysis(), SPEECH, ai, config, model_versions={})

    assert not any(item.criterion == "pace" for item in report.advice)


def test_fewer_than_three_advice_items_is_fine(config: ScoringConfig) -> None:
    quiet_free = make_analysis()
    assert quiet_free.metrics.audio is not None
    loud_enough = quiet_free.model_copy(
        update={
            "metrics": quiet_free.metrics.model_copy(
                update={
                    "audio": quiet_free.metrics.audio.model_copy(update={"integrated_lufs": -14.0})
                }
            )
        }
    )

    report = build_report(
        loud_enough, SPEECH, _ai(90, cta={"score": 20}), config, model_versions={}
    )

    assert [item.criterion for item in report.advice] == ["cta"]


def test_loudness_advice_is_measured_and_last(config: ScoringConfig) -> None:
    report = build_report(make_analysis(), SPEECH, _ai(90, **TEST1_LIKE), config, model_versions={})

    last = report.advice[-1]
    assert last.source == "измерено"
    assert last.text == (
        "Общая громкость −24,6 LUFS ниже типичного уровня для соцсетей (ориентир справочный). "
        "Если голос слышен нормально, смотри на баланс голоса и фона."
    )
    impacts = [item.impact for item in report.advice]
    assert impacts == sorted(impacts, reverse=True)


# ---------- главная слабость ----------


def test_weak_criterion_caps_verdict_and_is_shown(config: ScoringConfig) -> None:
    ai = _ai(100, cta={"score": 10})

    report = build_report(make_analysis(), SPEECH, ai, config, model_versions={})

    assert report.score >= config.verdict.high_from  # балл не меняется
    assert report.verdict == "medium"
    assert report.verdict_title == "Средний потенциал"
    assert report.verdict_note is not None
    assert "Призыв к действию" in report.verdict_note
    assert report.main_weakness is not None
    assert report.main_weakness.title == "Главная слабость"
    assert report.main_weakness.criterion == "cta"
    assert report.main_weakness.text.startswith("Призыв к действию: 10 из 100.")


def test_threshold_is_strict(config: ScoringConfig) -> None:
    at_threshold = _ai(100, cta={"score": config.verdict.weak_criterion_below})

    report = build_report(make_analysis(), SPEECH, at_threshold, config, model_versions={})

    assert report.verdict == "high"
    assert report.main_weakness is None
    assert report.verdict_note is None


def test_low_verdict_is_not_raised_by_cap(config: ScoringConfig) -> None:
    report = build_report(
        make_analysis(), SPEECH, _ai(20, cta={"score": 5}), config, model_versions={}
    )

    assert report.verdict == "low"
    assert report.main_weakness is not None
    assert report.main_weakness.criterion == "cta"
    assert report.verdict_note is None


def test_subtitle_position_observation(config: ScoringConfig) -> None:
    report = build_report(make_analysis(), SPEECH, _ai(), config, model_versions={})

    position = next(item for item in report.observations if item.key == "subtitles_position")
    assert position.value == "внизу (кадры 1, 2)"
    assert position.label == "по оценке ИИ"


# ---------- правило призыва и текст совета ----------


def _no_cta(score: int, cta_score: int) -> AiReviewResult:
    payload = ai_payload(score, cta={"score": cta_score, "evidence_sec": None})
    payload["observations"]["cta_present"] = False
    payload["observations"]["cta_sec"] = None
    return AiReviewResult.model_validate(payload)


def test_absent_cta_is_capped_and_triggers_weakness(config: ScoringConfig) -> None:
    """Как во втором прогоне test1: «призыва нет», но ИИ поставил 40."""
    report = build_report(make_analysis(), SPEECH, _no_cta(95, 40), config, model_versions={})

    cta = next(item for item in report.criteria if item.key == "cta")
    cap = config.rules.cta_absent_max_score
    assert cta.score == cap
    assert cta.ai_score == 40
    assert f"не выше {cap}: призыва нет" in cta.labels
    assert report.main_weakness is not None
    assert report.main_weakness.criterion == "cta"
    assert report.verdict != "high"


def test_present_cta_is_not_capped(config: ScoringConfig) -> None:
    report = build_report(
        make_analysis(), SPEECH, _ai(90, cta={"score": 40}), config, model_versions={}
    )

    cta = next(item for item in report.criteria if item.key == "cta")
    assert cta.score == 40


def test_advice_text_has_no_duplicated_time(config: ScoringConfig) -> None:
    ai = _no_cta(90, 10)
    payload = ai.model_dump()
    payload["criteria"]["cta"]["fix"] = (
        "Добавь призыв подписаться в самом конце ролика, например на 53 секунде."
    )
    report = build_report(
        make_analysis(), SPEECH, AiReviewResult.model_validate(payload), config, model_versions={}
    )

    cta = next(item for item in report.advice if item.criterion == "cta")
    assert (
        cta.text == "В конце ролика (около 0:27) — Добавь призыв подписаться в самом конце ролика."
    )


def test_strong_criterion_has_no_fix_even_if_ai_wrote_one(config: ScoringConfig) -> None:
    ai = _ai(
        90,
        subtitles={
            "score": 85,
            "fix": "Подними субтитры, чтобы не сливались с интерфейсом игры.",
        },
    )

    report = build_report(make_analysis(), SPEECH, ai, config, model_versions={})

    subtitles = next(item for item in report.criteria if item.key == "subtitles")
    assert subtitles.fix == ""


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Добавь призыв подписаться в самом конце ролика, например на 53 секунде.",
            "Добавь призыв подписаться в самом конце ролика.",
        ),
        (
            "Подними субтитры на 0:12, чтобы их было видно.",
            "Подними субтитры, чтобы их было видно.",
        ),
        ("Сократи паузу (0:21) между фразами.", "Сократи паузу между фразами."),
        ("Сделай склейку на 3-й секунде.", "Сделай склейку."),
        ("Убери паузу в 12,5 с.", "Убери паузу."),
        ("Добавь вопрос в первые 2 секунды.", "Добавь вопрос в первые 2 секунды."),
        ("Перейди с 16:9 на 9:16.", "Перейди с 16:9 на 9:16."),
        ("Начни с вопроса.", "Начни с вопроса."),
    ],
)
def test_strip_time_mentions(text: str, expected: str) -> None:
    from app.services.scoring import strip_time_mentions

    assert strip_time_mentions(text) == expected
