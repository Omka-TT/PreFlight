# Выкладка на Hetzner

Один сервер: Caddy (HTTPS), фронтенд (Next.js), API (FastAPI) и воркер проверок в Docker.
База, вход и файлы — Supabase во Франкфурте (`docs/supabase-frankfurt.md`). Сайт и API на
одном домене: `https://<домен>/` и `https://<домен>/api/…`.

Файлы: `docker-compose.prod.yml`, `deploy/Caddyfile`, `apps/api/Dockerfile` (API и воркер,
ffmpeg 9.0.2), `apps/web/Dockerfile`, `.env.production.example`, `scripts/deploy.sh`,
`scripts/telegram_webhook.py`.

## 1. Сервер

1. Hetzner Cloud → новый сервер: Ubuntu 24.04, расположение Falkenstein или Nuremberg,
   4 vCPU / 8 ГБ / от 80 ГБ SSD (минимум 2 vCPU / 4 ГБ — проверки медленнее), свой SSH-ключ,
   без пароля.
2. Firewall в панели Hetzner: входящие TCP 22, 80, 443 и UDP 443. Остальное закрыто.
3. DNS домена: запись `A` для `@` и для `www` на IP сервера. Дождаться, пока
   `nslookup <домен>` покажет этот IP: без этого Caddy не получит сертификат.

## 2. Первичная настройка (один раз, под root)

```bash
adduser deploy && usermod -aG sudo deploy
mkdir -p /home/deploy/.ssh && cp ~/.ssh/authorized_keys /home/deploy/.ssh/
chown -R deploy:deploy /home/deploy/.ssh && chmod 700 /home/deploy/.ssh

# Вход только по ключу и не под root.
sed -i 's/^#\?PasswordAuthentication .*/PasswordAuthentication no/; s/^#\?PermitRootLogin .*/PermitRootLogin no/' /etc/ssh/sshd_config
systemctl restart ssh

apt update && apt -y upgrade
apt -y install ufw fail2ban unattended-upgrades git curl
ufw allow OpenSSH && ufw allow 80/tcp && ufw allow 443/tcp && ufw allow 443/udp && ufw --force enable
dpkg-reconfigure -plow unattended-upgrades   # автоматические обновления безопасности
```

Перед выходом из root проверь в новом окне: `ssh deploy@<IP>` работает.

Docker — по официальной инструкции для Ubuntu (docs.docker.com → Install Docker Engine on
Ubuntu, способ «apt repository»), затем `sudo usermod -aG docker deploy` и перезайти.
Проверка: `docker compose version`.

## 3. Код на сервере (под deploy)

Репозиторий закрытый: ключ только для чтения (Deploy key).

```bash
ssh-keygen -t ed25519 -f ~/.ssh/github_preflight -N ""
cat ~/.ssh/github_preflight.pub   # GitHub → репозиторий → Settings → Deploy keys → Add (без записи)
printf 'Host github.com\n  IdentityFile ~/.ssh/github_preflight\n' >> ~/.ssh/config
git clone git@github.com:Omka-TT/PreFlight.git ~/preflight
cd ~/preflight && git checkout launch-1   # после слияния — main
```

## 4. Секреты и файлы вне Git

```bash
cp .env.production.example .env && chmod 600 .env && nano .env
```

Заполнить всё по комментариям в файле. Ключи — только в этом файле, в чат и Git не попадают.
Без обязательных значений API и воркер не стартуют и пишут, чего не хватает.

Личный QR оплаты в Git не хранится — скопировать с компьютера до сборки:

```powershell
scp apps\web\public\images\qr-payment.png deploy@<IP>:~/preflight/apps/web/public/images/
```

## 5. Первая выкладка

```bash
cd ~/preflight && scripts/deploy.sh --no-pull
```

Скрипт собирает образы (первый раз 5-10 минут), показывает SQL миграций, которых нет в базе,
и применяет их только после ввода «да». На новой базе это все миграции подряд: SQL уже
согласован, проверить, что адрес базы — франкфуртский. Потом запуск и проверка
`https://<домен>/` и `/api/v1/health`.

После первой выкладки:

```bash
docker compose -f docker-compose.prod.yml exec api python /srv/scripts/telegram_webhook.py set
docker compose -f docker-compose.prod.yml exec api python /srv/scripts/latency_check.py --no-download
```

Проверить вручную: регистрация с подтверждением почты, вход через Google, онбординг,
загрузка и проверка ролика, тренер, оплата (кнопки в Telegram), публичная ссылка, Sentry
(ошибка в консоли браузера доходит в проект `preflight-web`).

### Первая выкладка 07.12.2026 (preflight-ai.site): что сломалось

- `api` и `worker` собирали один образ параллельно («preflight-api:latest already exists») —
  теперь образ собирает только `api`, воркер берёт готовый (`pull_policy: never`).
- `package-lock.json` с Windows содержит только нативные пакеты win32 (lightningcss,
  `@next/swc`, `@tailwindcss/oxide`, sharp) — Dockerfile web ставит их линуксовые версии
  той же версии после `npm ci`; `apps/web/node_modules` копируется в сборку.
- `DATABASE_URL` без хоста пулера: строку брать целиком из Connect → Session pooler
  (`postgresql://postgres.<ref>:<пароль>@aws-…pooler.supabase.com:5432/postgres`).
- Репозиторий закрытый, а клон сделан по https без доступа: `git pull` на сервере не
  работает, пока не добавлен Deploy key из раздела 3 и `git remote set-url origin
git@github.com:Omka-TT/PreFlight.git`.
- Сервер не обязательно Hetzner: на DigitalOcean правила firewall — Cloud Firewall дроплета.

## 6. Обновление и откат

С компьютера: коммит и `git push`. На сервере:

```bash
cd ~/preflight && scripts/deploy.sh          # pull, сборка, миграции с подтверждением, запуск
scripts/deploy.sh rollback                   # вернуть образы прошлой выкладки
```

Откат меняет только образы: применённые миграции остаются. Миграции пишутся так, чтобы
старая версия работала с новой схемой (новые столбцы и таблицы, без удаления).

## 7. Обслуживание

```bash
docker compose -f docker-compose.prod.yml ps
docker compose -f docker-compose.prod.yml logs -f --tail 100 worker   # api, web, caddy
docker stats --no-stream
docker compose -f docker-compose.prod.yml exec api python /srv/scripts/grant_access.py --list
docker compose -f docker-compose.prod.yml exec api python /srv/scripts/job_timings.py --last 10
```

- Логи контейнеров ограничены (5 файлов по 20 МБ на сервис).
- Данных на сервере нет: база, файлы и резервные копии — в Supabase. Сертификаты Caddy —
  том `caddy_data`, квоты Gemini за сутки — том `quota`.
- Перезапуск воркера даёт текущей проверке 60 с; незаконченная задача возвращается в очередь.
- Ограничение частоты публичных ссылок и минутные квоты Gemini — в памяти процесса:
  рассчитано на один сервер. Второй сервер — вынести их в базу (этап 13).
