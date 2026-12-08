"""Проверка слов тренера по словарю: что считается незнакомым, что пропускается."""

from typing import Any

import pytest

from app.services.agent.wordcheck import WordChecker

KNOWN = {"сделай", "перед", "публикацией", "проверку", "чек", "ролика", "кадре"}


class FakeMorph:
    def word_is_known(self, word: str, strict: bool = False) -> bool:
        return word in KNOWN


def _checker(morph: Any) -> WordChecker:
    checker = WordChecker()
    checker._morph = morph
    return checker


def test_made_up_word_is_found_and_names_hashtags_jargon_are_skipped() -> None:
    checker = _checker(FakeMorph())

    text = "Сделай новайс-чек перед публикацией. Мазда в кадре, #новайс, хук и хештеги."

    assert checker.unknown_words(text) == ["новайс-чек"]


def test_known_text_has_no_unknown_words() -> None:
    assert _checker(FakeMorph()).unknown_words("сделай проверку ролика") == []


def test_without_dictionary_check_is_off() -> None:
    checker = WordChecker()
    checker._unavailable = True

    assert checker.unknown_words("новайс-чек") == []


def test_real_dictionary_knows_russian_and_not_made_up_words() -> None:
    pytest.importorskip("pymorphy3")
    checker = WordChecker()

    assert checker.unknown_words("сделай короткую проверку ролика перед публикацией") == []
    assert checker.unknown_words("сделай новайс-чек") == ["новайс-чек"]
