import { getMe } from "@/lib/api-client";
import type { MeQueryDeps } from "@/lib/me-query";
import { getBrowserAccessToken } from "@/lib/supabase/token";

/** Зависимости запроса профиля в браузере: токен из сессии Supabase, данные из API. */
export const browserMeDeps: MeQueryDeps = {
  getAccessToken: getBrowserAccessToken,
  fetchMe: getMe,
};
