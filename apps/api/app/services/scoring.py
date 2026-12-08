"""PreFlight-балл: слой 3 из раздела 6 брифа.

Измеренные метрики (слой 1) и оценки Gemini (слой 2) сводятся в шесть критериев,
четыре подоценки и итог. Все веса и кривые — в config/scoring.yaml; они не откалиброваны.
"""

import re
from typing import Literal

from app.core.locale import Locale
from app.core.scoring_config import (
    CRITERIA,
    FORMAT_COMPONENT,
    SUBSCORES,
    CriterionKey,
    CurveName,
    ScoringConfig,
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
from app.services.report_texts import ReportTexts, texts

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


# Английский: «at 0:53», «around 12 seconds», «(0:53)».
_EN_PREPOSITION = r"(?:,?\s*(?:e\.g\.|for example)?,?\s*(?:at|around|after|before|by|from|near))"
_EN_SECONDS = r"(?:seconds?|secs?\.?|s(?=\W|$))"
# Кыргызский: «0:53 убагында», «12-секундада», «12 секундда».
_KY_SECONDS = r"(?:секунд\w*|сек\.?)"
_TIME_MENTIONS_BY_LOCALE: dict[str, list[re.Pattern[str]]] = {
    "en": [
        re.compile(
            _EN_PREPOSITION
            + r"\s+(?:the\s+)?"
            + _TIMECODE
            + r"(?:\s*(?:mark|"
            + _EN_SECONDS
            + r"))?",
            re.IGNORECASE,
        ),
        re.compile(
            _EN_PREPOSITION
            + r"\s+(?:the\s+)?\d+(?:\.\d+)?(?:st|nd|rd|th)?\s*-?\s*"
            + _EN_SECONDS
            + r"(?:\s*mark)?",
            re.IGNORECASE,
        ),
        re.compile(r"\s*\(\s*" + _TIMECODE + r"\s*\)"),
        re.compile(r"\s*\(\s*\d+(?:\.\d+)?\s*" + _EN_SECONDS + r"\s*\)", re.IGNORECASE),
    ],
    "ky": [
        re.compile(
            r",?\s*" + _TIMECODE + r"(?:\s*(?:убагында|-?да|-?де|чамасында|ченде))?",
            re.IGNORECASE,
        ),
        # «3-секундада» (на 3-й секунде) и «12 секунд убагында»; «алгачкы 2 секундада»
        # (в первые 2 секунды) — не место, а длительность, остаётся.
        re.compile(r",?\s*\d+(?:[.,]\d+)?-" + _KY_SECONDS, re.IGNORECASE),
        re.compile(
            r",?\s*\d+(?:[.,]\d+)?\s*" + _KY_SECONDS + r"\s*(?:убагында|чамасында)",
            re.IGNORECASE,
        ),
        re.compile(r"\s*\(\s*" + _TIMECODE + r"\s*\)"),
    ],
}


def strip_time_mentions(text: str, t: ReportTexts | None = None) -> str:
    """Убирает из текста совета упоминания секунд и тайм-кодов (по языку отчёта)."""
    cleaned = text
    patterns = (
        _TIME_MENTIONS if t is None else _TIME_MENTIONS_BY_LOCALE.get(t.locale, _TIME_MENTIONS)
    )
    for pattern in patterns:
        cleaned = pattern.sub("", cleaned)
    cleaned = re.sub(r"\s+([,.;:!?])", r"\1", cleaned)
    cleaned = re.sub(r",\s*([.;!?])", r"\1", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return cleaned


DISCLAIMER = texts("ru").disclaimer
CALIBRATION_NOTE = texts("ru").calibration_note
AI_LABEL = "по оценке ИИ"
ESTIMATE_LABEL = "оценка"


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
    t: ReportTexts,
) -> CriterionReport:
    weight = config.criteria[key].measured_weight
    ai_score = float(ai.score)
    labels = [AI_LABEL]
    if key == "cta" and not cta_present:
        # Призыва нет — критерий не может быть «средним», как бы ИИ его ни оценил.
        cap = config.rules.cta_absent_max_score
        if ai_score > cap:
            ai_score = float(cap)
            labels.append(t.cta_cap_label.format(cap=cap))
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
    fix = strip_time_mentions(ai.fix, t) if score < config.advice.max_score else ""
    evidence = ai.evidence_sec
    if evidence is not None:
        evidence = round(min(evidence, duration_sec), 1)

    return CriterionReport(
        key=key,
        title=t.criteria[key],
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


def _timecode(seconds: float) -> str:
    total = max(round(seconds), 0)
    return f"{total // 60}:{total % 60:02d}"


def _advice(
    criteria: list[CriterionReport],
    analysis: VideoAnalysis,
    config: ScoringConfig,
    t: ReportTexts,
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
            place = t.advice_at_end.format(time=_timecode(evidence))
        elif evidence is None:
            continue
        else:
            place = t.advice_at.format(time=_timecode(evidence))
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
                title=t.loudness_title,
                text=t.loudness_text.format(lufs=t.number(lufs)),
                evidence_sec=None,
                # Самый низкий приоритет: это измерение всей смеси, а не вывод о голосе.
                impact=0.0,
                source="измерено",
            )
        )
    return items


def _main_weakness(
    criteria: list[CriterionReport], config: ScoringConfig, t: ReportTexts
) -> MainWeakness | None:
    """Самый слабый критерий ниже порога verdict.weak_criterion_below."""
    weak = [item for item in criteria if item.score < config.verdict.weak_criterion_below]
    if not weak:
        return None
    item = min(weak, key=lambda criterion: criterion.score)
    return MainWeakness(
        title=t.main_weakness_title,
        criterion=item.key,
        criterion_title=item.title,
        score=item.score,
        text=t.weakness_text.format(title=item.title, score=item.score, reason=item.reason),
        evidence_sec=item.evidence_sec,
    )


def _observations(ai: AiReviewResult, t: ReportTexts) -> list[ObservationReport]:
    obs = ai.observations
    # Только разборчивость и чистота голоса: громкость измеряется кодом отдельно.
    audio = t.out_of_100.format(score=obs.audio_quality_score)
    if obs.audio_issues:
        audio += ": " + "; ".join(obs.audio_issues)
    cta = t.no
    if obs.cta_present:
        present = t.extra["cta_present"]
        cta = t.cta_at.format(sec=f"{obs.cta_sec:.0f}") if obs.cta_sec is not None else present
    position = t.subtitle_positions[obs.subtitles_position]
    if obs.subtitles_position_frames:
        numbers = ", ".join(str(number) for number in obs.subtitles_position_frames)
        position += " (" + t.frames.format(numbers=numbers) + ")"
    return [
        ObservationReport(key="topic", title=t.observation_titles["topic"], value=obs.topic),
        ObservationReport(
            key="burned_subtitles",
            title=t.observation_titles["burned_subtitles"],
            value=t.subtitle_values[obs.burned_subtitles],
        ),
        ObservationReport(
            key="subtitles_position",
            title=t.observation_titles["subtitles_position"],
            value=position,
        ),
        ObservationReport(
            key="face_in_first_3s",
            title=t.observation_titles["face_in_first_3s"],
            value=t.yes if obs.face_in_first_3s else t.no,
        ),
        ObservationReport(
            key="audio_quality", title=t.observation_titles["audio_quality"], value=audio
        ),
        ObservationReport(key="cta", title=t.observation_titles["cta"], value=cta),
    ]


def _measured_values(
    analysis: VideoAnalysis, speech: SpeechMetrics, t: ReportTexts
) -> list[MeasuredValue]:
    m = t.measured_titles
    probe = analysis.probe
    metrics = analysis.metrics
    values = [
        MeasuredValue(
            key="duration",
            title=m["duration"],
            value=t.seconds.format(value=f"{probe.duration_sec:.1f}"),
        ),
        MeasuredValue(
            key="resolution",
            title=m["resolution"],
            value=f"{probe.width}×{probe.height}, {t.orientations[probe.orientation]}",
        ),
    ]
    if metrics.cuts is not None:
        values += [
            MeasuredValue(
                key="cuts",
                title=m["cuts"],
                value=t.about.format(value=metrics.cuts.cut_count),
                label=ESTIMATE_LABEL,
            ),
            MeasuredValue(
                key="avg_shot",
                title=m["avg_shot"],
                value=t.about.format(
                    value=t.seconds.format(value=f"{metrics.cuts.avg_shot_length_sec:.1f}")
                ),
                label=ESTIMATE_LABEL,
            ),
        ]
    audio = metrics.audio
    if audio is not None:
        if audio.integrated_lufs is not None:
            values.append(
                MeasuredValue(
                    key="loudness", title=m["loudness"], value=f"{audio.integrated_lufs:.1f} LUFS"
                )
            )
        if audio.loudness_range_lu is not None:
            values.append(
                MeasuredValue(
                    key="loudness_range",
                    title=m["loudness_range"],
                    value=f"{audio.loudness_range_lu:.1f} LU",
                )
            )
        if audio.true_peak_dbtp is not None:
            values.append(
                MeasuredValue(
                    key="true_peak",
                    title=m["true_peak"],
                    value=f"{audio.true_peak_dbtp:.1f} dBTP",
                )
            )
        if audio.true_peak_over_limit is not None:
            values.append(
                MeasuredValue(
                    key="overload",
                    title=m["overload"],
                    value=t.extra["cta_present"] if audio.true_peak_over_limit else t.no,
                )
            )
        values.append(
            MeasuredValue(
                key="silence", title=m["silence"], value=f"{audio.silence_ratio * 100:.0f}%"
            )
        )
    else:
        values.append(MeasuredValue(key="audio", title=m["audio"], value=t.no))
    if speech.word_count:
        if speech.words_per_minute is not None:
            values.append(
                MeasuredValue(
                    key="wpm",
                    title=m["wpm"],
                    value=t.wpm.format(value=f"{speech.words_per_minute:.0f}"),
                )
            )
        if speech.first_word_sec is not None:
            values.append(
                MeasuredValue(
                    key="first_word",
                    title=m["first_word"],
                    value=t.first_word.format(value=f"{speech.first_word_sec:.1f}"),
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
    language: Locale = "ru",
) -> ReviewReport:
    """Отчёт; тексты кода — на языке language (тексты ИИ уже на нём, см. ai_prompts)."""
    t = texts(language)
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
            t=t,
        )
        for key in CRITERIA
    ]
    by_key: dict[str, float] = {item.key: float(item.score) for item in criteria}
    by_key[FORMAT_COMPONENT] = format_score(analysis, config)

    subscores = [
        SubscoreReport(
            key=key,
            title=t.subscores[key],
            score=_clamp_score(
                sum(weight * by_key[name] for name, weight in config.subscores[key].items())
            ),
            note=t.trend_note if key == "trend" else None,
        )
        for key in SUBSCORES
    ]
    total = _clamp_score(sum(config.final_weights[item.key] * item.score for item in subscores))
    verdict = _verdict(total, config)
    weakness = _main_weakness(criteria, config, t)
    verdict_note: str | None = None
    if weakness is not None and verdict == "high":
        # Балл не меняется (веса не трогаем), но «высокий потенциал» при провале одного
        # из критериев вводил бы в заблуждение.
        verdict = "medium"
        verdict_note = t.verdict_note.format(
            criterion=weakness.criterion_title, limit=config.verdict.weak_criterion_below
        )

    return ReviewReport(
        score=total,
        verdict=verdict,
        verdict_title=t.verdicts[verdict],
        verdict_note=verdict_note,
        main_weakness=weakness,
        disclaimer=t.disclaimer,
        calibrated=config.calibrated,
        calibration_note=None if config.calibrated else t.calibration_note,
        subscores=subscores,
        criteria=criteria,
        advice=_advice(criteria, analysis, config, t),
        observations=_observations(ai, t),
        measured=_measured_values(analysis, speech, t),
        model_versions=model_versions,
        usage=usage,
    )
