"""Сообщения API на языке пользователя: каталог, шаблоны с числами, ответы по Accept-Language."""

import ast
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.messages import EXACT, translate
from tests.conftest import AuthHeaders

USER_A = uuid.UUID("aaaaaaaa-0000-4000-8000-0000000000a1")
APP_DIR = Path(__file__).resolve().parents[1] / "app"


def _source_strings() -> set[str]:
    """Все строковые константы кода API (соседние литералы Python уже склеены)."""
    found: set[str] = set()
    for path in APP_DIR.rglob("*.py"):
        if path.name == "messages.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                found.add(node.value)
    return found


def test_every_catalog_message_still_exists_in_code() -> None:
    # Поменяли текст в коде — поменяй и каталог, иначе перевод тихо пропадёт.
    missing = sorted(set(EXACT) - _source_strings())
    assert missing == []


def test_exact_and_parametrized_messages() -> None:
    assert translate("Проект не найден", "en") == "Project not found"
    assert translate("Проект не найден", "ky") == "Долбоор табылган жок"
    assert translate("Проект не найден", "ru") == "Проект не найден"
    assert translate("Совсем новое сообщение", "en") == "Совсем новое сообщение"
    assert (
        translate(
            "Бесплатные проверки закончились (3 из 3). Оплати доступ на странице «Тариф», "
            "чтобы проверять дальше",
            "en",
        )
        == "You've used all free checks (3 of 3). Get access on the Plan page to keep checking"
    )
    assert translate("Из 12 видео оценка совпала в 7.", "ky") == "12 видеонун 7-да баа дал келди."


def test_durations_in_messages() -> None:
    message = (
        "Ролик длиннее 90 секунд: бесплатно проверяются ролики до 90 секунд. С оплатой — до 3 минут"
    )
    assert translate(message, "en") == (
        "The video is longer than 90 seconds: free checks accept videos up to 90 seconds, "
        "paid ones up to 3 minutes"
    )
    assert "3 мүнөт" in translate(message, "ky")
    assert translate(
        "Видео слишком длинное: 3 мин 10 с. Максимальная длительность — 3 мин", "en"
    ) == ("The video is too long: 3 min 10 s. Maximum length is 3 min")
    assert translate(
        "Видео горизонтальное (1920×1080). Для этого режима нужно вертикальное видео", "en"
    ) == ("The video is horizontal (1920×1080). This mode needs a vertical video")


def test_api_errors_follow_accept_language(client: TestClient, auth_headers: AuthHeaders) -> None:
    path = f"/api/v1/projects/{uuid.uuid4()}"
    english = client.get(path, headers={**auth_headers(USER_A), "Accept-Language": "en-US,en"})
    kyrgyz = client.get(path, headers={**auth_headers(USER_A), "Accept-Language": "ky"})
    russian = client.get(path, headers={**auth_headers(USER_A), "Accept-Language": "ru"})

    assert english.status_code == 404 and english.json() == {"detail": "Project not found"}
    assert kyrgyz.json() == {"detail": "Долбоор табылган жок"}
    assert russian.json() == {"detail": "Проект не найден"}
    assert english.headers["content-length"] == str(len(english.content))


def test_user_content_that_is_not_a_message_stays_as_is(
    client: TestClient, auth_headers: AuthHeaders
) -> None:
    me = client.get("/api/v1/me", headers={**auth_headers(USER_A), "Accept-Language": "en"})
    assert me.status_code == 200 and me.json()["locale"] == "ru"
