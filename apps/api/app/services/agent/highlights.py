"""Выделение главных фраз в ответе тренера (промпт v10.7, 15.12.2026).

Модель отмечает 1-3 ключевые фразы как ==фраза== и не больше одной главной мысли как
==!фраза==. Интерфейс рисует их подчёркиванием (маркер, градиент, акцент) — только текстом,
без HTML: метки — обычные символы, разбирает их фронтенд (lib/coach-highlights.ts).

Проверки ответа (числа, обещания, хук, метки источника, тайм-коды) работают по тексту без
меток: метки снимаются до них (extract), а после всех правок возвращаются к тем же фразам
(apply). Фраза, которой после правок в тексте нет, теряет выделение.
"""

import re
from dataclasses import dataclass

# ==!фраза== — главная мысль (акцент), ==фраза== — ключевая фраза. Внутри — без переноса строки
# и без знака «=», чтобы «==» в формуле или стрелке не склеило пол-ответа.
MARK = re.compile(r"==(!?)([^=\n]{1,300}?)==")

MAX_HIGHLIGHTS = 3
MAX_ACCENTS = 1
MAX_PHRASE_CHARS = 120
MIN_PHRASE_CHARS = 3
# Короткий ответ (меньше стольких слов) — без выделений: там нечего выделять.
MIN_ANSWER_WORDS = 40
# Ссылку на совет и тайм-код внутри выделения не рисуем: они сами кнопки.
_NOT_INSIDE = re.compile(r"\[совет:|\n")
_WORD = re.compile(r"\w+")


@dataclass(frozen=True)
class Highlight:
    text: str
    accent: bool


def extract(text: str) -> tuple[str, list[Highlight]]:
    """Текст без меток и найденные фразы по порядку. Одиночные «==» без пары убираются."""
    found: list[Highlight] = []

    def keep(match: re.Match[str]) -> str:
        phrase = match.group(2).strip()
        if phrase:
            found.append(Highlight(phrase, match.group(1) == "!"))
        return match.group(2)

    plain = MARK.sub(keep, text)
    return plain.replace("==", ""), found


def _allowed(phrases: list[Highlight], answer: str) -> list[Highlight]:
    if len(_WORD.findall(answer)) < MIN_ANSWER_WORDS:
        return []
    chosen: list[Highlight] = []
    accents = 0
    for item in phrases:
        size = len(item.text)
        if size < MIN_PHRASE_CHARS or size > MAX_PHRASE_CHARS or _NOT_INSIDE.search(item.text):
            continue
        if any(item.text == other.text for other in chosen):
            continue
        accent = item.accent and accents < MAX_ACCENTS
        accents += int(accent)
        chosen.append(Highlight(item.text, accent))
        if len(chosen) == MAX_HIGHLIGHTS:
            break
    return chosen


def apply(text: str, phrases: list[Highlight]) -> str:
    """Возвращает метки к фразам, которые остались в тексте после всех правок: не больше трёх,
    один акцент, не длиннее 120 знаков, без ссылок на советы внутри; первое вхождение фразы,
    без пересечений с уже выделенными. Короткий ответ — без выделений."""
    text = text.replace("==", "")
    spans: list[tuple[int, int, bool]] = []
    for item in _allowed(phrases, text):
        start = text.find(item.text)
        while start != -1 and any(
            start < end and start + len(item.text) > begin for begin, end, _ in spans
        ):
            start = text.find(item.text, start + 1)
        if start == -1:
            continue
        spans.append((start, start + len(item.text), item.accent))
    for start, end, accent in sorted(spans, reverse=True):
        mark = "==!" if accent else "=="
        text = f"{text[:start]}{mark}{text[start:end]}=={text[end:]}"
    return text


def strip(text: str) -> str:
    """Текст без меток (для проверок и для ответов кода)."""
    return extract(text)[0]
