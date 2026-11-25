"""Варианты хука: существительные только из речи 0-30 с и темы."""

import pytest

from app.services.agent.hook_facts import (
    build_vocabulary,
    invented_in_answer,
    invented_nouns,
    is_hook_request,
)

pymorphy3 = pytest.importorskip("pymorphy3")
MORPH = pymorphy3.MorphAnalyzer()
# Речь ролика из проверки владельца 25.11.2026 (по ней «чит-код» — факт ролика).
SPEECH = [
    "Наверняка заядлые фанаты серии NFS слышали о секретном салоне Mazda в Need for Speed Carbon",
    "который открывается с помощью чит-кода в главном меню находясь на пункте настроек",
]
TOPIC = "Секретный автосалон Mazda в Need for Speed Carbon"
VOCABULARY = build_vocabulary(SPEECH, TOPIC, MORPH)


def test_words_of_speech_and_topic_in_any_form_are_allowed() -> None:
    variant = "Как открыть секретный автосалон Mazda в Need for Speed Carbon с помощью чит-кода"

    assert invented_nouns(variant, VOCABULARY, MORPH) == []


def test_invented_nouns_names_and_numbers_are_found() -> None:
    assert invented_nouns("Тайна гаража Porsche за 5 минут", VOCABULARY, MORPH) == [
        "тайна",
        "гаража",
        "porsche",
        "5",
        "минут",
    ]


def test_only_quoted_variants_are_checked() -> None:
    answer = "Сделай акцент на тайне: «Секретный салон Mazda». Или: «Гараж Mazda»."

    assert invented_in_answer(answer, VOCABULARY, MORPH) == ["гараж"]


def test_hook_question_is_recognized() -> None:
    assert is_hook_request("Перепиши мне хук")
    assert is_hook_request("Предложи варианты первой фразы")
    # Вопрос о хуке — шаги, а не варианты: слова пунктов не проверяются.
    assert not is_hook_request("Почему у меня низкий хук?")
    assert not is_hook_request("Что с громкостью?")


def test_step_of_another_advice_is_not_a_variant() -> None:
    answer = "1) На 0:53 — добавь предложение подписаться на канал. [совет:ai-cta]"

    assert invented_in_answer(answer, VOCABULARY, MORPH) == []


def test_variants_without_guillemets_are_checked_too() -> None:
    # Ответ 25.11.2026: первая фраза в прямых кавычках, варианты — пунктами без кавычек.
    answer = (
        'Сейчас: "Наверняка заядлые фанаты серии NFS".\n\n'
        "1) В Need for Speed Carbon есть секретный салон Mazda, который открывается через "
        "чит-код.\n"
        "2) Перезапиши фразу: тайный гараж Mazda на 0:01. [совет:ai-hook]"
    )

    assert invented_in_answer(answer, VOCABULARY, MORPH) == ["гараж"]
