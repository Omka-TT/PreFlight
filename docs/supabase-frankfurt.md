# Переезд Supabase во Франкфурт

Решение владельца 29.11.2026: новый проект в Central EU (Frankfurt), тестовые данные не
переносятся (старый проект — Sydney). Схема создаётся миграциями 0001 и далее
(`scripts/deploy.sh` на сервере показывает SQL и применяет после «да»).

## 1. Проект

1. supabase.com → New project: регион **Central EU (Frankfurt)**, тариф **Pro** (Free засыпает
   без активности, держит файл до 50 МБ и 1 ГБ хранилища). Пароль базы — длинный, хранить в
   менеджере паролей.
2. Значения для `.env` на сервере (и локально, если разработка тоже переходит на новый проект):
   - Project Settings → API: `SUPABASE_URL` и `NEXT_PUBLIC_SUPABASE_URL` (Project URL),
     `NEXT_PUBLIC_SUPABASE_ANON_KEY` (anon / publishable), `SUPABASE_SERVICE_ROLE_KEY`
     (service_role / secret — только бэкенду);
   - Connect → **Session pooler** (порт 5432): `DATABASE_URL`;
   - `SUPABASE_JWT_SECRET` пустой: новые проекты подписывают токены ключами JWKS.

## 2. Вход (Authentication)

1. URL Configuration: Site URL `https://<домен>`; Redirect URLs `https://<домен>/auth/callback**`
   и, для разработки, `http://localhost:3000/auth/callback**`.
2. Sign In / Providers → Google: тот же Client ID и Secret, что в старом проекте. В Google
   Cloud Console → Credentials → OAuth client добавить в Authorized redirect URIs
   `https://<ref нового проекта>.supabase.co/auth/v1/callback`, в Authorized JavaScript
   origins — `https://<домен>`.
3. Emails → SMTP Settings → Enable custom SMTP: хост, порт, логин и пароль провайдера,
   отправитель `no-reply@<домен>`, имя `PreFlight`. Домен подтверждён у провайдера (SPF,
   DKIM, DMARC) — иначе письма уходят в спам.
4. Sign In / Providers → Email: включить **Confirm email** (вместе со своим SMTP, решение
   владельца 27.11.2026). Вход через Google остаётся подтверждённым.
5. Rate Limits: письма в час — по возможностям провайдера (со своим SMTP лимит настраивается).
6. Emails → Templates: тексты писем подтверждения и сброса пароля на русском.
7. Капча Cloudflare Turnstile (виджет на входе, регистрации и запросе сброса пароля уже есть):
   1. dash.cloudflare.com → Turnstile → Add widget: домен сайта (и `localhost` для разработки),
      режим Managed. Получить Site Key и Secret Key.
   2. Site Key — в `.env` на сервере (`NEXT_PUBLIC_TURNSTILE_SITE_KEY`), пересобрать web
      (`scripts/deploy.sh`) и убедиться, что окошко проверки видно на `/login`.
   3. **Только после этого** Authentication → Attack Protection → Enable Captcha protection →
      Turnstile, вставить Secret Key. В обратном порядке вход и регистрация перестанут работать.
      Вход через Google капчу не требует. Если локальная разработка тоже ходит в этот проект,
      тот же Site Key нужен в `apps/web/.env.local`, иначе вход локально перестанет работать.

## 3. Хранилище

Бакеты `videos`, `covers`, `receipts` создают миграции. Project Settings → Storage →
Global file size limit — не меньше лимита бакета `videos` (200 МБ на Pro).

## 4. Проверка

```bash
docker compose -f docker-compose.prod.yml exec api python /srv/scripts/latency_check.py --no-download
```

Ожидание: `SELECT 1` — единицы миллисекунд (сервер Hetzner в Германии), а не 400 мс, как до
Сиднея. Затем ручная проверка из `docs/deploy-hetzner.md` (раздел 5).

## 5. Старый проект

После переключения локальной разработки и сервера — поставить старый проект на паузу.
Удалять — только по решению владельца (данные тестовые, но удаление необратимо).
