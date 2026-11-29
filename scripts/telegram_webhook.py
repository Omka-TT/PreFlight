"""Вебхук Telegram для оплаты (сервер с HTTPS): включить, проверить, выключить.

Нажатия «Подтвердить»/«Отклонить» Telegram присылает на
https://<домен>/api/v1/telegram/webhook с секретом TELEGRAM_WEBHOOK_SECRET в заголовке.
Домен берётся из CORS_ORIGINS (первый адрес). Токен и секрет скрипт читает из окружения
сам и не печатает.

На сервере:
    docker compose -f docker-compose.prod.yml exec api python /srv/scripts/telegram_webhook.py set
    ... info | delete
Локально (из apps/api): python ../../scripts/telegram_webhook.py info

Пока вебхук включён, scripts/telegram_poll.py не работает (getUpdates отключается).
"""

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "apps" / "api"))

from app.core.config import ConfigurationError, get_settings  # noqa: E402
from app.services.telegram import TelegramBot, TelegramError  # noqa: E402

WEBHOOK_PATH = "/api/v1/telegram/webhook"


def webhook_url(origins: list[str]) -> str:
    if not origins or not origins[0].startswith("https://"):
        raise ConfigurationError("Первый адрес в CORS_ORIGINS должен быть https://<домен>")
    return origins[0].rstrip("/") + WEBHOOK_PATH


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Вебхук Telegram для оплаты")
    parser.add_argument("action", choices=["set", "info", "delete"])
    args = parser.parse_args(argv)
    try:
        settings = get_settings()
        bot = TelegramBot(settings.require_secret("telegram_bot_token"))
        if args.action == "set":
            url = webhook_url(settings.cors_origin_list)
            bot.set_webhook(url, settings.require_secret("telegram_webhook_secret"))
            print(f"Вебхук включён: {url}")
        elif args.action == "delete":
            bot.delete_webhook()
            print("Вебхук выключен: снова работает scripts/telegram_poll.py")
        info = bot.webhook_info()
    except (ConfigurationError, TelegramError) as exc:
        print(f"Не получилось: {exc}", file=sys.stderr)
        return 1
    print(f"Адрес: {info.get('url') or 'не задан'}")
    print(f"Ждут доставки: {info.get('pending_update_count', 0)}")
    if info.get("last_error_message"):
        print(f"Последняя ошибка: {info['last_error_message']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
