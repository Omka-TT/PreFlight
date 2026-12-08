/**
 * Чистка событий Sentry во фронтенде (браузер и сервер Next). Без самого SDK: проверяется
 * тестами. В Sentry не уходят токены в адресах (подписанные ссылки хранилища, code входа
 * через Google, токен публичной ссылки /r/…), JWT, cookies, заголовки авторизации, почта и IP.
 */

export const HIDDEN = "[скрыто]";

const PATTERNS: readonly (readonly [RegExp, string])[] = [
  [/eyJ[\w-]+\.[\w-]+\.[\w-]+/g, HIDDEN],
  [/\bbearer\s+[\w.~+/=-]+/gi, `Bearer ${HIDDEN}`],
  // Публичная ссылка на отчёт: токен в пути.
  [/(\/(?:public\/reports|r)\/)[\w-]{16,}/g, `$1${HIDDEN}`],
  // Строка запроса в адресе.
  [/(https?:\/\/[^\s?#"'<>]+)\?[^\s#"'<>]*/g, `$1?${HIDDEN}`],
];
const SECRET_HEADERS = new Set(["authorization", "cookie", "set-cookie", "apikey", "x-api-key"]);
const SECRET_KEYS = new Set(["password", "token", "access_token", "refresh_token", "email"]);

type Json = Record<string, unknown>;

export function scrubText(value: string): string {
  return PATTERNS.reduce(
    (text, [pattern, replacement]) => text.replace(pattern, replacement),
    value,
  );
}

/** Относительный адрес из навигации (/r/<токен>?code=…): путь без токена и без запроса. */
export function scrubPath(value: string): string {
  return scrubText(value).replace(/^(\/[^?#]*)\?.*$/, `$1?${HIDDEN}`);
}

function scrub(value: unknown, depth = 0): unknown {
  if (depth > 12) return value;
  if (typeof value === "string") return scrubText(value);
  if (Array.isArray(value)) return value.map((item) => scrub(item, depth + 1));
  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value as Json).map(([key, item]) => [
        key,
        SECRET_KEYS.has(key.toLowerCase()) ? HIDDEN : scrub(item, depth + 1),
      ]),
    );
  }
  return value;
}

/** beforeSend: без тела, cookies, строки запроса, секретных заголовков; от пользователя — id. */
export function scrubEvent<T>(event: T): T {
  const copy = { ...(event as Json) };
  const request = copy.request as Json | undefined;
  if (request && typeof request === "object") {
    const rest: Json = { ...request };
    delete rest.data;
    delete rest.cookies;
    delete rest.query_string;
    const headers = rest.headers as Record<string, unknown> | undefined;
    if (headers && typeof headers === "object") {
      rest.headers = Object.fromEntries(
        Object.entries(headers).map(([name, value]) => [
          name,
          SECRET_HEADERS.has(name.toLowerCase()) ? HIDDEN : value,
        ]),
      );
    }
    copy.request = rest;
  }
  const user = copy.user as Json | undefined;
  if (user && typeof user === "object") {
    copy.user = typeof user.id === "string" ? { id: user.id } : {};
  }
  return scrub(copy) as T;
}

/** beforeBreadcrumb: адреса запросов и переходов без токенов и строк запроса. */
export function scrubBreadcrumb<T>(crumb: T): T {
  const copy = { ...(crumb as Json) };
  const data = copy.data as Json | undefined;
  if (data && typeof data === "object") {
    const next: Json = { ...data };
    delete next["http.query"];
    delete next["http.fragment"];
    for (const key of ["from", "to", "url"]) {
      const value = next[key];
      if (typeof value === "string") next[key] = scrubPath(value);
    }
    copy.data = next;
  }
  return scrub(copy) as T;
}

/** Общие параметры Sentry.init для браузера и сервера Next; null — Sentry выключен. */
export function sentryOptions(env: {
  dsn?: string;
  environment?: string;
  tracesSampleRate?: string;
}) {
  const dsn = env.dsn?.trim() ?? "";
  if (!dsn.startsWith("https://")) return null;
  const rate = Number(env.tracesSampleRate ?? "0");
  return {
    dsn,
    environment: env.environment || process.env.NODE_ENV,
    // Только ошибки по умолчанию: замеры скорости съедают квоту бесплатного тарифа.
    tracesSampleRate: Number.isFinite(rate) && rate >= 0 && rate <= 1 ? rate : 0,
    sendDefaultPii: false,
    beforeSend: scrubEvent,
    beforeBreadcrumb: scrubBreadcrumb,
  };
}

/** Значения из окружения (NEXT_PUBLIC_* подставляются при сборке). */
export function sentryOptionsFromEnv() {
  return sentryOptions({
    dsn: process.env.NEXT_PUBLIC_SENTRY_DSN,
    environment: process.env.NEXT_PUBLIC_SENTRY_ENVIRONMENT,
    tracesSampleRate: process.env.NEXT_PUBLIC_SENTRY_TRACES_SAMPLE_RATE,
  });
}
