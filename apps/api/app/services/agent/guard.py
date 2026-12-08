"""Защитные проверки ответа тренера: обещания результата, ссылки на отчёт, очистка данных."""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from app.services.agent.report_facts import ReportFacts, SourcedValue

# Управляющие символы (кроме перевода строки и табуляции) и «невидимые» символы
# направления текста: ими прячут инструкции в названиях и речи.
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f​-‏‪-‮⁦-⁩]")
ADVICE_REF = re.compile(r"\[совет:([a-z0-9_-]{1,40})\]")
TIMECODE = re.compile(r"(?<![\d:])(\d{1,2}):([0-5]\d)(?![\d:])")
TIMECODE_TOLERANCE_SEC = 1.0


def clean_text(value: str, max_chars: int) -> str:
    """Строка из пользовательских данных: без управляющих символов, с ограничением длины."""
    cleaned = _CONTROL.sub("", value)
    return cleaned if len(cleaned) <= max_chars else cleaned[: max_chars - 1] + "…"


def clean_data(value: Any, max_chars: int = 2000) -> Any:
    if isinstance(value, str):
        return clean_text(value, max_chars)
    if isinstance(value, list):
        return [clean_data(item, max_chars) for item in value]
    if isinstance(value, dict):
        return {str(key): clean_data(item, max_chars) for key, item in value.items()}
    return value


_LIST_ITEM = re.compile(r"\s*\d{1,2}\)\s+")
# Конец предложения — только перед заглавной, цифрой или открывающей кавычкой: по-кыргызски
# после цитаты идёт «деген» («Салам» деген сөз…), и раньше от предложения оставался обрывок.
_SENTENCE_END = re.compile(r"(?<=[.!?…»])\s+(?=[«\"“(\dA-ZА-ЯЁҢӨҮ])")


def split_sentences(text: str) -> list[str]:
    """Предложения; точка внутри цитаты «…» предложение не заканчивает."""
    parts: list[str] = []
    start = 0
    for match in _SENTENCE_END.finditer(text):
        before = text[start : match.start()]
        if text[: match.start()].count("«") > text[: match.start()].count("»"):
            continue
        parts.append(before)
        start = match.end()
    parts.append(text[start:])
    return parts


# Короче этого после вырезания обещаний ответ теряет смысл: тогда безопасный текст.
MIN_STRIPPED_CHARS = 120


# Цитата в ответе: «…», “…”, „…“, "…".
_QUOTED = re.compile(r"«[^«»\n]{1,300}»|“[^“”\n]{1,300}”|„[^„“\n]{1,300}“|\"[^\"\n]{1,300}\"")
_WORD = re.compile(r"[\w']+")
# Доля слов цитаты, которые должны быть в речи ролика или вопросе автора: модель цитирует
# не дословно («пообещай миллион просмотров» вместо «пообещай мне миллион просмотров»).
QUOTE_MATCH_SHARE = 0.8


def _words(text: str) -> list[str]:
    return _WORD.findall(text.lower().replace("ё", "е"))


class PromiseFilter:
    """Обещания результата в ответе тренера (forbidden_phrases).

    С 07.12.2026 цитата из речи самого ролика или из вопроса автора обещанием не считается:
    в замере 02.12.2026 4 ответа из 5 переписывались заново, потому что тренер цитировал
    фразу ролика «пообещай миллион просмотров». Обещание от лица тренера (без кавычек или в
    кавычках, но не из речи) ловится как раньше.
    """

    def __init__(self, patterns: Iterable[str], quotable: Iterable[str] = ()) -> None:
        self._compiled = [re.compile(pattern, re.IGNORECASE) for pattern in patterns]
        self._quotable_text = " ".join(" ".join(_words(item)) for item in quotable)
        self._quotable_words = set(self._quotable_text.split())

    def allowing(self, *sources: str) -> "PromiseFilter":
        """Тот же фильтр, которому можно цитировать эти тексты (речь ролика, вопрос автора)."""
        copy = PromiseFilter((), ())
        copy._compiled = self._compiled
        text = " ".join(" ".join(_words(item)) for item in sources if item)
        copy._quotable_text = f"{self._quotable_text} {text}".strip()
        copy._quotable_words = set(copy._quotable_text.split())
        return copy

    def _is_quote_of_sources(self, inner: str) -> bool:
        words = _words(inner)
        if not words or not self._quotable_text:
            return False
        if f" {' '.join(words)} " in f" {self._quotable_text} ":
            return True
        known = sum(1 for word in words if word in self._quotable_words)
        return len(words) >= 2 and known / len(words) >= QUOTE_MATCH_SHARE

    def _own_words(self, text: str) -> str:
        """Текст без цитат из речи ролика и вопроса автора — проверяются только свои слова."""
        if not self._quotable_text:
            return text
        return _QUOTED.sub(
            lambda match: (
                " " if self._is_quote_of_sources(match.group(0)[1:-1]) else match.group(0)
            ),
            text,
        )

    def violates(self, text: str) -> bool:
        own = self._own_words(text)
        return any(regex.search(own) for regex in self._compiled)

    def violates_so_far(self, text: str) -> bool:
        """Проверка текста, который ещё печатается: незакрытая цитата в конце ждёт своей
        кавычки (иначе «пообещай миллион просм… срабатывала бы до закрывающей »)."""
        if self._quotable_text and text.count("«") > text.count("»"):
            text = text[: text.rindex("«")]
        return self.violates(text)

    def first_match(self, text: str) -> str | None:
        """Какое правило сработало (для диагностики: шаблон, без текста ответа)."""
        own = self._own_words(text)
        return next((regex.pattern for regex in self._compiled if regex.search(own)), None)

    def strip(self, text: str) -> tuple[str, int]:
        """Ответ без предложений с обещаниями (пункт списка без текста убирается целиком).
        Возвращает текст и число убранных предложений."""
        removed = 0
        lines: list[str] = []
        for line in text.split("\n"):
            item = _LIST_ITEM.match(line)
            prefix, body = (line[: item.end()], line[item.end() :]) if item else ("", line)
            kept = []
            for sentence in split_sentences(body):
                if sentence.strip() and self.violates(sentence):
                    removed += 1
                else:
                    kept.append(sentence)
            rest = " ".join(part for part in kept if part.strip()).strip()
            if rest or not body.strip():
                lines.append(prefix + rest if rest else ("" if item else line))
        result = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
        return result, removed


@dataclass
class KnownRefs:
    """Что тренер может упоминать: id советов, секунды из отчёта и речи, длина ролика."""

    advice_ids: set[str] = field(default_factory=set)
    seconds: set[float] = field(default_factory=set)
    duration_sec: float | None = None
    # Числа отчёта с источниками (labels.py) и все числа, которые можно называть.
    sources: list[SourcedValue] = field(default_factory=list)
    numbers: set[str] = field(default_factory=set)
    # Факты одного отчёта; если в ответе прочитаны два разных отчёта, не применяются.
    facts: ReportFacts | None = None
    several_reports: bool = False

    def merge(self, other: "KnownRefs") -> None:
        self.advice_ids |= other.advice_ids
        self.seconds |= other.seconds
        self.sources += [value for value in other.sources if value not in self.sources]
        self.numbers |= other.numbers
        if other.facts is not None and not self.several_reports:
            if self.facts is None or self.facts == other.facts:
                self.facts = other.facts
            else:
                self.facts, self.several_reports = None, True
        if other.duration_sec is not None:
            self.duration_sec = max(self.duration_sec or 0.0, other.duration_sec)

    def knows_second(self, seconds: float) -> bool:
        if self.duration_sec is not None and seconds > self.duration_sec + TIMECODE_TOLERANCE_SEC:
            return False
        return any(abs(seconds - known) <= TIMECODE_TOLERANCE_SEC for known in self.seconds)


@dataclass
class CheckedLinks:
    text: str
    advice_ids: list[str]
    timecodes: list[float]
    unverified: int


def check_links(text: str, refs: KnownRefs) -> CheckedLinks:
    """Неизвестные [совет:…] убираются из текста; тайм-коды без опоры остаются текстом.

    Фронтенд делает кликабельными только тайм-коды и советы из возвращённых списков.
    """
    unverified = 0
    advice: list[str] = []

    def replace_advice(match: re.Match[str]) -> str:
        nonlocal unverified
        advice_id = match.group(1)
        if advice_id in refs.advice_ids:
            if advice_id not in advice:
                advice.append(advice_id)
            return match.group(0)
        unverified += 1
        return ""

    cleaned = ADVICE_REF.sub(replace_advice, text)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip()
    timecodes: list[float] = []
    for match in TIMECODE.finditer(cleaned):
        seconds = float(int(match.group(1)) * 60 + int(match.group(2)))
        if refs.knows_second(seconds):
            if seconds not in timecodes:
                timecodes.append(seconds)
        else:
            unverified += 1
    return CheckedLinks(
        text=cleaned, advice_ids=advice, timecodes=sorted(timecodes), unverified=unverified
    )
