/**
 * Sentry на сервере Next (отрисовка страниц, proxy.ts). DSN тот же, что в браузере
 * (NEXT_PUBLIC_SENTRY_DSN): он не секрет, им можно только отправлять события.
 */
import * as Sentry from "@sentry/nextjs";

import { sentryOptionsFromEnv } from "@/lib/sentry-scrub";

export function register() {
  const options = sentryOptionsFromEnv();
  if (options) {
    Sentry.init(options);
  }
}

// Ошибки серверных компонентов, маршрутов и proxy.ts.
export const onRequestError = Sentry.captureRequestError;
