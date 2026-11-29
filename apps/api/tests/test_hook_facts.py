"""Новые формулировки тренера: свободные слова можно, выдуманные названия и бренды — нет
(решение владельца 29.11.2026, промпт v10)."""

import pytest

from app.services.agent.hook_facts import (
    build_vocabulary,
    invented_in_answer,
    invented_names,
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


def test_free_wording_with_names_from_the_video_is_allowed() -> None:
    # Новые слова («тайный», «гараж», «знают») — можно; Mazda и NFS есть в речи.
    variant = "Только один из ста фанатов NFS знает про тайный гараж Mazda"

    assert invented_names(variant, VOCABULARY, MORPH) == []


def test_invented_brands_and_names_are_found() -> None:
    assert invented_names("Тайный гараж Porsche, о котором молчит Илон", VOCABULARY, MORPH) == [
        "porsche",
        "илон",
    ]


def test_first_word_of_sentence_and_platforms_are_not_names() -> None:
    variant = "Смотри до конца. Сохрани, чтобы найти в TikTok"

    assert invented_names(variant, VOCABULARY, MORPH) == []


def test_name_in_another_form_is_the_same_name() -> None:
    vocabulary = build_vocabulary(["Я живу в Бишкеке"], "", MORPH)

    assert invented_names("Лучший вид на Бишкек", vocabulary, MORPH) == []


def test_without_dictionary_names_are_compared_by_spelling() -> None:
    vocabulary = build_vocabulary(SPEECH, TOPIC, None)

    assert invented_names("Секрет Mazda и BMW", vocabulary, None) == ["bmw"]


def test_any_quoted_wording_is_checked_outside_hook_requests() -> None:
    answer = "На экран поставь «Секрет Mazda», а в финал — «Подпишись на канал Ferrari»."

    assert invented_in_answer(answer, VOCABULARY, MORPH, hook=False) == ["ferrari"]


def test_hook_question_is_recognized() -> None:
    assert is_hook_request("Перепиши мне хук")
    assert is_hook_request("Предложи варианты первой фразы")
    # Вопрос о хуке — шаги, а не варианты: слова пунктов не проверяются.
    assert not is_hook_request("Почему у меня низкий хук?")
    assert not is_hook_request("Что с громкостью?")


def test_step_of_another_advice_is_not_a_variant() -> None:
    answer = "1) На 0:53 — добавь предложение подписаться на канал. [совет:ai-cta]"

    assert invented_in_answer(answer, VOCABULARY, MORPH) == []


def test_list_variants_without_guillemets_are_checked_for_hook() -> None:
    answer = (
        'Сейчас: "Наверняка заядлые фанаты серии NFS".\n\n'
        "1) В Need for Speed Carbon есть секретный салон Mazda.\n"
        "2) Тайный гараж Lamborghini открывается чит-кодом. [совет:ai-hook]"
    )

    assert invented_in_answer(answer, VOCABULARY, MORPH) == ["lamborghini"]
