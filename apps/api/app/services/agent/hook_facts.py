"""Варианты хука: каждое существительное — из речи первых 30 секунд или из темы ролика.

До 25.11.2026 такая проверка была только в coach_eval.py (на примерном отчёте); в приложении
варианты не проверялись. Слова сравниваются по начальной форме (pymorphy3): «автосалоном» и
«автосалон» — одно слово. Латиница (Mazda, Carbon) и числа — по написанию. Нет словаря —
проверка выключена.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

HOOK_SPEECH_SEC = 30.0
_HOOK = re.compile(r"хук|перв\w+ фраз|начал\w+ ролик", re.IGNORECASE)
# Просьба написать варианты, а не вопрос «почему хук слабый» (там пункты — шаги, не варианты).
_REWRITE = re.compile(r"перепи[шс]|вариант|придума|предлож|напиш|сформулир", re.IGNORECASE)
_QUOTED = re.compile(r"«([^»]+)»|[\"“„]([^\"“”„]+)[\"“”]")
_ITEM = re.compile(r"\s*\d{1,2}\)\s+")
_ADVICE = re.compile(r"\[совет:([a-z0-9_-]{1,40})\]")
HOOK_ADVICE = "ai-hook"
# Слова о самой правке, а не о ролике: «перезапиши первую фразу: …».
_EDITING = frozenset(
    {"хук", "фраза", "вариант", "начало", "ролик", "видео", "акцент", "секунда", "вопрос", "речь"}
)
_TOKEN = re.compile(r"[A-Za-zА-Яа-яЁё]+(?:-[A-Za-zА-Яа-яЁё]+)*|\d+")


def is_hook_request(text: str) -> bool:
    return bool(_HOOK.search(text) and _REWRITE.search(text))


@dataclass(frozen=True)
class HookVocabulary:
    lemmas: frozenset[str]
    tokens: frozenset[str]


def build_vocabulary(speech: Iterable[str], topic: str, morph: Any) -> HookVocabulary:
    tokens = {token.lower() for text in (*speech, topic) for token in _TOKEN.findall(str(text))}
    lemmas: set[str] = set()
    for token in tokens:
        if re.search(r"[а-яё]", token):
            lemmas |= {parse.normal_form for parse in morph.parse(token)}
    return HookVocabulary(frozenset(lemmas), frozenset(tokens))


def invented_nouns(variant: str, vocabulary: HookVocabulary, morph: Any) -> list[str]:
    """Существительные, имена и числа варианта, которых нет в речи и теме."""
    found: list[str] = []
    for token in _TOKEN.findall(variant):
        lower = token.lower()
        if lower in vocabulary.tokens or lower in found:
            continue
        if re.search(r"[а-яё]", lower):
            parses = morph.parse(lower)
            if not parses or str(parses[0].tag.POS) != "NOUN":
                continue
            if any(p.normal_form in vocabulary.lemmas | _EDITING for p in parses):
                continue
        found.append(lower)
    return found


def quoted(text: str) -> list[str]:
    return [first or second for first, second in _QUOTED.findall(text)]


def variants(text: str) -> list[str]:
    """Варианты хука: всё в кавычках, а пункт списка без кавычек — целиком (до 25.11.2026
    варианты без «» не проверялись)."""
    found = quoted(text)
    for line in text.split("\n"):
        item = _ITEM.match(line)
        advice = set(_ADVICE.findall(line))
        # Пункт с советом не про хук («добавь призыв…») — шаг, а не вариант хука.
        if item and not _QUOTED.search(line) and advice <= {HOOK_ADVICE}:
            found.append(re.sub(r"\d{1,2}:[0-5]\d", " ", _ADVICE.sub(" ", line[item.end() :])))
    return found


def invented_in_answer(text: str, vocabulary: HookVocabulary, morph: Any) -> list[str]:
    found: list[str] = []
    for variant in variants(text):
        found += [word for word in invented_nouns(variant, vocabulary, morph) if word not in found]
    return found
