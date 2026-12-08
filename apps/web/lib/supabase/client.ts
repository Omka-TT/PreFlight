import { createBrowserClient } from "@supabase/ssr";

import { getSupabaseEnv } from "./env";

/**
 * Предел ожидания ответа Supabase Auth (вход, регистрация, сброс пароля, выход, обновление
 * токена): без него медленная сеть оставляла кнопку со спиннером навсегда. Ошибка приходит
 * в форму как обычная («Не получилось…»), кнопка снова доступна.
 */
export const SUPABASE_TIMEOUT_MS = 20_000;

export function timedFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const timeout = AbortSignal.timeout(SUPABASE_TIMEOUT_MS);
  const signal =
    init?.signal && typeof AbortSignal.any === "function"
      ? AbortSignal.any([init.signal, timeout])
      : (init?.signal ?? timeout);
  return fetch(input, { ...init, signal });
}

/** Клиент Supabase для клиентских компонентов. */
export function createClient() {
  const { url, anonKey } = getSupabaseEnv();
  return createBrowserClient(url, anonKey, { global: { fetch: timedFetch } });
}
