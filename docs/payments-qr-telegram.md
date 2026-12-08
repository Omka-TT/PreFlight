# Оплата по QR-коду с подтверждением в Telegram (план на дни 4-5)

Задача владельца от 29.11.2026, адаптированная к правилам проекта (CLAUDE.md). Код — только
после «ок» на день 4; SQL миграции — владельцу до записи.

## Поток

1. Страница «Тариф» → «Оплатить»: статический QR (`apps/web/public/images/qr-payment.png`,
   владелец заменит своим), сумма из `config/plans.yaml`, код платежа `PAY-XXXX` с кнопкой
   «Скопировать» и подсказкой «Укажите этот код в комментарии к переводу или просто
   прикрепите чек», поле скриншота чека с предпросмотром, кнопка «Я оплатил».
2. «Я оплатил» → API создаёт платёж `pending` и отправляет админу в Telegram: сумма, почта,
   код, время, фото чека, кнопки «✅ Подтвердить» / «❌ Отклонить».
3. Экран ожидания «Платёж отправлен на проверку. Обычно это занимает 1–5 минут», опрос
   статуса раз в 4 с (как экран обработки; Realtime не нужен — меньше прав и настроек).
4. Админ нажимает кнопку → вебхук Telegram → платёж `approved` и период доступа 30 дней
   (или `rejected`), сообщение в Telegram правится: кнопки убираются, дописывается
   «✅ Подтверждено» / «❌ Отклонено». У пользователя — «Оплата подтверждена!».

## Отличия от исходного текста задачи (почему)

- **Эндпоинты — в FastAPI, а не в Next.js:** `POST /api/v1/payments` (создать с чеком),
  `GET /api/v1/payments/{id}` (статус, только свой), `POST /api/v1/telegram/webhook`.
  Отдельный `/payments/notify` не нужен: уведомление уходит при создании платежа, клиент не
  может вызвать его повторно или для чужого платежа.
- **RLS как у всех таблиц:** роль `authenticated` — только `SELECT` своих строк, запись идёт
  через бэкенд. Вставку из браузера не разрешаем: сумму, код и статус задаёт сервер.
- **Бакет `receipts` — приватный**, загрузка через бэкенд или подписанную ссылку на путь
  `{user_id}/{payment_id}.jpg|png`, только картинки, до 5 МБ. Публичный бакет открыл бы
  чеки с данными карт всем по ссылке. В Telegram фото отправляет сервер файлом.
- **`user_id` без каскадного удаления:** «Удалить все мои данные» не стирает оплаты (решение
  владельца 27.11.2026) — `user_id` обнуляется, остаются сумма, дата, код, статус; чек
  удаляется вместе с данными.
- **Доступ — отдельная таблица периодов** (`access_periods`: начало, конец, лимит проверок,
  платёж), а не `profiles.plan`: 30 дней без автопродления, повторная оплата продлевает от
  конца текущего периода. Счёт проверок периода — по этой таблице, не по `usage_events`.
- **Подтверждение идемпотентно:** `UPDATE … WHERE status = 'pending' RETURNING`; повторное
  нажатие или повтор вебхука не выдаёт второй период.
- **Вебхук:** проверка `X-Telegram-Bot-Api-Secret-Token` (сравнение в постоянное время) и
  `from.id`/`chat.id` нажавшего = `TELEGRAM_ADMIN_CHAT_ID`; чужие нажатия отклоняются.
- **Защита:** не больше одного `pending` на пользователя, ограничение частоты «Я оплатил»,
  код платежа уникален (индекс) и не угадывается по порядку.
- **Ручной режим остаётся** как запасной: `scripts/grant_access.py` (если Telegram
  недоступен). Выбор провайдера — `BILLING_PROVIDER` (`manual_qr` сейчас, местный эквайринг
  и Paddle/Lemon Squeezy позже) за одним интерфейсом.

## Переменные окружения

`TELEGRAM_BOT_TOKEN`, `TELEGRAM_ADMIN_CHAT_ID`, `TELEGRAM_WEBHOOK_SECRET`, `BILLING_PROVIDER`.
Только в `.env` на сервере; в `.env.example` — пустые строки.

## Нужно от владельца

- Бот в @BotFather (токен), свой `chat_id` (написать боту и узнать через `getUpdates`).
- Картинка QR из банка.
- Вебхук регистрируется после выкладки (день 7-8), на публичный HTTPS-адрес:
  `curl -X POST "https://api.telegram.org/bot<TOKEN>/setWebhook" -d "url=https://<домен>/api/v1/telegram/webhook" -d "secret_token=<TELEGRAM_WEBHOOK_SECRET>" -d 'allowed_updates=["callback_query"]'`.
  До выкладки (локально) — режим опроса `getUpdates` скриптом или временный туннель.

## Сделано (29.11.2026) и как запустить

- Миграция `0008_payments_access.py` (SQL согласован), модели `Payment`, `AccessPeriod`.
- API: `GET /billing`, `POST /payments`, `GET /payments/{id}`, `POST /payments/{id}/receipt`,
  `POST /payments/{id}/submit`, `POST /telegram/webhook` (`app/routers/payments.py`,
  `app/services/billing.py`, `app/services/telegram.py`).
- Страница «Тариф» (`components/billing/billing-view.tsx`): предложение, QR, код, чек,
  «Я оплатил», ожидание с опросом раз в 4 с, «Оплата подтверждена!».
- «Удалить все мои данные» удаляет файлы чеков, записи об оплатах и периоды остаются.

Запуск:

1. Миграция (из `apps/api`): `alembic upgrade head --sql` — сверить, затем `alembic upgrade head`.
2. QR из банка — `apps/web/public/images/qr-payment.png` (вне Git, в `.gitignore`); без него показывается заглушка `qr-payment.example.png`.
3. `.env` (в корне): `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ADMIN_CHAT_ID`, `TELEGRAM_WEBHOOK_SECRET`
   (длинная случайная строка, только `A-Z a-z 0-9 _ -`).
   `chat_id`: написать боту любое сообщение и открыть
   `https://api.telegram.org/bot<TOKEN>/getUpdates` — поле `message.from.id`.
4. Локально, пока нет публичного адреса: `python ../../scripts/telegram_poll.py` (из `apps/api`)
   — принимает нажатия кнопок вместо вебхука.
5. После выкладки (дни 7-8) — вебхук:
   `curl -X POST "https://api.telegram.org/bot<TOKEN>/setWebhook" -d "url=https://<домен>/api/v1/telegram/webhook" -d "secret_token=<TELEGRAM_WEBHOOK_SECRET>" -d 'allowed_updates=["callback_query"]'`
6. Запасной путь без Telegram: `python ../../scripts/grant_access.py --list | --approve PAY-XXXXXX |
--reject PAY-XXXXXX | --email почта --ref "пометка"`.
