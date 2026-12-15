"""Выделения главных фраз в ответе тренера (==фраза==, ==!главная мысль==)."""

from typing import Any

from fastapi.testclient import TestClient

from app.services.agent import highlights
from app.services.agent.highlights import Highlight
from tests.agent_fakes import Turn
from tests.conftest import AuthHeaders
from tests.test_agent import _chat, _done, _events

LONG = (
    "Начни ролик с результата, а не с приветствия. Зритель решает за первые секунды, "
    "остаться ему или листать дальше, поэтому покажи готовый итог сразу. Потом коротко "
    "объясни, как ты к нему пришёл, и добавь смену плана, чтобы картинка не стояла на месте. "
    "В конце попроси подписаться одной простой фразой без длинных вступлений."
)


def test_extract_returns_plain_text_and_phrases() -> None:
    plain, found = highlights.extract("Сначала ==покажи результат== и ==!не здоровайся== долго.")
    assert plain == "Сначала покажи результат и не здоровайся долго."
    assert found == [Highlight("покажи результат", False), Highlight("не здоровайся", True)]
    # Непарная метка во время потока или от модели — просто убирается.
    assert highlights.extract("текст ==без пары")[0] == "текст без пары"


def test_apply_limits_count_length_and_accents() -> None:
    phrases = [
        Highlight("Начни ролик с результата", True),
        Highlight("покажи готовый итог сразу", True),
        Highlight("x" * 130, False),
        Highlight("добавь смену плана", False),
        Highlight("одной простой фразой", False),
    ]
    shown = highlights.apply(LONG, phrases)
    assert shown.count("==!") == 1
    assert shown.count("==") == 6  # три фразы по паре меток
    assert "==!Начни ролик с результата==" in shown
    assert "==покажи готовый итог сразу==" in shown  # второй акцент стал обычным
    assert "==добавь смену плана==" in shown
    assert "одной простой фразой" in shown and "==одной" not in shown
    assert highlights.strip(shown) == LONG


def test_apply_skips_short_answers_missing_phrases_and_links() -> None:
    assert highlights.apply("Коротко: да.", [Highlight("да", False)]) == "Коротко: да."
    text = LONG + " Смотри совет [совет:ai-hook]."
    shown = highlights.apply(
        text, [Highlight("этой фразы нет", False), Highlight("совет [совет:ai-hook]", False)]
    )
    assert shown == text


def test_answer_keeps_highlights_after_checks(
    client: TestClient, auth_headers: AuthHeaders, use_model: Any
) -> None:
    use_model(
        Turn(
            text=(
                "==!Начни ролик с результата==, а не с приветствия. Зритель решает за первые "
                "секунды, остаться ему или листать дальше, поэтому ==покажи готовый итог "
                "сразу==. Потом коротко объясни, как ты к нему пришёл, и ==!добавь смену "
                "плана==, чтобы картинка не стояла на месте. В конце попроси подписаться "
                "одной простой фразой без длинных вступлений. ==лишняя=="
            )
        )
    )
    response = _chat(client, auth_headers, message="Как начать ролик?")
    assert response.status_code == 200
    content = _done(_events(response))["message"]["content"]
    assert "==!Начни ролик с результата==" in content
    assert "==покажи готовый итог сразу==" in content
    assert "==добавь смену плана==" in content  # второй акцент — обычное выделение
    assert content.count("==!") == 1
    assert "==лишняя==" not in content  # четвёртое выделение снято
