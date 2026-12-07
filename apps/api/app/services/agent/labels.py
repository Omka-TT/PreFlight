"""Метки источника в ответе тренера ставит код по отчёту, а не модель.

До 25.11.2026 код правил метки, которые написала модель, и портил текст: модель писала их в
квадратных скобках («[измерено + по оценке ИИ]»), код вырезал слова внутри и оставлял «[]» и
«[измерено +]»; потом метка абзаца менялась по любому числу абзаца («1080×1920» превращало
«призыв … (по оценке ИИ)» в «(измерено)»).

Теперь все метки модели убираются целиком, а код добавляет свою только к предложению с числом
отчёта, когда число однозначно узнаётся (рядом название или единица измерения), и только из
поля источника этого числа. Если в предложении числа из разных источников — метки нет (лучше
без метки, чем с неверной); такие случаи считаются.

Там же — согласование глаголов («перезапиши или дополнить») по словарю pymorphy3.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.core.locale import Locale
from app.services.agent.coach_texts import coach_texts
from app.services.agent.report_facts import NUMBER, SourcedValue, normal_number, numbers_in

_WORDS = (
    r"(?:по\s+измерениям\s+и\s+оценке\s+ИИ|измерено(?:\s+приблизительно)?"
    r"|по\s+оценке\s+ИИ|по\s+измерени(?:ю|ям)|оценка"
    # Метки на английском и кыргызском (этап 3): код ставит свои, модельные убираются.
    r"|measured(?:\s+roughly)?|AI\s+estimate|өлчөндү|болжолдуу\s+өлчөндү|ЖИ\s+баасы\s+боюнча"
    r"|өлчөө\s+жана\s+ЖИ\s+баасы\s+боюнча)"
)
# Метка модели в любых скобках: [измерено], (по оценке ИИ), [измерено + по оценке ИИ].
_BRACKETED = re.compile(
    rf"[ \t]*[\[(]\s*{_WORDS}(?:\s*[+;,/и&]\s*{_WORDS})*\s*[+;,/]?\s*[\])]", re.IGNORECASE
)
# Без скобок, но как метка: в конце фразы или сразу после тайм-кода.
_BARE = re.compile(
    r"[ \t]*,?[ \t]*\b(?:по\s+оценке\s+ИИ|по\s+измерени(?:ю|ям)|AI\s+estimate|ЖИ\s+баасы\s+боюнча)"
    r"\b(?=\s*(?:[.,;!?)]|$))|"
    r"(?<=[а-яё\d])[ \t]+по\s+измерени(?:ю|ям)\b",
    re.IGNORECASE | re.MULTILINE,
)
# Метка внутри скобок после числа: «(90 из 100, измерено + по оценке ИИ)» — так пишет код,
# и модель повторяет это за историей диалога.
_INSIDE = re.compile(rf"\s*,\s*{_WORDS}(?:\s*[+;,/и&]\s*{_WORDS})*(?=\s*\))", re.IGNORECASE)
# Остатки: «[]», «[+]», «()».
_EMPTY = re.compile(r"[ \t]*(?:\[[\s+;,]*\]|\([\s+;,]*\))")
_TIMECODE = re.compile(r"(?<![\d:])\d{1,2}:[0-5]\d(?![\d:])")
_UNIT = re.compile(
    r"\s*(?:LUFS|LU\b|dBTP|слов/мин|words/min|сөз/мүн|%|с\b|s\b|сек\w*|из\s+\d+|out\s+of\s+\d+|балл\w*)"
)
_VERB_PAIR = re.compile(r"\b([а-яё]{4,})\s+(или|и)\s+([а-яё]{4,})\b", re.IGNORECASE)


def strip_labels(text: str) -> tuple[str, int]:
    """Текст без меток модели и число убранных."""
    removed = 0
    for pattern in (_BRACKETED, _INSIDE, _BARE, _EMPTY):
        text, count = pattern.subn("", text)
        removed += count
    return text, removed


@dataclass
class Labelled:
    text: str
    label: str | None = None
    mixed: bool = False


def label_sentence(
    sentence: str, values: Sequence[SourcedValue], locale: Locale = "ru"
) -> Labelled:
    """Метка к предложению с числом отчёта — или без метки, если число не узнано."""
    numbers = numbers_in(_TIMECODE.sub(" ", sentence))
    if not numbers:
        return Labelled(sentence)
    lower = sentence.lower()
    labels: set[str] = set()
    matched: set[str] = set()
    for value in values:
        if not value.numbers <= numbers:
            continue
        named = any(stem in lower for stem in value.stems)
        unit = any(re.search(rf"{re.escape(u)}(?!\w)", sentence) for u in value.units)
        if named or unit or value.compound:
            labels.add(value.label)
            matched |= value.numbers
    if len(labels) != 1:
        return Labelled(sentence, mixed=len(labels) > 1)
    (label,) = labels
    shown = coach_texts(locale).labels.get(label, label)
    return Labelled(_attach(sentence, matched, shown), label)


def _attach(sentence: str, numbers: set[str], label: str) -> str:
    """Метка сразу у числа: «1080×1920 (измерено)», «(90 из 100, по оценке ИИ)»."""
    last = [m for m in NUMBER.finditer(sentence) if normal_number(m.group(0)) in numbers][-1]
    unit = _UNIT.match(sentence, last.end())
    end = unit.end() if unit else last.end()
    if sentence[end : end + 1] == ")":
        return f"{sentence[:end]}, {label}{sentence[end:]}"
    return f"{sentence[:end]} ({label}){sentence[end:]}"


def verb_mismatches(text: str, morph: Any) -> list[str]:
    """Пары «повелительное + инфинитив» через «и»/«или»: «перезапиши или дополнить»."""
    if morph is None:
        return []
    found: list[str] = []
    for match in _VERB_PAIR.finditer(text):
        first, second = match.group(1).lower(), match.group(3).lower()
        moods = []
        for word in (first, second):
            tags = {str(parse.tag.POS) + "|" + str(parse.tag.mood) for parse in morph.parse(word)}
            if any(tag.startswith("VERB|impr") for tag in tags):
                moods.append("impr")
            elif any(tag.startswith("INFN") for tag in tags):
                moods.append("infn")
            else:
                moods.append("other")
        if set(moods) == {"impr", "infn"}:
            found.append(match.group(0).lower())
    return found
