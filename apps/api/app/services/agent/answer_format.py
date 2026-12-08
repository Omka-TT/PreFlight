"""Ответ тренера приводится к отчёту и правилам кодом, а не надеждой на модель.

Проверки (по ним цикл тренера один раз пишет ответ заново, loop.py):
- step_violations — шаг без действия («проверь», «убедись», «послушай»);
- unknown_numbers — число, которого нет ни в отчёте, ни в данных инструментов, ни в вопросе.

Правка (polish), без модели:
- метки источника модели убираются, код ставит свои только у чисел отчёта (labels.py);
- предложения про громкость заменяются одним шагом из отчёта, последним: «Общая громкость
  −23,9 LUFS ниже типичного уровня … (ориентир справочный)…», без целевых чисел;
- секунда в шаге со ссылкой на совет — evidence_sec этого совета; секунды без опоры в отчёте
  и речи убираются;
- предложения с числами, которых нет в данных, убираются (после неудачного повтора);
- шаги со ссылками на советы идут в порядке отчёта;
- ссылка [совет:id] стоит после знака препинания: интерфейс рисует её значком, и перед точкой
  значок оставлял пустое место («ролика .»).
"""

import re
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, field

from app.core.locale import Locale
from app.services.agent.coach_texts import coach_texts
from app.services.agent.guard import TIMECODE, KnownRefs
from app.services.agent.labels import label_sentence, strip_labels
from app.services.agent.report_facts import (
    LOUDNESS_ADVICE,
    NUMBER,
    ReportFacts,
    normal_number,
)

ADVICE_REF = re.compile(r"\[совет:([a-z0-9_-]{1,40})\]")
REFERENCE_NOTE = "ориентир справочный"
NOTHING_CONFIRMED = (
    "В отчёте нет данных для точного ответа на этот вопрос. Спроси про конкретный совет из отчёта."
)
# Пункт списка: «1) ».
_ITEM = re.compile(r"(?:^|(?<=\s))(\d{1,2})\)\s+")
_LOUDNESS = re.compile(r"LUFS|громкост|loudness|катуулу", re.IGNORECASE)
_WHAT_ELSE = re.compile(
    r"^\W*(?:а\s+)?что\s+(?:ещ[её]|дальше|осталось)\W*$"
    r"|ещ[её]\s+(?:\w+\s+)?(?:улучш|исправ|доработ|подправ)"
    r"|(?:улучш|исправ|доработ|подправ)\w*\s+(?:\w+\s+)?ещ[её]\b"
    r"|что\s+осталось\s+(?:улучш|исправ|доработ)"
    r"|ещ[её]\s+(?:\w+\s+)?(?:замечани|совет|проблем|ошибк)"
    # Английский и кыргызский (этап 3).
    r"|^\W*(?:and\s+)?what\s+(?:else|next|is\s+left|now)\W*$"
    r"|(?:anything|what)\s+else\s+(?:to\s+|should\s+i\s+|can\s+i\s+)?(?:improve|fix|change)"
    r"|(?:improve|fix|change)\s+(?:\w+\s+)?(?:else|more)\b"
    r"|дагы\s+эмне|андан\s+кийин\s+эмне|эмне\s+калды|дагы\s+(?:\w+\s+)?(?:оңдо|жакшырт)",
    re.IGNORECASE,
)
# «На 0:53 — Добавь» → «На 0:53 — добавь» (в отчёте совет после тире с заглавной).
_CAPITAL_AFTER_DASH = re.compile(
    r"^((?:На|С|До|От|At|From|Around)\s+\d{1,2}:[0-5]\d\s+—\s+|\d{1,2}:[0-5]\d\s+убагында\s+—\s+"
    r"|(?:В конце ролика|At the end|Роликтин аягында)[^—\n]{0,30}—\s+)"
    r"([А-ЯЁA-ZҢӨҮ])(?=[а-яёa-zңөү])"
)
# Формат кадра — не тайм-код.
_ASPECT = re.compile(r"(?<![\d:])(?:9:16|16:9|1:1|4:5|3:4)(?![\d:])")
_DROP_TIMECODE = re.compile(
    r"(?:\b(?:на|с|со|до|от|около|после|в|к|ко|at|around|from|by|after)\s+)?(?<![\d:])(\d{1,2}):([0-5]\d)(?![\d:])"
    r"(?:\s*[—–-]\s+)?",
    re.IGNORECASE,
)
# Числа до десяти без единицы — счёт («2 варианта», «первые 3 секунды»), а не данные отчёта.
_UNIT_AFTER = re.compile(
    r"\s*(?:LUFS|LU\b|dB|дБ|%|балл|из\s+\d|слов|просмотр|склеек|склейк|points?\b|out\s+of\s+\d"
    r"|words|views|cuts|упай|сөз|көрүү|кесинди)",
    re.IGNORECASE,
)
_SMALL = 10
_STEPS = 3


@dataclass
class _Node:
    """Строка ответа: абзац, пункт списка или пустая строка."""

    text: str
    item: bool = False
    markers: list[str] = field(default_factory=list)


@dataclass
class Polished:
    text: str
    # Что исправлено: labels_removed, labels_added, labels_mixed, loudness, seconds, timecodes,
    # numbers, reordered.
    changes: Counter[str] = field(default_factory=Counter)
    removed_numbers: list[str] = field(default_factory=list)


def _parse(text: str) -> list[_Node]:
    nodes: list[_Node] = []
    for line in text.split("\n"):
        marks = list(_ITEM.finditer(line))
        if not line.strip() or not marks or (len(marks) < 2 and marks[0].start() > 0):
            nodes.append(_Node(line.strip()))
            continue
        if line[: marks[0].start()].strip():
            nodes.append(_Node(line[: marks[0].start()].strip()))
        for index, mark in enumerate(marks):
            end = marks[index + 1].start() if index + 1 < len(marks) else len(line)
            nodes.append(_Node(line[mark.end() : end].strip(), item=True))
    return nodes


def _sentences(text: str) -> list[str]:
    return [part for part in re.split(r"(?<=[.!?…])\s+", text) if part]


def step_starts(text: str) -> list[str]:
    """Первые слова пунктов списка, в нижнем регистре."""
    starts = (re.match(r"[А-ЯЁа-яёA-Za-zҢңӨөҮү]+", node.text) for node in _parse(text) if node.item)
    return [match.group(0).lower() for match in starts if match]


def step_violations(text: str, verbs: Iterable[str]) -> list[str]:
    forbidden = {verb.lower() for verb in verbs}
    return [word for word in step_starts(text) if word in forbidden]


def unknown_numbers(text: str, known: Collection[str]) -> list[str]:
    """Числа текста, которых нет в известных данных (по порядку, без повторов)."""
    cleaned = TIMECODE.sub(" ", _ASPECT.sub(" ", ADVICE_REF.sub(" ", text)))
    cleaned = re.sub(r"(?m)(?:^|(?<=\s))\d{1,2}\)\s", " ", cleaned)
    found: list[str] = []
    for match in NUMBER.finditer(cleaned):
        value = normal_number(match.group(0))
        if value in known or value in found:
            continue
        if (
            float(value) <= _SMALL
            and float(value).is_integer()
            and not _UNIT_AFTER.match(cleaned[match.end() :])
        ):
            continue
        found.append(value)
    return found


def without_loudness(text: str) -> str:
    """Текст без предложений про громкость (их заменяет шаг из отчёта)."""
    lines = (
        " ".join(s for s in _sentences(line) if not _LOUDNESS.search(s))
        for line in text.split("\n")
    )
    return "\n".join(lines)


def _tidy(text: str) -> str:
    # Markdown модели: `код` в тексте ответа не нужен (правило 13).
    text = text.replace("`", "")
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"[ \t]+([.,!?;:…])(?=\s|$)", r"\1", text)
    text = re.sub(r"\(\s+", "(", text)
    return re.sub(r"\s+\)", ")", text).strip()


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _clock(seconds: float) -> str:
    total = round(seconds)
    return f"{total // 60}:{total % 60:02d}"


def _fix_seconds(node: _Node, refs: KnownRefs, facts: ReportFacts, changes: Counter[str]) -> None:
    """Секунда шага с одним советом — из отчёта; прочие секунды без опоры убираются."""
    evidence = [facts.evidence[item] for item in node.markers if item in facts.evidence]
    own = evidence[0] if len(node.markers) == 1 and evidence else None
    duration = refs.duration_sec

    def seconds_of(match: re.Match[str]) -> float:
        return float(int(match.group(1)) * 60 + int(match.group(2)))

    def is_clock_time(match: re.Match[str]) -> bool:
        # «публикуй в 18:00» в коротком ролике — время суток, а не секунда.
        return int(match.group(1)) >= 7 and duration is not None and duration < 420

    codes = [m for m in TIMECODE.finditer(_ASPECT.sub("", node.text)) if not is_clock_time(m)]
    if own is not None and codes and all(abs(seconds_of(m) - own) > 1.0 for m in codes):
        wrong = codes[0].group(0)
        node.text = node.text.replace(wrong, _clock(own), 1)
        changes["seconds"] += 1

    def keep_or_drop(match: re.Match[str]) -> str:
        if (
            _ASPECT.search(match.group(0))
            or is_clock_time(match)
            or refs.knows_second(seconds_of(match))
        ):
            return match.group(0)
        changes["timecodes"] += 1
        return ""

    cleaned = _DROP_TIMECODE.sub(keep_or_drop, node.text)
    if cleaned != node.text:
        node.text = _capital(_tidy(cleaned).lstrip(" ,—–-"))


def _order_items(nodes: list[_Node], facts: ReportFacts, changes: Counter[str]) -> None:
    rank = {advice: index for index, advice in enumerate(facts.priority)}
    places = [index for index, node in enumerate(nodes) if node.item]
    ranked = [p for p in places if any(m in rank for m in nodes[p].markers)]
    if len(ranked) < 2:
        return
    ordered = sorted(
        (nodes[p] for p in ranked), key=lambda n: min(rank[m] for m in n.markers if m in rank)
    )
    if ordered != [nodes[p] for p in ranked]:
        changes["reordered"] += 1
        for place, node in zip(ranked, ordered, strict=True):
            nodes[place] = node


def _without_loudness(nodes: list[_Node], changes: Counter[str]) -> bool:
    """Убирает всё про громкость; True — тренер о ней писал."""
    mentioned = False
    for node in nodes:
        if LOUDNESS_ADVICE in node.markers:
            mentioned = True
            if node.item and node.markers == [LOUDNESS_ADVICE]:
                # Пункт целиком про громкость (в том числе повтор текста отчёта).
                changes["loudness"] += 1
                node.text, node.markers = "", []
                continue
            node.markers = [m for m in node.markers if m != LOUDNESS_ADVICE]
        sentences = _sentences(node.text)
        kept = [s for s in sentences if not _LOUDNESS.search(s)]
        if len(kept) != len(sentences):
            mentioned = True
            changes["loudness"] += len(sentences) - len(kept)
            node.text = " ".join(kept)
    return mentioned


def polish(
    text: str,
    refs: KnownRefs,
    *,
    question: str = "",
    advised: Sequence[str] = (),
    known_numbers: Collection[str] | None = None,
    drop_item: Callable[[str], bool] | None = None,
    locale: Locale = "ru",
) -> Polished:
    """Правка готового ответа. known_numbers — убрать предложения с прочими числами;
    drop_item — убрать пункты, не прошедшие проверку (варианты хука)."""
    result = Polished(text="")
    changes = result.changes
    stripped, changes["labels_removed"] = strip_labels(text)
    nodes = _parse(stripped)
    facts = refs.facts
    for node in nodes:
        node.markers = list(dict.fromkeys(ADVICE_REF.findall(node.text)))
        node.text = _tidy(ADVICE_REF.sub("", node.text))

    loudness = False
    if facts is not None:
        if facts.loudness_text is not None:
            loudness = _without_loudness(nodes, changes)
        for node in nodes:
            _fix_seconds(node, refs, facts, changes)
    if known_numbers is not None:
        for node in nodes:
            kept = []
            for sentence in _sentences(node.text):
                extra = unknown_numbers(sentence, known_numbers)
                if extra:
                    changes["numbers"] += 1
                    result.removed_numbers += extra
                else:
                    kept.append(sentence)
            node.text = " ".join(kept)
    if drop_item is not None:
        for node in nodes:
            if node.text and drop_item(_as_line(node)):
                changes["hook_variants"] += 1
                node.text = ""
                node.markers = []
    had_text = {id(node) for node in nodes if node.text}
    nodes = [n for n in nodes if id(n) in had_text or (not n.item and not n.markers)]
    if facts is not None:
        _order_items(nodes, facts, changes)
    for node in nodes:
        parts = []
        for sentence in _sentences(node.text):
            labelled = label_sentence(sentence, refs.sources, locale)
            changes["labels_mixed"] += labelled.mixed
            changes["labels_added"] += labelled.label is not None
            parts.append(labelled.text)
        node.text = " ".join(parts)

    if loudness and facts is not None and facts.loudness_text is not None:
        _add_loudness(nodes, facts)
    if facts is not None and facts.priority and is_what_else(question):
        # Первым — ближайший ещё не названный совет отчёта; иначе ответ собирает код.
        rest = [item for item in facts.priority if item not in advised]
        named = {marker for node in nodes for marker in node.markers}
        if not rest or rest[0] not in named:
            changes["what_else"] += 1
            result.text = what_else_answer(facts, advised, locale)
            return result
    result.text = _render(nodes) or NOTHING_CONFIRMED
    return result


def is_what_else(question: str) -> bool:
    return bool(_WHAT_ELSE.search(question))


# Ответ кодом (без модели) тоже заканчивается предложением следующего шага (промпт v10).
NEXT_STEP_OFFER = coach_texts("ru").next_step_offer


def what_else_answer(facts: ReportFacts, advised: Sequence[str], locale: Locale = "ru") -> str:
    """Ответ на «что ещё улучшить?» по отчёту: ещё не названные советы по порядку, а если
    названы все — честный список без «критичных проблем нет» (названо — не исправлено)."""
    t = coach_texts(locale)
    rest = [item for item in facts.priority if item not in advised]
    if rest:
        nodes = [_Node(t.what_else_next)]
        nodes += [_Node(facts.advice_texts[a], item=True, markers=[a]) for a in rest[:_STEPS]]
        return _render(nodes)
    if not facts.priority:
        strong = t.strong_tail.format(strong=", ".join(facts.strong)) if facts.strong else ""
        return t.what_else_none.format(strong=strong)
    titles = ", ".join(_lower_first(facts.advice_titles[a]) for a in facts.priority)
    text = t.what_else_all.format(titles=titles)
    return _with_markers(_Node(text, markers=list(facts.priority))) + "\n\n" + t.next_step_offer


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:]


def _add_loudness(nodes: list[_Node], facts: ReportFacts) -> None:
    """Шаг про громкость из отчёта — последним пунктом (или отдельным абзацем)."""
    assert facts.loudness_text is not None
    step = _Node(facts.loudness_text, markers=[LOUDNESS_ADVICE])
    if not any(node.text for node in nodes):
        nodes.clear()
        nodes.append(step)
        return
    last = max((index for index, node in enumerate(nodes) if node.item), default=None)
    if last is None:
        # Вопрос о следующем шаге (промпт v10) остаётся последней строкой.
        texts = [index for index, node in enumerate(nodes) if node.text]
        offer = texts[-1] if texts and nodes[texts[-1]].text.rstrip().endswith("?") else None
        if offer is not None:
            nodes[offer:offer] = [_Node(""), step, _Node("")]
        else:
            nodes += [_Node(""), step]
    else:
        step.item = True
        nodes.insert(last + 1, step)


def _as_line(node: _Node) -> str:
    """Строка для проверки вариантов хука: пункт — с номером и ссылками, как в ответе."""
    marks = "".join(f" [совет:{marker}]" for marker in node.markers)
    return f"1) {node.text}{marks}" if node.item else node.text


def _render(nodes: list[_Node]) -> str:
    lines: list[str] = []
    number = 0
    for node in nodes:
        if not node.item:
            if node.text:
                number = 0
            lines.append(_with_markers(node))
            continue
        number += 1
        lines.append(f"{number}) {_with_markers(node)}")
    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _with_markers(node: _Node) -> str:
    text = _CAPITAL_AFTER_DASH.sub(lambda m: m.group(1) + m.group(2).lower(), _tidy(node.text))
    if not node.markers:
        return text
    if text and text[-1] not in ".!?…:":
        text += "."
    return f"{text} {' '.join(f'[совет:{marker}]' for marker in node.markers)}"


_SENTENCE_END_AT = re.compile(r"[.!?…»)\]](?=\s|$)")


def trim_unfinished(text: str) -> str:
    """Оборванный хвост ответа (предел токенов) — до конца последнего законченного
    предложения или пункта. Без единого конца предложения — как есть (лучше обрывок, чем
    пусто: решает вызывающий)."""
    stripped = text.rstrip()
    if not stripped or stripped[-1] in ".!?…»)]":
        return stripped
    ends = list(_SENTENCE_END_AT.finditer(stripped))
    if not ends:
        return stripped
    return stripped[: ends[-1].end()].rstrip()
