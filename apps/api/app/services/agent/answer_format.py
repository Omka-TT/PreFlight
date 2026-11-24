"""Приведение ответа тренера к правилам кодом, а не надеждой на модель.

- Шаги (пункты «1)», «2)») не начинаются с глаголов без действия («проверь», «убедись»,
  «послушай»): нарушение находит step_violations, цикл тренера один раз пишет ответ
  заново (loop.py).
- Ссылка на совет [совет:id] переносится в конец своего шага или абзаца: интерфейс рисует
  её значком, и посреди фразы вокруг значка оставались пустые места («звука ,»).
- Метка источника («по оценке ИИ», «измерено», «по измерению») убирается из середины
  фразы и ставится один раз в конце шага или абзаца, в скобках: «… на 0:52 (по оценке ИИ).»
- Шаг про громкость — последним и с оговоркой «ориентир справочный» (как в отчёте).
- Двойные пробелы и пробел перед знаком препинания убираются.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass

ADVICE_REF = re.compile(r"\[совет:[a-z0-9_-]{1,40}\]")
# Метка в скобках или «по оценке ИИ» / «по измерению» прямо в тексте.
_LABEL = re.compile(
    r"\s*\((по оценке ИИ|измерено приблизительно|измерено)\)"
    r"|\s*,?\s*\b(по оценке ИИ|по измерению)\b",
    re.IGNORECASE,
)
_CANONICAL = {
    "по оценке ии": "по оценке ИИ",
    "измерено приблизительно": "измерено приблизительно",
    "измерено": "измерено",
    "по измерению": "измерено",
}
# Пункт списка: «1) » в начале строки или после пробела/двоеточия.
_ITEM = re.compile(r"(?:^|(?<=\s))(\d{1,2})\)\s+", re.MULTILINE)
_END_PUNCT = re.compile(r"[.!?…]+$")
_LOUDNESS = re.compile(r"LUFS|громкост", re.IGNORECASE)
REFERENCE_NOTE = "ориентир справочный"


@dataclass
class Formatted:
    text: str
    moved_labels: int = 0
    moved_advice: int = 0
    loudness_moved: bool = False


def _items(block: str) -> tuple[str, list[str], list[str], str] | None:
    """Пункты списка в блоке: (текст до списка, пункты без хвостовых пробелов, разделители,
    текст после списка). Последний пункт кончается концом своей строки: следующая строка
    («Спроси про любой пункт…») — уже не пункт."""
    marks = list(_ITEM.finditer(block))
    if len(marks) < 2:
        return None
    prefix = block[: marks[0].start()]
    items: list[str] = []
    separators: list[str] = []
    suffix = ""
    for index, mark in enumerate(marks):
        if index + 1 < len(marks):
            end = marks[index + 1].start()
        else:
            newline = block.find("\n", mark.end())
            end = newline if newline != -1 else len(block)
            suffix = block[end:]
        raw = block[mark.start() : end]
        stripped = raw.rstrip()
        items.append(stripped)
        separators.append(raw[len(stripped) :])
    return prefix, items, separators, suffix


def step_starts(text: str) -> list[str]:
    """Первые слова пунктов списка, в нижнем регистре."""
    starts: list[str] = []
    for block in re.split(r"\n\s*\n", text):
        parsed = _items(block)
        if parsed is None:
            continue
        for item in parsed[1]:
            body = _ITEM.sub("", item, count=1)
            word = re.match(r"[А-ЯЁа-яё]+", body)
            if word:
                starts.append(word.group(0).lower())
    return starts


def step_violations(text: str, verbs: Iterable[str]) -> list[str]:
    forbidden = {verb.lower() for verb in verbs}
    return [word for word in step_starts(text) if word in forbidden]


def _tidy(text: str) -> str:
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"(?<=[^\s\d])[ \t]+([.,!?;:])(?=\s|$)", r"\1", text)
    text = re.sub(r"\(\s+", "(", text)
    return re.sub(r"\s+\)", ")", text)


def _unit(text: str, result: Formatted, *, loudness_note: bool = False) -> str:
    """Одна единица (пункт или абзац): метка и ссылки на советы — в конец."""
    markers = ADVICE_REF.findall(text)
    labels: list[str] = []

    def take_label(match: re.Match[str]) -> str:
        found = (match.group(1) or match.group(2) or "").lower()
        canonical = _CANONICAL.get(found, found)
        if canonical not in labels:
            labels.append(canonical)
        return ""

    body = ADVICE_REF.sub("", text)
    body = _LABEL.sub(take_label, body)
    body = _tidy(body).rstrip()
    ending = _END_PUNCT.search(body)
    punct = ending.group(0) if ending else ""
    core = body[: len(body) - len(punct)].rstrip(" ,;:—-")
    if loudness_note and REFERENCE_NOTE not in core.lower():
        core += f" — {REFERENCE_NOTE}"
    if labels:
        original_last = re.search(r"\((?:[^()]*)\)\s*" + re.escape(punct) + r"\s*$", text)
        if not (len(labels) == 1 and original_last and not markers):
            result.moved_labels += 1
        core += f" ({'; '.join(labels)})"
    if markers:
        stripped_end = text.rstrip().rstrip(".!?…")
        if not stripped_end.endswith(markers[-1]):
            result.moved_advice += 1
        core += " " + " ".join(dict.fromkeys(markers))
    if not markers and not labels and not (loudness_note and core != body):
        return text.rstrip()
    return core + (punct or ".")


def format_answer(text: str) -> Formatted:
    result = Formatted(text="")
    blocks = re.split(r"(\n\s*\n)", text)
    out: list[str] = []
    for position, block in enumerate(blocks):
        if position % 2 == 1:
            out.append(block)
            continue
        parsed = _items(block)
        if parsed is None:
            out.append(_unit(block, result) if block.strip() else block)
            continue
        prefix, items, separators, suffix = parsed
        first = _ITEM.match(items[0].lstrip())
        first_number = int(first.group(1)) if first else 1
        loud = [index for index, item in enumerate(items) if _LOUDNESS.search(item)]
        if len(loud) == 1 and loud[0] != len(items) - 1:
            items.append(items.pop(loud[0]))
            result.loudness_moved = True
        rendered: list[str] = []
        for offset, item in enumerate(items):
            body = _ITEM.sub("", item.lstrip(), count=1)
            is_loud = bool(_LOUDNESS.search(body)) and len(loud) == 1
            formatted = _unit(body, result, loudness_note=is_loud)
            rendered.append(f"{first_number + offset}) {formatted}")
        joined = prefix
        for offset, item in enumerate(rendered):
            joined += item + (separators[offset] if offset < len(rendered) - 1 else "")
        tail = ""
        if suffix.strip():
            lead = suffix[: len(suffix) - len(suffix.lstrip())]
            tail = lead + _unit(suffix.strip(), result)
        out.append(joined + separators[-1] + tail)
    result.text = _tidy("".join(out)).strip()
    return result
