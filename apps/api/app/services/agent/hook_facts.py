"""Новые формулировки тренера (хук, текст на экране, призыв): без выдуманных названий.

С 29.11.2026 (промпт v10, решение владельца) формулировки свободные: код не требует, чтобы
каждое существительное было из речи. Запрещены только выдуманные факты:
- числа — общая проверка чисел (answer_format.unknown_numbers);
- обещания результата — фильтр обещаний (forbidden_phrases);
- названия, имена и бренды — здесь: слово с заглавной буквы не в начале предложения или
  латиницей, которого нет в речи ролика и теме из отчёта.
Сравнение — по написанию и, если есть словарь pymorphy3, по начальной форме («Бишкеке» и
«Бишкек» — одно слово). До 29.11.2026 проверялись все существительные вариантов хука.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

# Сколько речи читается для проверки формулировок: вся речь ролика (до 3 минут).
HOOK_SPEECH_SEC = 600.0
_HOOK = re.compile(
    r"хук|перв\w+ фраз|начал\w+ ролик|\bhook|first\s+(?:line|sentence|phrase)|opening\s+line"
    r"|биринчи\s+сүйлөм|алгачкы\s+сөз|баштал\w+",
    re.IGNORECASE,
)
# Просьба написать варианты, а не вопрос «почему хук слабый» (там пункты — шаги, не варианты).
_REWRITE = re.compile(
    r"перепи[шс]|вариант|придума|предлож|напиш|сформулир"
    r"|rewrite|re-write|option|variant|come\s+up|suggest|write|кайра\s+жаз|жазып\s+бер|сунуш|ойлоп",
    re.IGNORECASE,
)
_QUOTED = re.compile(r"«([^»]+)»|[\"“„]([^\"“”„]+)[\"“”]")
_ITEM = re.compile(r"\s*\d{1,2}\)\s+")
_ADVICE = re.compile(r"\[совет:([a-z0-9_-]{1,40})\]")
HOOK_ADVICE = "ai-hook"
_TOKEN = re.compile(r"[A-Za-zА-Яа-яЁёҢңӨөҮү]+(?:-[A-Za-zА-Яа-яЁёҢңӨөҮү]+)*|\d+")
_SENTENCE = re.compile(r"(?<=[.!?…])\s+")
# Платформы и сам сервис — не выдуманные названия: «Подпишись, если смотришь в TikTok».
_KNOWN_NAMES = frozenset(
    {
        "tiktok",
        "тикток",
        "тиктоке",
        "reels",
        "рилс",
        "shorts",
        "шортс",
        "youtube",
        "ютуб",
        "ютубе",
        "instagram",
        "инстаграм",
        "инстаграме",
        "preflight",
        # «I» в английском — не имя.
        "i",
    }
)


def is_hook_request(text: str) -> bool:
    return bool(_HOOK.search(text) and _REWRITE.search(text))


@dataclass(frozen=True)
class HookVocabulary:
    lemmas: frozenset[str]
    tokens: frozenset[str]


def build_vocabulary(speech: Iterable[str], topic: str, morph: Any) -> HookVocabulary:
    tokens = {token.lower() for text in (*speech, topic) for token in _TOKEN.findall(str(text))}
    lemmas: set[str] = set()
    if morph is not None:
        for token in tokens:
            if re.search(r"[а-яё]", token):
                lemmas |= {parse.normal_form for parse in morph.parse(token)}
    return HookVocabulary(frozenset(lemmas), frozenset(tokens))


def _known(lower: str, vocabulary: HookVocabulary, morph: Any) -> bool:
    if lower in vocabulary.tokens or lower in _KNOWN_NAMES:
        return True
    if morph is not None and re.search(r"[а-яё]", lower):
        return any(parse.normal_form in vocabulary.lemmas for parse in morph.parse(lower))
    return False


def invented_names(text: str, vocabulary: HookVocabulary, morph: Any) -> list[str]:
    """Названия, имена и бренды формулировки, которых нет в речи и теме ролика."""
    found: list[str] = []
    # Латиница — признак названия только в кириллическом тексте; английская формулировка
    # вся латиницей, там признак — только заглавная буква не в начале предложения.
    cyrillic = bool(re.search(r"[А-Яа-яЁёҢңӨөҮү]", text))
    for sentence in _SENTENCE.split(text.strip()):
        tokens = _TOKEN.findall(sentence)
        for index, token in enumerate(tokens):
            if token.isdigit():
                continue
            latin = cyrillic and bool(re.search(r"[A-Za-z]", token))
            capital = token[:1].isupper() and index > 0
            lower = token.lower()
            if not (latin or capital) or lower in found or _known(lower, vocabulary, morph):
                continue
            found.append(lower)
    return found


def quoted(text: str) -> list[str]:
    return [first or second for first, second in _QUOTED.findall(text)]


def variants(text: str) -> list[str]:
    """Варианты хука: всё в кавычках, а пункт списка без кавычек — целиком."""
    found = quoted(text)
    for line in text.split("\n"):
        item = _ITEM.match(line)
        advice = set(_ADVICE.findall(line))
        # Пункт с советом не про хук («добавь призыв…») — шаг, а не вариант хука.
        if item and not _QUOTED.search(line) and advice <= {HOOK_ADVICE}:
            found.append(re.sub(r"\d{1,2}:[0-5]\d", " ", _ADVICE.sub(" ", line[item.end() :])))
    return found


def invented_in_answer(
    text: str, vocabulary: HookVocabulary, morph: Any, *, hook: bool = True
) -> list[str]:
    """Выдуманные названия в новых формулировках: варианты хука (hook) или любые тексты в «»."""
    found: list[str] = []
    for variant in variants(text) if hook else quoted(text):
        found += [word for word in invented_names(variant, vocabulary, morph) if word not in found]
    return found
