"""Ответ тренера приводится к правилам кодом: шаги, ссылки на советы, метки, громкость."""

from app.services.agent.answer_format import format_answer, step_violations

VERBS = ("проверь", "убедись", "послушай")
# Ответ из проверки владельца 24.11.2026 (gemini-3.5-flash-lite, промпт v6).
REPORTED = (
    "Для Инстаграма ролик подходит по формату.\n\n"
    "Шаги по доработке: 1) Добавь в конце ролика призыв подписаться или написать в "
    "комментариях [совет:ai-cta] на 0:52 по оценке ИИ. 2) Проверь общую громкость звука "
    "[совет:measured-loudness], которая по измерению составляет -24.6 LUFS."
)


def test_step_starting_with_check_verb_is_found() -> None:
    assert step_violations(REPORTED, VERBS) == ["проверь"]
    assert step_violations("1) Добавь призыв.\n2) Подними громкость.", VERBS) == []
    # Не пункт списка — не шаг.
    assert step_violations("Проверь, что всё ясно.", VERBS) == []


def test_no_gaps_around_advice_marker_and_label_goes_to_sentence_end() -> None:
    text = format_answer(REPORTED).text

    # Пустых мест вокруг значка совета больше нет: ссылка в конце шага.
    assert "  " not in text
    assert " ," not in text
    assert "комментариях на 0:52 (по оценке ИИ) [совет:ai-cta]." in text
    # Метка не висит на тайм-коде и не повторяется внутри фразы.
    assert "0:52 по оценке ИИ" not in text
    assert "по измерению" not in text
    assert text.count("по оценке ИИ") == 1


def test_loudness_step_goes_last_with_reference_note() -> None:
    text = (
        "Что сделать:\n"
        "1) Подними общую громкость до −14 LUFS (измерено) [совет:measured-loudness].\n"
        "2) На 0:01 покажи машину в движении (по оценке ИИ) [совет:ai-hook]."
    )

    formatted = format_answer(text)

    assert formatted.loudness_moved is True
    assert formatted.text == (
        "Что сделать:\n"
        "1) На 0:01 покажи машину в движении (по оценке ИИ) [совет:ai-hook].\n"
        "2) Подними общую громкость до −14 LUFS — ориентир справочный (измерено) "
        "[совет:measured-loudness]."
    )


def test_well_formed_answer_is_not_changed() -> None:
    text = (
        "Главное — хук: первые секунды без действия (по оценке ИИ).\n\n"
        "1) На 0:01 покажи машину в движении [совет:ai-hook].\n"
        "2) На 0:51 добавь призыв подписаться [совет:ai-cta]."
    )

    formatted = format_answer(text)

    assert formatted.text == text
    assert (formatted.moved_labels, formatted.moved_advice) == (0, 0)


def test_spaces_are_normalized() -> None:
    text = format_answer("Сократи  вступление , затем добавь призыв .").text

    assert text == "Сократи вступление, затем добавь призыв."
