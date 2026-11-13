import { getMe } from "@/lib/api-client";
import type { MeQueryDeps } from "@/lib/me-query";
import { createClient } from "@/lib/supabase/client";

/** Зависимости запроса профиля в браузере: токен из сессии Supabase, данные из API. */
export const browserMeDeps: MeQueryDeps = {
  async getAccessToken() {
    // В браузере getSession() сам обновляет просроченный токен.
    const { data } = await createClient().auth.getSession();
    return data.session?.access_token ?? null;
  },
  fetchMe: getMe,
};
