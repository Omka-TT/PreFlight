"""Проверка ответа тренера на несуществующие русские слова («новайс-чек»).

Слово проверяется по словарю pymorphy3 (OpenCorpora). Ответ не перегенерируется: случай
только отмечается — число слов в логе, сами слова в meta сообщения (их видит
scripts/coach_runs.py). Ответы модели в лог не пишутся (CLAUDE.md).

Пропускаются: слова с заглавной буквы (имена, названия, начало фразы), короче 4 букв,
латиница, хештеги и слова из ALLOWED (жаргон авторов коротких видео). Если pymorphy3 не
установлен, проверка выключена: тренер работает как раньше, в лог одно предупреждение.
"""

import logging
import re
import threading
from typing import Any

logger = logging.getLogger(__name__)

MIN_LENGTH = 4
MAX_REPORTED = 10
# Слово кириллицей, можно через дефис; перед ним не буква и не «#» (хештеги пропускаем).
_WORD = re.compile(r"(?<![\w#])[а-яё]+(?:-[а-яё]+)*", re.IGNORECASE)
# Жаргон, которого нет в словаре, но который уместен в ответе тренера.
ALLOWED = frozenset(
    {
        "хештег",
        "хештеги",
        "хештегов",
        "хештегами",
        "хук",
        "хука",
        "хуке",
        "хуком",
        "хуки",
        "рилс",
        "шортс",
        "тикток",
        "тиктока",
        "тиктоке",
        "сторис",
        "монтажёр",
        "монтажёру",
        "залипательный",
        "кликбейт",
        "кликбейтный",
        "футаж",
        "футажи",
        "джамп-кат",
        "джамп-каты",
        # Есть в обычных словарях, но нет в OpenCorpora (замечено 24.11.2026).
        "тиховато",
        "громковато",
        "аудиодорожка",
        "аудиодорожке",
        "аудиодорожки",
        "аудиодорожку",
    }
)


class WordChecker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._morph: Any = None
        self._unavailable = False

    def _analyzer(self) -> Any:
        with self._lock:
            if self._morph is None and not self._unavailable:
                try:
                    import pymorphy3  # type: ignore[import-not-found,import-untyped,unused-ignore]

                    self._morph = pymorphy3.MorphAnalyzer()
                except Exception as exc:  # нет пакета или словаря
                    self._unavailable = True
                    logger.warning(
                        "Проверка слов тренера выключена: нет pymorphy3",
                        extra={"error": type(exc).__name__},
                    )
            return self._morph

    def unknown_words(self, text: str) -> list[str]:
        """Слова, которых нет в словаре, без повторов, в порядке появления."""
        morph = self._analyzer()
        if morph is None:
            return []
        found: list[str] = []
        for match in _WORD.finditer(text):
            word = match.group(0)
            if word[0].isupper() or len(word) < MIN_LENGTH:
                continue
            lower = word.lower()
            if lower in ALLOWED or lower in found:
                continue
            parts = [part for part in lower.split("-") if len(part) >= MIN_LENGTH]
            if any(not morph.word_is_known(part) for part in parts):
                found.append(lower)
                if len(found) >= MAX_REPORTED:
                    break
        return found


_checker = WordChecker()


def unknown_words(text: str) -> list[str]:
    return _checker.unknown_words(text)


def analyzer() -> Any:
    """Словарь pymorphy3 или None, если пакет не установлен."""
    return _checker._analyzer()
