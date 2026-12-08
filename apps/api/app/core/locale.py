"""Язык пользователя (этап 3, решение владельца 30.11.2026): кыргызский, русский, английский.

Фронтенд шлёт язык интерфейса в заголовке Accept-Language каждого запроса; он же сохраняется
в profiles.locale (PUT /me/locale). Язык запроса — для текстов ошибок, разбора ролика и ответов
тренера. Неизвестный или пустой — русский.
"""

from typing import Annotated, Literal

from fastapi import Depends, Request

Locale = Literal["ky", "ru", "en"]
LOCALES: tuple[Locale, ...] = ("ky", "ru", "en")
DEFAULT_LOCALE: Locale = "ru"


def parse_locale(value: str | None) -> Locale | None:
    """Первый поддерживаемый язык из Accept-Language («ky», «en-US,en;q=0.9» и т. п.)."""
    for part in (value or "").split(","):
        code = part.strip().split(";")[0].split("-")[0].strip().lower()
        if code == "ky":
            return "ky"
        if code == "ru":
            return "ru"
        if code == "en":
            return "en"
    return None


def as_locale(value: str | None) -> Locale:
    """Язык из строки (профиль, задача) или русский."""
    return parse_locale(value) or DEFAULT_LOCALE


def request_locale(request: Request) -> Locale:
    return parse_locale(request.headers.get("accept-language")) or DEFAULT_LOCALE


RequestLocale = Annotated[Locale, Depends(request_locale)]
