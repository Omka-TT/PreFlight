"""PreFlight-балл: слой 3 из раздела 6 брифа.

Измеренные метрики (слой 1) и оценки Gemini (слой 2) сводятся в шесть критериев,
четыре подоценки и итог. Все веса и кривые — в config/scoring.yaml; они не откалиброваны.
"""

import re
from typing import Literal

from app.core.scoring_config import (
    CRITERIA,
    FORMAT_COMPONENT,
    SUBSCORES,
    CriterionKey,
    CurveName,
    ScoringConfig,
    SubscoreKey,
)
from app.schemas.analysis import VideoAnalysis
from app.schemas.review import (
    AdviceItem,
    AiCriterion,
    AiReviewResult,
    CriterionReport,
    MainWeakness,
    MeasuredValue,
    ObservationReport,
    ReviewReport,
    SourceLabel,
    SpeechMetrics,
    SubscoreReport,
    Usage,
)

Verdict = Literal["high", "medium", "low"]

# Упоминания времени в тексте совета («на 53 секунде», «в 0:53», «(0:53)»): секунду
# подставляет код в начале совета, в самом тексте она дублировалась бы.
_PREPOSITION = r"(?:,?\s*(?:например|скажем)?,?\s*(?:на|в|во|около|после|до|к|с))"
# Длинные варианты раньше коротких, иначе «сек» съест начало «секунде».
_SECONDS_UNIT = r"(?:секунд\w*|сек\.?|с(?=\W|$))"
# Тайм-код ролика до 3 минут: «0:53», «2:05». «16:9» и «9:16» под это не подходят.
_TIMECODE = r"[0-3]:[0-5]\d"
_TIME_MENTIONS = [
    re.compile(
        _PREPOSITION + r"\s+" + _TIMECODE + r"(?:\s*" + _SECONDS_UNIT + r")?", re.IGNORECASE
    ),
    re.compile(
        _PREPOSITION + r"\s+\d+(?:[.,]\d+)?\s*-?(?:й|ой|ей|ю)?\s*" + _SECONDS_UNIT,
        re.IGNORECASE,
    ),
    re.compile(r"\s*\(\s*" + _TIMECODE + r"\s*\)"),
    re.compile(r"\s*\(\s*\d+(?:[.,]\d+)?\s*" + _SECONDS_UNIT + r"\s*\)", re.IGNORECASE),
]


def strip_time_mentions(text: str) -> str:
    """Убирает из текста совета упоминания секунд и тайм-кодов."""
    cleaned = text
    for pattern in _TIME_MENTIONS:
        cleaned = pattern.sub("", cleaned)
    cleaned = re.sub(r"\s+([,.;:!?])", r"\1", cleaned)
    cleaned = re.sub(r",\s*([.;!?])", r"\1", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return cleaned


DISCLAIMER = "Диагностика на основе анализа видео. Не гарантирует результат"
CALIBRATION_NOTE = "Не откалибровано: веса оценки пока не проверены на реальных просмотрах"
AI_LABEL = "по оценке ИИ"
ESTIMATE_LABEL = "оценка"

CRITERION_TITLES: dict[CriterionKey, str] = {
    "hook": "Хук",
    "pace": "Темп",
    "sound": "Звук",
    "subtitles": "Субтитры",
    "clarity": "Ясность темы",
    "cta": "Призыв к действию",
}
SUBSCORE_TITLES: dict[SubscoreKey, str] = {
    "hook": "Хук",
    "flow": "Темп",
    "value": "Ценность",
    "trend": "Актуальность форматов",
}
VERDICT_TITLES: dict[Verdict, str] = {
    "high": "Высокий потенциал",
    "medium": "Средний потенциал",
    "low": "Низкий потенциал",
}
SUBTITLE_VALUES = {"yes": "есть", "partial": "частично", "no": "нет"}
SUBTITLE_POSITIONS = {
    "top": "вверху",
    "center": "по центру",
    "bottom": "внизу",
    "mixed": "меняется",
    "none": "нет субтитров",
    "unsure": "не уверен",
}
ORIENTATION_VALUES = {
    "vertical": "вертикальный",
    "square": "квадратный",
    "horizontal": "горизонтальный",
}


def _clamp_score(value: float) -> int:
    return max(0, min(100, round(value)))


def _weighted(parts: dict[str, float | None], weights: dict[str, float]) -> float | None:
    """Взвешенное среднее доступных частей; веса недоступных распределяются на остальные."""
    available = {name: value for name, value in parts.items() if value is not None}
    total_weight = sum(weights.get(name, 0.0) for name in available)
    if not available or total_weight <= 0:
        return None
    return sum(value * weights.get(name, 0.0) for name, value in available.items()) / total_weight


def measured_parts(
    analysis: VideoAnalysis, speech: SpeechMetrics, config: ScoringConfig
) -> dict[CriterionKey, float | None]:
    """Измеренная часть каждого критерия (None — измерить нечего)."""
    curves = config.curves
    metrics = analysis.metrics
    probe = analysis.probe

    def curve(name: CurveName, value: float | None) -> float | None:
        return curves[name](value) if value is not None else None

    hook = metrics.hook
    hook_parts = {
        "hook_motion": curve("hook_motion", hook.motion_score if hook else None),
        # Если речи нет совсем, время первого слова не учитывается.
        "hook_first_word_sec": curve("hook_first_word_sec", speech.first_word_sec)
        if speech.word_count
        else None,
        "hook_loudness_delta_lu": curve(
            "hook_loudness_delta_lu", hook.loudness_delta_lu if hook else None
        ),
    }
    pace_parts = {
        "pace_cuts_per_second": curve(
            "pace_cuts_per_second", metrics.cuts.cuts_per_second if metrics.cuts else None
        ),
        "pace_words_per_minute": curve("pace_words_per_minute", speech.words_per_minute),
        "pace_silence_ratio": curve(
            "pace_silence_ratio", metrics.audio.silence_ratio if metrics.audio else None
        ),
    }
    sound_measured: float | None
    if not probe.has_audio or metrics.audio is None:
        sound_measured = config.sound.no_audio_score
    else:
        over = metrics.audio.true_peak_over_limit
        sound_measured = _weighted(
            {
                "sound_integrated_lufs": curve(
                    "sound_integrated_lufs", metrics.audio.integrated_lufs
                ),
                "sound_peak": None
                if over is None
                else (config.sound.peak_over_limit_score if over else config.sound.peak_ok_score),
            },
            config.measured_components["sound"],
        )

    return {
        "hook": _weighted(hook_parts, config.measured_components["hook"]),
        "pace": _weighted(pace_parts, config.measured_components["pace"]),
        "sound": sound_measured,
        "subtitles": None,
        "clarity": None,
        "cta": None,
    }


def format_score(analysis: VideoAnalysis, config: ScoringConfig) -> float:
    fmt = config.format
    orientation = fmt.orientation_scores.get(analysis.probe.orientation, 0.0)
    duration = config.curves["format_duration_sec"](analysis.probe.duration_sec)
    return fmt.orientation_weight * orientation + fmt.duration_weight * duration


def _criterion(
    key: CriterionKey,
    ai: AiCriterion,
    measured: float | None,
    config: ScoringConfig,
    duration_sec: float,
    *,
    cta_present: bool,
) -> CriterionReport:
    weight = config.criteria[key].measured_weight
    ai_score = float(ai.score)
    labels = [AI_LABEL]
    if key == "cta" and not cta_present:
        # Призыва нет — критерий не может быть «средним», как бы ИИ его ни оценил.
        cap = config.rules.cta_absent_max_score
        if ai_score > cap:
            ai_score = float(cap)
            labels.append(f"не выше {cap}: призыва нет")
    if measured is None or weight == 0:
        score = _clamp_score(ai_score)
        source: SourceLabel = "по оценке ИИ"
    else:
        score = _clamp_score(weight * measured + (1 - weight) * ai_score)
        source = "измерено + по оценке ИИ"

    if key == "pace":
        # Склейки считает детектор с пропусками и ложными срабатываниями (см. CLAUDE.md).
        labels.insert(0, ESTIMATE_LABEL)
    # Совет только для слабого критерия, и без упоминания времени: его подставит код.
    fix = strip_time_mentions(ai.fix) if score < config.advice.max_score else ""
    evidence = ai.evidence_sec
    if evidence is not None:
        evidence = round(min(evidence, duration_sec), 1)

    return CriterionReport(
        key=key,
        title=CRITERION_TITLES[key],
        score=score,
        source=source,
        measured_score=_clamp_score(measured) if measured is not None and weight > 0 else None,
        ai_score=_clamp_score(ai.score),
        reason=ai.reason,
        evidence_sec=evidence,
        fix=fix,
        labels=labels,
    )


def _verdict(score: int, config: ScoringConfig) -> Verdict:
    if score >= config.verdict.high_from:
        return "high"
    if score >= config.verdict.medium_from:
        return "medium"
    return "low"


def _ru_number(value: float, digits: int = 1) -> str:
    """Число по-русски: десятичная запятая и знак минуса «−»."""
    return f"{value:.{digits}f}".replace(".", ",").replace("-", "−")


def _timecode(seconds: float) -> str:
    total = max(round(seconds), 0)
    return f"{total // 60}:{total % 60:02d}"


def _advice(
    criteria: list[CriterionReport], analysis: VideoAnalysis, config: ScoringConfig
) -> list[AdviceItem]:
    """Советы только по слабым критериям и только с конкретным местом ролика.

    Критерий с баллом не ниже advice.max_score совета не получает. Совет без секунды не
    показывается; исключение — отсутствующий призыв к действию: он привязывается к концу.
    Меньше трёх советов — нормально. Измеренная громкость — отдельный совет в самом конце.
    """
    rules = config.advice
    duration = analysis.probe.duration_sec
    items: list[AdviceItem] = []
    for item in criteria:
        if item.score >= rules.max_score or not item.fix.strip():
            continue
        evidence = item.evidence_sec
        if evidence is None and item.key == "cta":
            evidence = round(max(duration - rules.cta_tail_sec, 0.0), 1)
            place = f"В конце ролика (около {_timecode(evidence)})"
        elif evidence is None:
            continue
        else:
            place = f"На {_timecode(evidence)}"
        items.append(
            AdviceItem(
                id=f"ai-{item.key}",
                criterion=item.key,
                title=item.title,
                text=f"{place} — {item.fix}",
                evidence_sec=evidence,
                impact=round(config.effective_weight(item.key) * (100 - item.score), 2),
            )
        )
    items.sort(key=lambda advice: advice.impact, reverse=True)
    items = items[: rules.max_items]

    audio = analysis.metrics.audio
    lufs = audio.integrated_lufs if audio is not None else None
    if lufs is not None and lufs < rules.quiet_below_lufs and len(items) < rules.max_items:
        items.append(
            AdviceItem(
                id="measured-loudness",
                criterion="sound",
                title="Громкость",
                text=(
                    f"Общая громкость {_ru_number(lufs)} LUFS ниже типичного уровня для "
                    "соцсетей (ориентир справочный). Если голос слышен нормально, смотри на "
                    "баланс голоса и фона."
                ),
                evidence_sec=None,
                # Самый низкий приоритет: это измерение всей смеси, а не вывод о голосе.
                impact=0.0,
                source="измерено",
            )
        )
    return items


def _main_weakness(criteria: list[CriterionReport], config: ScoringConfig) -> MainWeakness | None:
    """Самый слабый критерий ниже порога verdict.weak_criterion_below."""
    weak = [item for item in criteria if item.score < config.verdict.weak_criterion_below]
    if not weak:
        return None
    item = min(weak, key=lambda criterion: criterion.score)
    return MainWeakness(
        criterion=item.key,
        criterion_title=item.title,
        score=item.score,
        text=f"{item.title}: {item.score} из 100. {item.reason}",
        evidence_sec=item.evidence_sec,
    )


def _observations(ai: AiReviewResult) -> list[ObservationReport]:
    obs = ai.observations
    # Только разборчивость и чистота голоса: громкость измеряется кодом отдельно.
    audio = f"{obs.audio_quality_score} из 100"
    if obs.audio_issues:
        audio += ": " + "; ".join(obs.audio_issues)
    cta = "нет"
    if obs.cta_present:
        cta = f"есть, на {obs.cta_sec:.0f} с" if obs.cta_sec is not None else "есть"
    position = SUBTITLE_POSITIONS[obs.subtitles_position]
    if obs.subtitles_position_frames:
        numbers = ", ".join(str(number) for number in obs.subtitles_position_frames)
        position += f" (кадры {numbers})"
    return [
        ObservationReport(key="topic", title="Тема", value=obs.topic),
        ObservationReport(
            key="burned_subtitles",
            title="Субтитры в кадре",
            value=SUBTITLE_VALUES[obs.burned_subtitles],
        ),
        ObservationReport(key="subtitles_position", title="Положение субтитров", value=position),
        ObservationReport(
            key="face_in_first_3s",
            title="Лицо в первые 3 секунды",
            value="да" if obs.face_in_first_3s else "нет",
        ),
        ObservationReport(
            key="audio_quality", title="Разборчивость и чистота голоса на слух", value=audio
        ),
        ObservationReport(key="cta", title="Призыв к действию", value=cta),
    ]


def _measured_values(analysis: VideoAnalysis, speech: SpeechMetrics) -> list[MeasuredValue]:
    probe = analysis.probe
    metrics = analysis.metrics
    values = [
        MeasuredValue(key="duration", title="Длительность", value=f"{probe.duration_sec:.1f} с"),
        MeasuredValue(
            key="resolution",
            title="Кадр",
            value=f"{probe.width}×{probe.height}, {ORIENTATION_VALUES[probe.orientation]}",
        ),
    ]
    if metrics.cuts is not None:
        values += [
            MeasuredValue(
                key="cuts",
                title="Склейки",
                value=f"около {metrics.cuts.cut_count}",
                label=ESTIMATE_LABEL,
            ),
            MeasuredValue(
                key="avg_shot",
                title="Средняя длина плана",
                value=f"около {metrics.cuts.avg_shot_length_sec:.1f} с",
                label=ESTIMATE_LABEL,
            ),
        ]
    audio = metrics.audio
    if audio is not None:
        if audio.integrated_lufs is not None:
            values.append(
                MeasuredValue(
                    key="loudness", title="Громкость", value=f"{audio.integrated_lufs:.1f} LUFS"
                )
            )
        if audio.loudness_range_lu is not None:
            values.append(
                MeasuredValue(
                    key="loudness_range",
                    title="Разброс громкости",
                    value=f"{audio.loudness_range_lu:.1f} LU",
                )
            )
        if audio.true_peak_dbtp is not None:
            values.append(
                MeasuredValue(
                    key="true_peak", title="Истинный пик", value=f"{audio.true_peak_dbtp:.1f} dBTP"
                )
            )
        if audio.true_peak_over_limit is not None:
            values.append(
                MeasuredValue(
                    key="overload",
                    title="Перегруз",
                    value="есть" if audio.true_peak_over_limit else "нет",
                )
            )
        values.append(
            MeasuredValue(
                key="silence", title="Доля тишины", value=f"{audio.silence_ratio * 100:.0f}%"
            )
        )
    else:
        values.append(MeasuredValue(key="audio", title="Звуковая дорожка", value="нет"))
    if speech.word_count:
        if speech.words_per_minute is not None:
            values.append(
                MeasuredValue(
                    key="wpm",
                    title="Скорость речи",
                    value=f"{speech.words_per_minute:.0f} слов/мин",
                )
            )
        if speech.first_word_sec is not None:
            values.append(
                MeasuredValue(
                    key="first_word",
                    title="Первое слово",
                    value=f"на {speech.first_word_sec:.1f} с",
                )
            )
    return values


def build_report(
    analysis: VideoAnalysis,
    speech: SpeechMetrics,
    ai: AiReviewResult,
    config: ScoringConfig,
    *,
    model_versions: dict[str, str],
    usage: Usage | None = None,
) -> ReviewReport:
    measured = measured_parts(analysis, speech, config)
    duration = analysis.probe.duration_sec
    criteria = [
        _criterion(
            key,
            getattr(ai.criteria, key),
            measured[key],
            config,
            duration,
            cta_present=ai.observations.cta_present,
        )
        for key in CRITERIA
    ]
    by_key: dict[str, float] = {item.key: float(item.score) for item in criteria}
    by_key[FORMAT_COMPONENT] = format_score(analysis, config)

    subscores = [
        SubscoreReport(
            key=key,
            title=SUBSCORE_TITLES[key],
            score=_clamp_score(
                sum(weight * by_key[name] for name, weight in config.subscores[key].items())
            ),
            note="приблизительная оценка" if key == "trend" else None,
        )
        for key in SUBSCORES
    ]
    total = _clamp_score(sum(config.final_weights[item.key] * item.score for item in subscores))
    verdict = _verdict(total, config)
    weakness = _main_weakness(criteria, config)
    verdict_note: str | None = None
    if weakness is not None and verdict == "high":
        # Балл не меняется (веса не трогаем), но «высокий потенциал» при провале одного
        # из критериев вводил бы в заблуждение.
        verdict = "medium"
        verdict_note = (
            f"Вердикт не выше «среднего»: критерий «{weakness.criterion_title}» "
            f"ниже {config.verdict.weak_criterion_below}"
        )

    return ReviewReport(
        score=total,
        verdict=verdict,
        verdict_title=VERDICT_TITLES[verdict],
        verdict_note=verdict_note,
        main_weakness=weakness,
        disclaimer=DISCLAIMER,
        calibrated=config.calibrated,
        calibration_note=None if config.calibrated else CALIBRATION_NOTE,
        subscores=subscores,
        criteria=criteria,
        advice=_advice(criteria, analysis, config),
        observations=_observations(ai),
        measured=_measured_values(analysis, speech),
        model_versions=model_versions,
        usage=usage,
    )
