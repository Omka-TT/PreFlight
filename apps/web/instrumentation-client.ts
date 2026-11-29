/**
 * Sentry в браузере. Без NEXT_PUBLIC_SENTRY_DSN ничего не включается. Запись сессий (Replay)
 * не подключена: на экране видео, отчёты и переписка с тренером.
 */
import * as Sentry from "@sentry/nextjs";

import { sentryOptionsFromEnv } from "@/lib/sentry-scrub";

const options = sentryOptionsFromEnv();
if (options) {
  Sentry.init(options);
}

// Переходы между страницами для замеров скорости (при tracesSampleRate > 0).
export const onRouterTransitionStart = Sentry.captureRouterTransitionStart;
