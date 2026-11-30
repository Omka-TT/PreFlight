import { cookies, headers } from "next/headers";

import {
  LOCALE_COOKIE,
  defaultLocale,
  getMessages,
  isLocale,
  localeFromAcceptLanguage,
  type Locale,
  type Messages,
} from "@/lib/i18n";

/** Язык запроса: выбранный (cookie), иначе язык браузера (ky, ru, en), иначе русский. */
export async function getRequestLocale(): Promise<Locale> {
  const chosen = (await cookies()).get(LOCALE_COOKIE)?.value;
  if (isLocale(chosen)) return chosen;
  return localeFromAcceptLanguage((await headers()).get("accept-language")) ?? defaultLocale;
}

/** Словарь для серверных компонентов (у них нет контекста языка). */
export async function getServerMessages(): Promise<Messages> {
  return getMessages(await getRequestLocale());
}
