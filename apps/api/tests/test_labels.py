"""Метки источника: метки модели убираются целиком, код ставит свои по числам отчёта."""

import pytest

from app.services.agent.labels import label_sentence, strip_labels, verb_mismatches
from app.services.agent.report_facts import SourcedValue

VALUES = [
    SourcedValue(frozenset({"1080", "1920"}), ("кадр",), (), "измерено", compound=True),
    SourcedValue(frozenset({"23.9"}), ("громк",), ("LUFS",), "измерено"),
    SourcedValue(frozenset({"3"}), ("средн", "длина", "плана"), (), "измерено приблизительно"),
    SourcedValue(frozenset({"90", "100"}), ("разбо", "голос"), (), "по оценке ИИ"),
    SourcedValue(frozenset({"90"}), ("хук",), (), "по измерениям и оценке ИИ"),
]


@pytest.mark.parametrize(
    "text",
    [
        "Призыва нет [по оценке ИИ].",
        "Призыва нет [измерено + по оценке ИИ].",
        "Призыва нет (измерено).",
        "Призыва нет [измерено +].",
        "Призыва нет [].",
        "Призыва нет, по оценке ИИ.",
        "Призыва нет (по оценке ИИ; измерено).",
        "Призыва нет (по измерениям и оценке ИИ).",
    ],
)
def test_any_form_of_model_label_is_removed_whole(text: str) -> None:
    assert strip_labels(text)[0] == "Призыва нет."


def test_prose_and_advice_links_are_not_touched() -> None:
    text = "По оценке ИИ хук слабый, а громкость измерена кодом [совет:ai-hook] (0:14)."

    assert strip_labels(text) == (text, 0)


def test_label_follows_source_of_the_named_number() -> None:
    assert label_sentence("Кадр 1080×1920 подходит.", VALUES).text == (
        "Кадр 1080×1920 (измерено) подходит."
    )
    assert label_sentence("Средняя длина плана 3,0 с.", VALUES).text == (
        "Средняя длина плана 3,0 с (измерено приблизительно)."
    )
    assert label_sentence("Хук сильный: 90 из 100, менять не надо.", VALUES).text == (
        "Хук сильный: 90 из 100 (по измерениям и оценке ИИ), менять не надо."
    )
    assert label_sentence("Хук (90 из 100) сильный.", VALUES).text == (
        "Хук (90 из 100, по измерениям и оценке ИИ) сильный."
    )


def test_sentence_without_report_number_has_no_label() -> None:
    # Раньше «1080×1920» в соседнем предложении превращало призыв в «измерено».
    for text in (
        "Главная слабость — отсутствие призыва к действию.",
        "На 0:03 добавь титр.",
        "Сделай 3 варианта.",
    ):
        assert label_sentence(text, VALUES).text == text


def test_mixed_sources_get_no_label() -> None:
    text = "Хук 90, громкость −23,9 LUFS."

    labelled = label_sentence(text, VALUES)

    assert labelled.text == text and labelled.mixed is True


def test_imperative_with_infinitive_is_flagged() -> None:
    pymorphy3 = pytest.importorskip("pymorphy3")
    morph = pymorphy3.MorphAnalyzer()

    assert verb_mismatches("Перезапиши или дополнить первую фразу.", morph) == [
        "перезапиши или дополнить"
    ]
    assert verb_mismatches("Перезапиши или дополни первую фразу.", morph) == []


def test_without_dictionary_grammar_check_is_off() -> None:
    assert verb_mismatches("Перезапиши или дополнить", None) == []


def test_label_copied_from_history_is_not_doubled() -> None:
    for label in ("измерено + по оценке ИИ", "по измерениям и оценке ИИ"):
        text, removed = strip_labels(f"Хук сильный (оценка 90, {label}).")
        assert (text, removed) == ("Хук сильный (оценка 90).", 1)
        assert label_sentence(text, VALUES).text == (
            "Хук сильный (оценка 90, по измерениям и оценке ИИ)."
        )
