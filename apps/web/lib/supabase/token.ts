import { createClient } from "@/lib/supabase/client";

/** Токен доступа текущей сессии в браузере. getSession() сам обновляет просроченный токен. */
export async function getBrowserAccessToken(): Promise<string | null> {
  const { data } = await createClient().auth.getSession();
  return data.session?.access_token ?? null;
}
