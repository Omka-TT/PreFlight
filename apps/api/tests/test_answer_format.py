"""Ответ тренера приводится к отчёту кодом: метки, секунды, числа, громкость, порядок."""

import pytest

from app.services.agent.answer_format import (
    NEXT_STEP_OFFER,
    is_what_else,
    polish,
    step_violations,
    unknown_numbers,
)
from app.services.agent.guard import KnownRefs
from app.services.agent.report_facts import ReportFacts, SourcedValue, numbers_in

VERBS = ("проверь", "убедись", "послушай")
LOUDNESS = (
    "Общая громкость −23,9 LUFS ниже типичного уровня для соцсетей (ориентир справочный). Если "
    "голос слышен нормально, смотри на баланс голоса и фона."
)
STEP = f"{LOUDNESS} [совет:measured-loudness]"


@pytest.fixture
def refs() -> KnownRefs:
    """Отчёт ролика 15 с из проверки владельца 25.11.2026."""
    return KnownRefs(
        advice_ids={"ai-cta", "ai-hook", "measured-loudness"},
        seconds={0.0, 0.9, 14.1},
        duration_sec=15.0,
        sources=[
            SourcedValue(frozenset({"1080", "1920"}), ("кадр",), (), "измерено", compound=True),
            SourcedValue(frozenset({"90"}), ("хук",), (), "измерено + по оценке ИИ"),
        ],
        numbers={"1080", "1920", "23.9", "90", "100", "14.1"},
        facts=ReportFacts(
            evidence={"ai-cta": 14.1, "ai-hook": 0.9},
            priority=("ai-cta", "ai-hook", "measured-loudness"),
            strong=("хук", "темп"),
            loudness_text=LOUDNESS,
            advice_texts={
                "ai-cta": "На 0:14 — Добавь призыв.",
                "ai-hook": "На 0:00 — Покажи.",
                "measured-loudness": LOUDNESS,
            },
            advice_titles={
                "ai-cta": "Призыв к действию",
                "ai-hook": "Хук",
                "measured-loudness": "Громкость",
            },
        ),
    )


def test_reported_answer_of_25_november_is_clean(refs: KnownRefs) -> None:
    raw = (
        "Оценка единая для всех платформ, но вертикальный формат 1080×1920 подходит для Reels "
        "[измерено]. У ролика отличный хук и понятная тема [измерено + по оценке ИИ]. Главная "
        "слабость — отсутствие призыва к действию [по оценке ИИ].\n\n"
        "1) На 0:14 добавь в конце ролика призыв подписаться [совет:ai-cta] .\n"
        "2) На аудиодорожке подними общую громкость до −23,9 LUFS [совет:measured-loudness].\n\n"
        "Спроси про любой пункт — разберём подробнее."
    )

    assert polish(raw, refs).text == (
        "Оценка единая для всех платформ, но вертикальный формат 1080×1920 (измерено) подходит "
        "для Reels. У ролика отличный хук и понятная тема. Главная слабость — отсутствие "
        "призыва к действию.\n\n"
        "1) На 0:14 добавь в конце ролика призыв подписаться. [совет:ai-cta]\n"
        f"2) {STEP}\n\n"
        "Спроси про любой пункт — разберём подробнее."
    )


def test_step_starting_with_check_verb_is_found_even_in_single_item_list() -> None:
    assert step_violations("Что сделать: 1) Добавь титр. 2) Проверь звук.", VERBS) == ["проверь"]
    assert step_violations("1) Послушай фразу.", VERBS) == ["послушай"]
    assert step_violations("Проверь, что всё ясно.", VERBS) == []


def test_loudness_target_is_never_kept(refs: KnownRefs) -> None:
    for text in ("1) Подними громкость до −14 LUFS.", "Громкость низкая, нужно −14 LUFS."):
        assert polish(text, refs).text == STEP


def test_loudness_is_not_touched_without_such_advice(refs: KnownRefs) -> None:
    refs.facts = ReportFacts(priority=("ai-cta",))

    assert polish("Громкость в порядке.", refs).text == "Громкость в порядке."


def test_what_else_names_next_advice_of_report_before_loudness(refs: KnownRefs) -> None:
    text = "Второй по важности пункт — громкость [совет:measured-loudness]."

    polished = polish(text, refs, question="Что ещё улучшить?", advised=["ai-cta"])

    assert polished.text == f"Следующее по отчёту:\n1) На 0:00 — покажи. [совет:ai-hook]\n2) {STEP}"


def test_steps_follow_report_order(refs: KnownRefs) -> None:
    text = "1) На 0:00 покажи [совет:ai-hook].\n2) На 0:14 добавь призыв [совет:ai-cta]."

    polished = polish(text, refs)

    assert polished.text == (
        "1) На 0:14 добавь призыв. [совет:ai-cta]\n2) На 0:00 покажи. [совет:ai-hook]"
    )
    assert polished.changes["reordered"] == 1


def test_seconds_without_support_are_replaced_or_removed(refs: KnownRefs) -> None:
    # Секунда не из этого отчёта (0:52 — из другого ролика) заменяется на evidence_sec совета.
    assert polish("1) На 0:52 добавь призыв [совет:ai-cta].", refs).text == (
        "1) На 0:14 добавь призыв. [совет:ai-cta]"
    )
    assert polish("На 0:07 сократи паузу.", refs).text == "Сократи паузу."
    # Формат кадра и время публикации — не секунды ролика.
    keep = "Формат 9:16 подходит, публикуй в 18:00."
    assert polish(keep, refs).text == keep


def test_unknown_numbers(refs: KnownRefs) -> None:
    assert unknown_numbers("Подними до −14 LUFS за 37 секунд.", refs.numbers) == ["14", "37"]
    # Счёт и номера пунктов — не данные отчёта; знак и запятая не важны.
    ok = "1) Сделай 3 варианта.\n2) Было −23,9 LUFS и 90 из 100, кадр 1080×1920, формат 9:16."
    assert unknown_numbers(ok, refs.numbers) == []
    assert unknown_numbers("Хук 7 из 100.", refs.numbers) == ["7"]


def test_numbers_of_tool_data_do_not_include_ids() -> None:
    data = '{"project_id": "11111111-1111-4111-8111-111111111111", "start": 5.50, "word": "NFS2"}'

    assert numbers_in(data) == {"5.5"}


def test_sentence_with_unknown_number_is_removed(refs: KnownRefs) -> None:
    polished = polish("Добавь призыв. Зрители уходят на 37%.", refs, known_numbers=refs.numbers)

    assert polished.text == "Добавь призыв."
    assert polished.removed_numbers == ["37"]


def test_well_formed_answer_is_not_changed(refs: KnownRefs) -> None:
    text = "Главное — призыв.\n\n1) На 0:14 добавь призыв подписаться. [совет:ai-cta]"

    polished = polish(text, refs, known_numbers=refs.numbers)

    assert polished.text == text
    assert not +polished.changes


def test_nothing_left_is_not_called_no_problems(refs: KnownRefs) -> None:
    advised = ["ai-cta", "ai-hook", "measured-loudness"]
    text = "Критичных проблем больше нет, сильные стороны: хук, темп, звук."

    assert polish(text, refs, question="Что ещё можно улучшить?", advised=advised).text == (
        "Остальное я уже назвал: призыв к действию, хук, громкость. Других замечаний в отчёте "
        "нет. [совет:ai-cta] [совет:ai-hook] [совет:measured-loudness]\n\n" + NEXT_STEP_OFFER
    )


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Что ещё можно улучшить?", True),
        ("что еще исправить", True),
        ("А что дальше?", True),
        ("Есть ещё замечания?", True),
        ("Сделай ещё три варианта хука", False),
        ("Что ещё написать в описании?", False),
        ("Что исправить в первую очередь?", False),
    ],
)
def test_what_else_question_is_recognized(question: str, expected: bool) -> None:
    assert is_what_else(question) is expected


def test_letter_after_dash_in_step_is_lowercase(refs: KnownRefs) -> None:
    text = polish("1) На 0:14 — Добавь призыв. [совет:ai-cta]", refs).text

    assert text == "1) На 0:14 — добавь призыв. [совет:ai-cta]"
    keep = "Формат — Reels. Автор — Mazda."
    assert polish(keep, refs).text == keep


def test_loudness_step_goes_before_the_next_step_question(refs: KnownRefs) -> None:
    text = "Громкость ниже нормы.\n\nХочешь, подскажу, как поправить звук перед публикацией?"

    polished = polish(text, refs).text

    assert polished.endswith("Хочешь, подскажу, как поправить звук перед публикацией?")
    assert polished.index(LOUDNESS) < polished.index("Хочешь")
