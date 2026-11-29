"""Опрос Telegram для разработки: нажатия «Подтвердить» / «Отклонить» без вебхука.

Пока у сервиса нет публичного HTTPS-адреса (до выкладки), Telegram не может прислать вебхук.
Скрипт забирает нажатия методом getUpdates и обрабатывает их тем же кодом, что и вебхук.

Запуск из каталога apps/api (venv активирован, токен и chat_id из .env):
    python ../../scripts/telegram_poll.py

Ctrl+C — остановка. Если вебхук уже зарегистрирован, getUpdates не работает: сначала
deleteWebhook (или используйте вебхук).
"""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "apps" / "api"))

from app.core.config import get_settings  # noqa: E402
from app.db.session import dispose_engines, get_session_factory  # noqa: E402
from app.services import billing as billing_service  # noqa: E402
from app.services.jobs import utc_now  # noqa: E402
from app.services.telegram import TelegramError, get_telegram  # noqa: E402

POLL_TIMEOUT_SEC = 30


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    settings = get_settings()
    if settings.telegram_admin_chat_id is None:
        print("Не задана переменная TELEGRAM_ADMIN_CHAT_ID", file=sys.stderr)
        return 1
    telegram = get_telegram()
    factory = get_session_factory("script")
    offset: int | None = None
    print("Жду нажатий под платежами… (Ctrl+C — выход)")
    try:
        while True:
            try:
                updates = telegram.get_updates(offset, POLL_TIMEOUT_SEC)
            except TelegramError as exc:
                print(f"Telegram: {exc}", file=sys.stderr)
                continue
            for update in updates:
                update_id = update.get("update_id")
                if isinstance(update_id, int):
                    offset = update_id + 1
                with factory() as db:
                    billing_service.handle_update(
                        db, telegram, settings.telegram_admin_chat_id, update, utc_now()
                    )
                print(f"Обработано нажатие (update {update_id})")
    except KeyboardInterrupt:
        print("Остановлено")
    finally:
        dispose_engines()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
