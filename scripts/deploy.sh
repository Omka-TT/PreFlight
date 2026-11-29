#!/usr/bin/env bash
# Выкладка PreFlight на сервере (из корня репозитория, пользователь в группе docker).
#   scripts/deploy.sh            — обновить код, собрать, миграции (с подтверждением), запустить
#   scripts/deploy.sh --no-pull  — то же без git pull (собрать текущее состояние каталога)
#   scripts/deploy.sh rollback   — вернуть образы предыдущей выкладки (миграции не откатываются)
# Подробности — docs/deploy-hetzner.md.
set -euo pipefail

cd "$(dirname "$0")/.."
COMPOSE=(docker compose -f docker-compose.prod.yml)
IMAGES=(preflight-api preflight-web)

log() { printf '\n== %s\n' "$*"; }
die() { printf 'Ошибка: %s\n' "$*" >&2; exit 1; }

[ -f .env ] || die "нет .env (образец — .env.production.example)"
DOMAIN="$(grep -E '^DOMAIN=' .env | cut -d= -f2- | tr -d '[:space:]')"
[ -n "$DOMAIN" ] || die "в .env не задан DOMAIN"

health() {
  log "Проверка https://$DOMAIN"
  for attempt in $(seq 1 30); do
    if curl -fsS -o /dev/null "https://$DOMAIN/api/v1/health" \
      && curl -fsS -o /dev/null "https://$DOMAIN/"; then
      echo "Сайт и API отвечают."
      return 0
    fi
    sleep 4
  done
  "${COMPOSE[@]}" ps
  die "сайт или API не ответили за 2 минуты: смотри «${COMPOSE[*]} logs --tail 100 api web worker caddy»"
}

if [ "${1:-}" = "rollback" ]; then
  for image in "${IMAGES[@]}"; do
    docker image inspect "$image:previous" >/dev/null 2>&1 || die "нет $image:previous — откатывать не на что"
  done
  log "Откат на предыдущие образы"
  for image in "${IMAGES[@]}"; do docker tag "$image:previous" "$image:latest"; done
  "${COMPOSE[@]}" up -d --no-build --remove-orphans
  health
  exit 0
fi

if [ "${1:-}" != "--no-pull" ]; then
  log "Обновление кода"
  [ -z "$(git status --porcelain --untracked-files=no)" ] || die "в каталоге есть правки, не из Git"
  git pull --ff-only
fi
git log -1 --format='Версия: %h %s'

log "Образы текущей выкладки сохраняются для отката"
for image in "${IMAGES[@]}"; do
  if docker image inspect "$image:latest" >/dev/null 2>&1; then
    docker tag "$image:latest" "$image:previous"
  fi
done

log "Сборка образов"
# Токен Sentry — секрет сборки фронтенда (карты исходников); в образ он не попадает.
SENTRY_AUTH_TOKEN="$(grep -E '^SENTRY_AUTH_TOKEN=' .env | cut -d= -f2- || true)"
export SENTRY_AUTH_TOKEN
"${COMPOSE[@]}" build

log "Миграции базы"
current="$("${COMPOSE[@]}" run --rm --no-deps api alembic current 2>/dev/null | awk 'NF{print $1}' | tail -1)"
head="$("${COMPOSE[@]}" run --rm --no-deps api alembic heads 2>/dev/null | awk 'NF{print $1}' | tail -1)"
[ -n "$head" ] || die "не удалось прочитать миграции (проверь DATABASE_URL)"
if [ "$current" = "$head" ]; then
  echo "База актуальна: $head"
else
  echo "В базе: ${current:-пусто}, в коде: $head. SQL, который будет выполнен:"
  range="head"
  [ -n "$current" ] && range="$current:head"
  "${COMPOSE[@]}" run --rm --no-deps api alembic upgrade "$range" --sql
  read -r -p "Применить эти миграции? Введи «да»: " answer
  [ "$answer" = "да" ] || die "миграции не применены, выкладка остановлена (старая версия работает)"
  "${COMPOSE[@]}" run --rm --no-deps api alembic upgrade head
fi

log "Запуск"
"${COMPOSE[@]}" up -d --remove-orphans
health

log "Удаление старых слоёв (образы для отката остаются)"
docker image prune -f >/dev/null
echo "Готово."
