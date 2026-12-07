# syntax=docker/dockerfile:1
# Образ фронтенда (Next.js standalone). Контекст сборки — корень репозитория (npm workspaces):
#   docker compose -f docker-compose.prod.yml build web
# NEXT_PUBLIC_* вшиваются в сборку: после их смены образ собирается заново.

FROM node:22-trixie-slim AS deps
WORKDIR /repo
COPY package.json package-lock.json ./
COPY apps/web/package.json apps/web/
COPY packages/shared/package.json packages/shared/
# Точные версии из package-lock.json (он должен совпадать с package.json).
# package-lock.json пишется на Windows, и npm кладёт в него только нативные пакеты Windows
# (lightningcss-win32-x64-msvc, @next/swc-win32-x64-msvc…): на Linux `npm ci` их пропускает,
# а линуксовых в lock нет. Поэтому после ci ставятся те же пакеты для Linux той же версии
# (первая выкладка 07.12.2026: «Cannot find module ../lightningcss.linux-x64-gnu.node»).
# Пакеты, которые npm положил внутрь apps/web (другая версия, чем в корне), — тоже в сборку.
RUN npm ci --no-audit --no-fund \
 && native="$(node -e ' \
      const lock = require("./package-lock.json").packages; \
      const arch = process.arch; \
      const out = []; \
      for (const [path, info] of Object.entries(lock)) { \
        const name = path.replace(/^.*node_modules\//, ""); \
        if (!/win32-x64/.test(name)) continue; \
        if (!/^(@next\/swc|lightningcss|@tailwindcss\/oxide|@img\/sharp)-/.test(name)) continue; \
        const linux = name.replace("win32-x64-msvc", `linux-${arch}-gnu`).replace("win32-x64", `linux-${arch}`); \
        out.push(`${linux}@${info.version}`); \
      } \
      console.log(out.join(" "));')" \
 && echo "Нативные пакеты Linux: $native" \
 && npm install --no-save --no-audit --no-fund $native \
 && mkdir -p apps/web/node_modules

FROM node:22-trixie-slim AS build
WORKDIR /repo
COPY --from=deps /repo/node_modules ./node_modules
COPY --from=deps /repo/apps/web/node_modules ./apps/web/node_modules
COPY package.json package-lock.json ./
COPY packages/shared ./packages/shared
COPY apps/web ./apps/web

ARG NEXT_PUBLIC_API_URL
ARG NEXT_PUBLIC_SUPABASE_URL
ARG NEXT_PUBLIC_SUPABASE_ANON_KEY
ARG NEXT_PUBLIC_SELLER_NAME
ARG NEXT_PUBLIC_SUPPORT_EMAIL
ARG NEXT_PUBLIC_TURNSTILE_SITE_KEY
ARG NEXT_PUBLIC_SENTRY_DSN
ARG NEXT_PUBLIC_SENTRY_ENVIRONMENT=production
ARG NEXT_PUBLIC_SENTRY_TRACES_SAMPLE_RATE=0
ARG SENTRY_ORG
ARG SENTRY_PROJECT
ENV NEXT_TELEMETRY_DISABLED=1 \
    NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL \
    NEXT_PUBLIC_SUPABASE_URL=$NEXT_PUBLIC_SUPABASE_URL \
    NEXT_PUBLIC_SUPABASE_ANON_KEY=$NEXT_PUBLIC_SUPABASE_ANON_KEY \
    NEXT_PUBLIC_SELLER_NAME=$NEXT_PUBLIC_SELLER_NAME \
    NEXT_PUBLIC_SUPPORT_EMAIL=$NEXT_PUBLIC_SUPPORT_EMAIL \
    NEXT_PUBLIC_TURNSTILE_SITE_KEY=$NEXT_PUBLIC_TURNSTILE_SITE_KEY \
    NEXT_PUBLIC_SENTRY_DSN=$NEXT_PUBLIC_SENTRY_DSN \
    NEXT_PUBLIC_SENTRY_ENVIRONMENT=$NEXT_PUBLIC_SENTRY_ENVIRONMENT \
    NEXT_PUBLIC_SENTRY_TRACES_SAMPLE_RATE=$NEXT_PUBLIC_SENTRY_TRACES_SAMPLE_RATE \
    SENTRY_ORG=$SENTRY_ORG \
    SENTRY_PROJECT=$SENTRY_PROJECT

# Токен Sentry — секрет сборки (не ARG): в слоях и истории образа его нет.
# Без токена карты исходников просто не загружаются.
RUN --mount=type=secret,id=sentry_auth_token,required=false \
    if [ -s /run/secrets/sentry_auth_token ]; then \
      export SENTRY_AUTH_TOKEN="$(cat /run/secrets/sentry_auth_token)"; \
    fi; \
    npm run build --workspace apps/web

FROM node:22-trixie-slim AS run
WORKDIR /srv/web
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0
# standalone повторяет структуру монорепозитория: server.js лежит в apps/web.
COPY --from=build --chown=node:node /repo/apps/web/.next/standalone ./
COPY --from=build --chown=node:node /repo/apps/web/.next/static ./apps/web/.next/static
COPY --from=build --chown=node:node /repo/apps/web/public ./apps/web/public
USER node
EXPOSE 3000
CMD ["node", "apps/web/server.js"]
