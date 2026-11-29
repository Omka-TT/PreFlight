import path from "node:path";

import { withSentryConfig } from "@sentry/nextjs/config";
import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // Образ Docker (apps/web/Dockerfile): сервер и только нужные пакеты, без node_modules целиком.
  output: "standalone",
  // Монорепозиторий: трассировка зависимостей от корня (npm workspaces).
  outputFileTracingRoot: path.join(__dirname, "../.."),
  // Кружок «N» в углу закрывает блок минут; ошибки по-прежнему видны в окне разработки.
  devIndicators: false,
};

// Карты исходников уходят в Sentry только при сборке с SENTRY_AUTH_TOKEN (выкладка, дни 7-8):
// без них трассировки ошибок браузера показывают сжатый код. Локально обёртки нет.
export default process.env.SENTRY_AUTH_TOKEN
  ? withSentryConfig(nextConfig, {
      org: process.env.SENTRY_ORG,
      project: process.env.SENTRY_PROJECT,
      authToken: process.env.SENTRY_AUTH_TOKEN,
      silent: true,
    })
  : nextConfig;
