"""Метки источника сверяются с отчётом кодом; дешёвая чистка опечаток и согласования."""

import pytest

from app.services.agent.labels import (
    SourceIndex,
    fix_source_labels,
    index_report,
    tidy_punctuation,
    verb_mismatches,
)

REPORT = {
    "measured": [
        {"title": "Средняя длина плана", "value": "около 2.1 с", "report_label": "оценка"},
        {"title": "Громкость", "value": "-24.6 LUFS", "report_label": "измерено"},
        {"title": "Доля тишины", "value": "0 %", "report_label": "измерено"},
    ],
    "observations": [{"title": "Звук на слух", "value": "65 из 100"}],
    "criteria": [
        {"title": "Хук", "score": 25, "source": "по оценке ИИ"},
        {"title": "Звук", "score": 70, "source": "измерено + по оценке ИИ"},
    ],
}


@pytest.fixture
def index() -> SourceIndex:
    return index_report(REPORT)


def test_wrong_label_of_measured_number_is_replaced(index: SourceIndex) -> None:
    text = "Средняя длина плана около 2,1 с — нарезка быстрая (по оценке ИИ)."

    checked = fix_source_labels(text, index)

    assert (
        checked.text
        == "Средняя длина плана около 2,1 с — нарезка быстрая (измерено приблизительно)."
    )
    assert checked.fixed == 1


def test_right_label_and_text_without_numbers_stay(index: SourceIndex) -> None:
    right = "Громкость −24,6 LUFS, тише обычного (измерено)."
    no_numbers = "Голос звучит глухо (по оценке ИИ)."

    assert fix_source_labels(right, index).text == right
    assert fix_source_labels(no_numbers, index).text == no_numbers


def test_paragraph_with_mixed_sources_is_not_changed(index: SourceIndex) -> None:
    text = "Хук 25, громкость −24,6 LUFS (измерено)."

    checked = fix_source_labels(text, index)

    assert checked.text == text
    assert checked.mixed == 1


def test_timecodes_do_not_count_as_numbers(index: SourceIndex) -> None:
    text = "На 0:25 громкость −24,6 LUFS (по оценке ИИ)."

    assert fix_source_labels(text, index).text == "На 0:25 громкость −24,6 LUFS (измерено)."


def test_each_paragraph_is_checked_separately(index: SourceIndex) -> None:
    text = "Хук 25 (по оценке ИИ).\n\nПлан около 2,1 с (измерено)."

    checked = fix_source_labels(text, index)

    assert checked.text == "Хук 25 (по оценке ИИ).\n\nПлан около 2,1 с (измерено приблизительно)."


def test_space_before_punctuation_is_removed() -> None:
    assert tidy_punctuation("Сократи паузу . Потом добавь призыв , коротко!") == (
        "Сократи паузу. Потом добавь призыв, коротко!"
    )
    assert tidy_punctuation("На 0:12 и 1.5 с") == "На 0:12 и 1.5 с"


def test_imperative_with_infinitive_is_flagged() -> None:
    pymorphy3 = pytest.importorskip("pymorphy3")
    morph = pymorphy3.MorphAnalyzer()

    assert verb_mismatches("Перезапиши или дополнить первую фразу.", morph) == [
        "перезапиши или дополнить"
    ]
    assert verb_mismatches("Перезапиши или дополни первую фразу.", morph) == []


def test_without_dictionary_grammar_check_is_off() -> None:
    assert verb_mismatches("Перезапиши или дополнить", None) == []
