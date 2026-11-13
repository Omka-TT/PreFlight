import { createBrowserClient } from "@supabase/ssr";

import { getSupabaseEnv } from "./env";

/** Клиент Supabase для клиентских компонентов. */
export function createClient() {
  const { url, anonKey } = getSupabaseEnv();
  return createBrowserClient(url, anonKey);
}
