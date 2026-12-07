"""Тексты кода в готовом отчёте — на языке запроса (обратная связь владельца 05.12.2026).

Отчёты неизменяемы и хранятся на языке, на котором сделаны (русские — все отчёты до этапа 3).
При показе тексты, которые написал код (заголовки, вердикт и его пояснение, значения измерений
и наблюдений, начало советов «На 0:12 — …»), переводятся на язык интерфейса по шаблонам
report_texts: шаблон языка отчёта разбирается, значения подставляются в шаблон языка запроса.
Тексты ИИ (причины, советы после тире, тема, замечания о звуке) остаются как есть: их писала
модель на языке отчёта. Незнакомое значение остаётся без изменений.
"""

import re
from collections.abc import Callable

from app.core.locale import Locale
from app.schemas.review import ReviewReport
from app.services.report_texts import ReportTexts, texts

LOCALES: tuple[Locale, ...] = ("ru", "en", "ky")


def report_language(rubric_version: str | None) -> Locale:
    """Язык отчёта по версии рубрики: «…-en», «…-ky», иначе русский (как до этапа 3)."""
    for locale in LOCALES:
        if rubric_version and rubric_version.endswith(f"-{locale}"):
            return locale
    return "ru"


def _template(pattern: str) -> re.Pattern[str]:
    """Шаблон «{value} с» → регулярное выражение с именованными группами."""
    parts = re.split(r"\{(\w+)\}", pattern)
    regex = ""
    for index, part in enumerate(parts):
        regex += f"(?P<{part}>.+?)" if index % 2 else re.escape(part)
    return re.compile(f"^{regex}$", re.DOTALL)


def _convert(
    value: str,
    source: str,
    target: str,
    inner: Callable[[str], str] | None = None,
) -> str | None:
    """Значение по шаблону языка отчёта → шаблон языка запроса; не совпало — None."""
    match = _template(source).match(value)
    if match is None:
        return None
    groups = {key: inner(item) if inner else item for key, item in match.groupdict().items()}
    return target.format(**groups)


def _number(value: str, target: ReportTexts) -> str:
    """Десятичный разделитель языка запроса в тексте про громкость (значения измерений хранятся
    с точкой, запятую ставит фронтенд)."""
    if target.decimal_comma:
        return re.sub(r"(\d)\.(\d)", r"\1,\2", value)
    return re.sub(r"(\d),(\d)", r"\1.\2", value)


def _lookup(value: str, source: dict[str, str], target: dict[str, str]) -> str | None:
    for key, text in source.items():
        if text == value and key in target:
            return target[key]
    return None


def _seconds(value: str, s: ReportTexts, t: ReportTexts) -> str:
    converted = _convert(value, s.seconds, t.seconds)
    return converted if converted is not None else value


def _yes_no(value: str, s: ReportTexts, t: ReportTexts) -> str | None:
    if value == s.no:
        return t.no
    if value == s.yes:
        return t.yes
    if value == s.extra.get("cta_present"):
        return t.extra.get("cta_present", value)
    return None


def _observation(key: str, value: str, s: ReportTexts, t: ReportTexts) -> str:
    result: str | None = None
    if key == "burned_subtitles":
        result = _lookup(value, s.subtitle_values, t.subtitle_values)
    elif key == "subtitles_position":
        place, _, frames = value.partition(" (")
        result = _lookup(place, s.subtitle_positions, t.subtitle_positions)
        if result is not None and frames:
            numbers = _convert(frames.rstrip(")"), s.frames, t.frames)
            result += f" ({numbers if numbers is not None else frames.rstrip(')')})"
    elif key == "face_in_first_3s":
        result = _yes_no(value, s, t)
    elif key == "audio_quality":
        # «90 из 100: замечания ИИ» — число по шаблону, замечания как есть.
        head, colon, rest = value.partition(": ")
        converted = _convert(head, s.out_of_100, t.out_of_100)
        if converted is not None:
            result = converted + colon + rest
    elif key == "cta":
        result = _yes_no(value, s, t) or _convert(value, s.cta_at, t.cta_at)
    return result if result is not None else value


def _measured(key: str, value: str, s: ReportTexts, t: ReportTexts) -> str:
    result: str | None = None
    if key == "duration":
        result = _seconds(value, s, t)
    elif key == "resolution":
        size, _, orientation = value.partition(", ")
        local = _lookup(orientation, s.orientations, t.orientations)
        result = f"{size}, {local}" if local is not None else None
    elif key == "cuts":
        result = _convert(value, s.about, t.about)
    elif key == "avg_shot":
        result = _convert(value, s.about, t.about, lambda item: _seconds(item, s, t))
    elif key in ("overload", "audio"):
        result = _yes_no(value, s, t)
    elif key == "wpm":
        result = _convert(value, s.wpm, t.wpm)
    elif key == "first_word":
        result = _convert(value, s.first_word, t.first_word)
    return result if result is not None else value


def _advice_text(text: str, s: ReportTexts, t: ReportTexts) -> str:
    """«На 0:12 — совет ИИ»: переводится место до тире, совет остаётся."""
    place, dash, rest = text.partition(" — ")
    if not dash:
        return text
    for source, target in ((s.advice_at, t.advice_at), (s.advice_at_end, t.advice_at_end)):
        converted = _convert(place, source, target)
        if converted is not None:
            return f"{converted}{dash}{rest}"
    return text


def localize_report(report: ReviewReport, source: Locale, target: Locale) -> ReviewReport:
    """Копия отчёта с текстами кода на языке target; тот же язык — отчёт без изменений."""
    if source == target:
        return report
    s, t = texts(source), texts(target)
    data = report.model_copy(deep=True)

    data.verdict_title = t.verdicts.get(data.verdict, data.verdict_title)
    if data.disclaimer == s.disclaimer:
        data.disclaimer = t.disclaimer
    if data.calibration_note == s.calibration_note:
        data.calibration_note = t.calibration_note

    for subscore in data.subscores:
        subscore.title = t.subscores.get(subscore.key, subscore.title)
        if subscore.note == s.trend_note:
            subscore.note = t.trend_note

    for criterion in data.criteria:
        criterion.title = t.criteria.get(criterion.key, criterion.title)
        criterion.labels = [
            _convert(label, s.cta_cap_label, t.cta_cap_label) or label for label in criterion.labels
        ]

    for advice in data.advice:
        if advice.id == "measured-loudness":
            advice.title = t.loudness_title
            converted = _convert(
                advice.text, s.loudness_text, t.loudness_text, lambda item: _number(item, t)
            )
            advice.text = converted if converted is not None else advice.text
        else:
            advice.title = t.criteria.get(advice.criterion, advice.title)
            advice.text = _advice_text(advice.text, s, t)

    weakness = data.main_weakness
    if weakness is not None:
        old_title = weakness.criterion_title
        new_title = t.criteria.get(weakness.criterion, old_title)
        prefix = s.weakness_text.format(title=old_title, score=weakness.score, reason="")
        if weakness.text.startswith(prefix):
            reason = weakness.text[len(prefix) :]
            weakness.text = t.weakness_text.format(
                title=new_title, score=weakness.score, reason=reason
            )
        if weakness.title == s.main_weakness_title:
            weakness.title = t.main_weakness_title
        weakness.criterion_title = new_title
        if data.verdict_note:
            match = _template(s.verdict_note).match(data.verdict_note)
            if match is not None:
                data.verdict_note = t.verdict_note.format(criterion=new_title, limit=match["limit"])

    for observation in data.observations:
        observation.title = t.observation_titles.get(observation.key, observation.title)
        observation.value = _observation(observation.key, observation.value, s, t)

    for value in data.measured:
        value.title = t.measured_titles.get(value.key, value.title)
        value.value = _measured(value.key, value.value, s, t)

    return data
