/**
 * Переменные Supabase для фронтенда. Задаются в apps/web/.env.local.
 * Обращение к process.env должно быть статическим, иначе Next.js не подставит значения в браузере.
 */
export function getSupabaseEnv(): { url: string; anonKey: string } {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const anonKey = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  if (!url || !anonKey) {
    throw new Error(
      "Не заданы NEXT_PUBLIC_SUPABASE_URL и NEXT_PUBLIC_SUPABASE_ANON_KEY в apps/web/.env.local",
    );
  }
  return { url, anonKey };
}
