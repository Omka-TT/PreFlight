import { getMessages } from "@/lib/i18n";
import { queryOptions } from "@tanstack/react-query";

import type { ApiResult } from "@/lib/api-client";
import type { Me } from "@/lib/api-types";

/** Откуда запрос берёт токен и данные. В тестах подменяется. */
export interface MeQueryDeps {
  getAccessToken: () => Promise<string | null>;
  fetchMe: (token: string) => Promise<ApiResult<Me>>;
}

/** Сколько раз повторить неудачный запрос (помимо первой попытки). */
export const ME_RETRY_COUNT = 3;

/** Пауза перед повтором: 0,5 с, 1 с, 2 с, не больше 4 с. */
export function meRetryDelay(failureCount: number): number {
  return Math.min(500 * 2 ** failureCount, 4000);
}

/**
 * Запрос профиля и расхода минут.
 *
 * Сразу после регистрации первая попытка может не удаться: сессия ещё не записана
 * в браузере, бэкенд только проснулся (первое подключение к БД, загрузка ключей JWKS)
 * или часы компьютера отстают от сервера авторизации. Поэтому неудача повторяется
 * с нарастающей паузой, а не замораживается до следующего входа.
 */
export function meQueryOptions(
  userId: string,
  deps: MeQueryDeps,
  retryDelay: (failureCount: number) => number = meRetryDelay,
) {
  return queryOptions({
    // Ключ включает пользователя: данные прошлого аккаунта не покажутся новому.
    queryKey: ["me", userId] as const,
    queryFn: async (): Promise<Me> => {
      const token = await deps.getAccessToken();
      if (!token) {
        throw new Error(getMessages().home.errors.sessionExpired);
      }
      const result = await deps.fetchMe(token);
      if (!result.ok) {
        throw new Error(result.message);
      }
      return result.data;
    },
    retry: ME_RETRY_COUNT,
    retryDelay,
    staleTime: 30_000,
  });
}
